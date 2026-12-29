"""Offline Drive integration tests: real wiki codec, no browser or credentials."""

from copy import deepcopy
from hashlib import sha256
import json
import os
import unittest
from unittest.mock import Mock, patch

from PyQt6.QtWidgets import QApplication, QMessageBox
import requests

import drive
import vault


def reply(value, code=200):
    response = requests.Response()
    response.status_code = code
    response._content = value if isinstance(value, bytes) else json.dumps(value).encode()
    response._content_consumed = True
    return response


class FakeGoogle:
    def __init__(self):
        self.files = {}
        self.metadata = {}
        self.corrupt = False
        self.before_put = None

    def request(self, method, url, **options):
        assert options["allow_redirects"] is False and options["timeout"]
        assert options["headers"]["Authorization"] == "Bearer test"
        if method == "GET" and url == drive._API:
            params = options["params"]
            assert params["spaces"] == "appDataFolder"
            # One file per page so even small histories exercise pagination.
            offset = int(params.get("pageToken", 0))
            items = list(self.metadata.values())
            page = {"files": items[offset:offset+1]}
            if offset + 1 < len(items):
                page["nextPageToken"] = str(offset + 1)
            return reply(page)
        if method == "GET":
            raw = self.files[url.rsplit("/", 1)[1]]
            return reply(raw[:-1] + b"!" if self.corrupt else raw)
        if method == "POST":
            assert url == drive._UPLOAD
            self.pending = options["json"]
            assert self.pending["parents"] == ["appDataFolder"]
            response = reply({})
            response.headers["Location"] = url + "?upload_id=fake"
            return response
        assert method == "PUT" and url == drive._UPLOAD + "?upload_id=fake"
        meta = self.pending
        if self.before_put:
            callback, self.before_put = self.before_put, None
            callback()
        key = str(len(self.files))
        raw = self.files[key] = options["data"]
        self.metadata[key] = dict(meta, id=key, size=str(len(raw)), sha256Checksum=sha256(raw).hexdigest())
        return reply({"id": key})


class DriveTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.google = FakeGoogle()
        self.http = self.enterContext(patch.object(requests.Session, "request", side_effect=self.google.request))
        self.wiki = vault.new("Test")
        self.page = vault.uid()
        self.wiki["pages"][self.page] = dict(vault.revision("Notes", "hello", tags=["test"]), history=[])
        self.file = vault.uid()
        self.wiki["files"][self.file] = dict(name="file.bin", pages=[self.page], blob=b"\xff\x00")
        self.wiki["records"][vault.uid()] = {"title": "Study"}
        self.store = drive._Drive(self.wiki["id"], "test", lambda: False)

    def plan(self, data):
        return drive._reconcile(self.store, data, vault.pack, vault.unpack)

    def finish(self, data):
        with self.assertRaises(StopIteration) as stop:
            next(self.plan(data))
        return stop.exception.value

    def test_offline_edits_and_deletion(self):
        original = deepcopy(self.wiki)
        base = self.finish(self.wiki)
        self.assertEqual(original, self.wiki)
        self.assertFalse(base["pending"])
        other = deepcopy(base)
        other["files"].clear()
        other["pages"].clear()
        other["pending"] = True
        latest = self.finish(other)
        self.assertEqual(latest, self.finish(base))
        self.assertEqual(len(self.google.files), 2)
        self.google.metadata.clear()
        with self.assertRaisesRegex(drive._Error, "missing"):
            self.finish(base)

    def test_keep_drive_preserves_offline_version_even_with_stale_pending_flag(self):
        local = self.finish(self.wiki)
        remote = deepcopy(local)
        remote["pages"][self.page]["body"] = "Drive edit"
        self.finish(remote)
        local["pages"][self.page]["body"] = "Offline edit"
        local["files"][self.file]["blob"] = b"replacement"
        plan = self.plan(local)
        previews = next(plan)
        self.assertIn("Offline edit", previews[0][1])
        self.assertIn(sha256(b"replacement").hexdigest(), previews[0][1])
        self.assertIn("Drive edit", previews[1][1])
        plan.close()
        self.assertEqual(len(self.google.files), 2)
        plan = self.plan(local)
        next(plan)
        with self.assertRaises(StopIteration) as stop:
            plan.send(1)
        self.assertEqual(stop.exception.value["pages"], remote["pages"])
        self.assertEqual(vault.unpack(self.google.files["2"])["files"], local["files"])
        self.assertEqual(len(drive._heads(self.store.catalog())), 1)

    def test_racing_uploads_and_stale_choice(self):
        base = self.finish(self.wiki)
        self.google.before_put = lambda: self.finish(dict(base, name="Other"))
        with self.assertRaisesRegex(drive._Error, "Drive changed"):
            self.finish(dict(base, name="Mine"))
        plan = self.plan(base)
        self.assertEqual(len(next(plan)), 2)
        self.finish_resolution(base)
        with self.assertRaisesRegex(drive._Error, "Drive changed"):
            plan.send(0)

    def finish_resolution(self, base):
        plan = self.plan(base)
        next(plan)
        with self.assertRaises(StopIteration):
            plan.send(1)

    def test_corruption_and_retry(self):
        self.google.corrupt = True
        with self.assertRaisesRegex(drive._Error, "verification"):
            self.finish(self.wiki)
        self.assertTrue(self.wiki["pending"])
        self.google.corrupt = False
        self.assertFalse(self.finish(self.wiki)["pending"])
        self.assertEqual(len(self.google.files), 1)

    def test_gui_network_failure_redacted_and_retry(self):
        self.http.side_effect = [requests.Timeout("private token")]
        buttons = QMessageBox.StandardButton

        def retry(parent, title, message, *args):
            self.assertNotIn("private token", message)
            self.assertIn("Network", message)
            self.http.side_effect = self.google.request
            return buttons.Retry

        with patch.object(QMessageBox, "question", return_value=buttons.Yes), \
                patch.object(QMessageBox, "warning", side_effect=retry) as warning, \
                patch.object(drive, "_authorize", return_value="test"):
            result, status = drive.sync(None, self.wiki, vault.pack, vault.unpack)
        warning.assert_called_once()
        self.assertIn("verified", status)
        self.assertFalse(result["pending"])

    def test_unsafe_session_location_and_quota(self):
        response = reply({})
        response.headers["Location"] = "https://example.org/upload"
        self.http.side_effect = [response, reply(b"storageQuotaExceeded private", 403)]
        with self.assertRaises(drive._Error):
            self.store.create([], b"test")
        with self.assertRaisesRegex(drive._Error, "storage is full"):
            self.store.catalog()
        self.assertEqual(self.http.call_count, 2)

    def test_local_authorization_and_disconnect(self):
        config = Mock()
        config.read_text.return_value = json.dumps({"installed": {"client_id": "id", "client_secret": "secret"}})
        backend = type("Vault", (), {"__module__": "keyring.backends.Windows"})()
        backend.get_password = Mock(side_effect=[None, "stored", None])
        backend.set_password = Mock()
        backend.delete_password = Mock()
        with patch.object(drive, "_CLIENT", config), patch.object(drive.keyring, "get_keyring", return_value=backend), \
                patch.object(drive, "_login", return_value=Mock(refresh_token="refresh", token="access")), \
                patch.object(QMessageBox, "information"):
            self.assertEqual(drive._authorize(), "access")
            drive.disconnect(None)
        self.assertEqual(json.loads(backend.set_password.call_args.args[-1]), {"client": "id", "refresh": "refresh"})
        backend.delete_password.assert_called_once_with(*drive._KEY)
        self.http.assert_not_called()


if __name__ == "__main__":
    unittest.main()
