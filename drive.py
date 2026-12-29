"""Manual, append-only Google Drive sync. See drive.rst for the storage protocol."""

from copy import deepcopy
from dataclasses import dataclass
from graphlib import TopologicalSorter
from hashlib import sha256
import json
import logging
from pathlib import Path
import re
import threading
from urllib.parse import urlsplit

from google_auth_oauthlib.flow import InstalledAppFlow
import keyring
import requests
from PyQt6.QtCore import QThread, Qt
from PyQt6.QtWidgets import (
    QDialog, QDialogButtonBox, QLabel, QMessageBox, QPlainTextEdit,
    QProgressBar, QSplitter, QVBoxLayout, QWidget,
)


_CLIENT = Path.home() / "wiki-drive-client.json"
_KEY = ("wiki.google-drive.appdata", "desktop")
_SCOPE = "https://www.googleapis.com/auth/drive.appdata"
_TOKEN = "https://oauth2.googleapis.com/token"
_API = "https://www.googleapis.com/drive/v3/files"
_UPLOAD = "https://www.googleapis.com/upload/drive/v3/files"
_LIMIT = 128 * 1024 * 1024
_AUTH = "Google authorization failed or expired. Check the desktop client and Drive API, disconnect and retry."
_VAULT = "Cannot access the system credential store. Unlock or configure a secure OS keyring."
_NETWORK = "Network or Google service unavailable. Check your connection and retry."
_INVALID = "Snapshot verification failed. Check the wiki, passphrase and Drive data. Keep your local backup."
_RACE = "Drive changed or the upload is not yet visible. Sync again to check for conflicts."
_SIZE = "Snapshot too large. The Drive sync limit is 128 MiB per packed wiki."


class _Error(Exception):
    """Only fixed, user-safe messages may cross the worker boundary."""


def _check(condition, message=_INVALID):
    if not condition:
        raise _Error(message)


def _vault(operation, *args):
    try:
        backend = keyring.get_keyring()
        if type(backend).__module__ not in {
            "keyring.backends.Windows", "keyring.backends.macOS",
            "keyring.backends.SecretService", "keyring.backends.kwallet",
        }:
            raise _Error(_VAULT)
        return getattr(backend, operation)(*_KEY, *args)
    except Exception:
        raise _Error(_VAULT) from None


def _forget():
    if _vault("get_password") is not None:
        _vault("delete_password")
        _check(_vault("get_password") is None, _VAULT)


class _TokenAdapter(requests.adapters.HTTPAdapter):
    def send(self, request, **kwargs):
        _check(request.url == _TOKEN, _AUTH)
        kwargs["timeout"] = (10, 30)
        return super().send(request, **kwargs)


def _login(client):
    flow = InstalledAppFlow.from_client_config(
        {"installed": client}, [_SCOPE], autogenerate_code_verifier=True
    )
    # The library's loopback handler otherwise logs the callback URL at INFO.
    logger = logging.getLogger("google_auth_oauthlib.flow")
    worker = threading.get_ident()

    def omit_callback(record):
        return record.thread != worker

    logger.addFilter(omit_callback)
    try:
        with flow.oauth2session as session:
            session.trust_env = False
            session.mount("https://", _TokenAdapter())
            session.max_redirects = 0
            return flow.run_local_server(
                host="127.0.0.1", port=0, timeout_seconds=120,
                authorization_prompt_message=None, prompt="consent",
                access_type="offline",
            )
    finally:
        logger.removeFilter(omit_callback)


def _authorize():
    try:
        config = json.loads(_CLIENT.read_text(encoding="utf-8"))["installed"]
        client = {
            "client_id": config["client_id"], "client_secret": config["client_secret"],
            "auth_uri": "https://accounts.google.com/o/oauth2/v2/auth", "token_uri": _TOKEN,
        }
    except Exception:
        raise _Error("Install a Google Desktop OAuth client as wiki-drive-client.json in your home folder.") from None
    saved = _vault("get_password")
    try:
        if saved:
            entry = json.loads(saved)
            _check(entry["client"] == client["client_id"], _AUTH)
            with requests.Session() as session:
                session.trust_env = False
                response = session.post(_TOKEN, data={
                    "client_id": client["client_id"], "client_secret": client["client_secret"],
                    "refresh_token": entry["refresh"], "grant_type": "refresh_token",
                }, timeout=(10, 30), allow_redirects=False)
            _check(response.status_code < 500, _NETWORK)
            _check(response.status_code == 200, _AUTH)
            return response.json()["access_token"]
        credentials = _login(client)
        _check(credentials.refresh_token and credentials.token, _AUTH)
        _vault("set_password", json.dumps({
            "client": client["client_id"], "refresh": credentials.refresh_token,
        }))
        return credentials.token
    except (_Error, requests.RequestException):
        raise
    except Exception:
        raise _Error(_AUTH) from None


@dataclass(frozen=True)
class _Node:
    file_id: str
    parents: tuple
    checksum: str
    size: int


def _revision(parents, checksum):
    return sha256(json.dumps([parents, checksum]).encode()).hexdigest()


class _Drive:
    def __init__(self, wiki_id, token, cancelled):
        _check(re.fullmatch("[a-fA-F0-9]{32}", wiki_id))
        self.prefix = f"wiki-{wiki_id}-"
        self.token = token
        self.cancelled = cancelled

    def request(self, method, url, **kwargs):
        if self.cancelled():
            raise _Cancelled()
        headers = kwargs.pop("headers", {})
        headers["Authorization"] = "Bearer " + self.token
        with requests.Session() as session:
            session.trust_env = False
            response = session.request(method, url, headers=headers, timeout=(10, 90),
                                       allow_redirects=False, **kwargs)
        code = response.status_code
        if code in (200, 201):
            return response
        with response:
            if code in (403, 429, 507):
                if b"storageQuotaExceeded" in response.content or code == 507:
                    raise _Error("Google Drive storage is full. Free space and retry.")
                if code == 429 or b"limit" in response.content.lower() or b"quota" in response.content.lower():
                    raise _Error("Drive quota or request limit exceeded. Retry later.")
            if code in (401, 403):
                raise _Error(_AUTH)
            if code == 413:
                raise _Error(_SIZE)
            raise _Error(_NETWORK if code >= 500 else _RACE)

    def catalog(self):
        nodes = {}
        params = {
            "spaces": "appDataFolder", "q": f"trashed = false and name contains '{self.prefix}'",
            "fields": "nextPageToken,incompleteSearch,files(id,name,description,sha256Checksum,size)",
            "pageSize": 1000,
        }
        seen = set()
        while True:
            page = self.request("GET", _API, params=params).json()
            _check(not page.get("incompleteSearch"), _RACE)
            for item in page["files"]:
                parents = json.loads(item["description"])
                checksum = item["sha256Checksum"]
                _check(isinstance(parents, list) and parents == sorted(set(parents)))
                _check(re.fullmatch("[0-9a-f]{64}", checksum))
                revision = _revision(parents, checksum)
                _check(item["name"] == self.prefix + revision)
                _check(re.fullmatch("[A-Za-z0-9_-]+", item["id"]))
                nodes[revision] = _Node(item["id"], tuple(parents), checksum, int(item["size"]))
            token = page.get("nextPageToken")
            if not token:
                return nodes
            _check(token not in seen, _RACE)
            seen.add(token)
            params["pageToken"] = token

    def download(self, node):
        _check(0 < node.size <= _LIMIT, _SIZE)
        with self.request("GET", f"{_API}/{node.file_id}", params={"alt": "media"}, stream=True) as response:
            raw = bytearray()
            for chunk in response.iter_content(256 * 1024):
                if self.cancelled():
                    raise _Cancelled()
                _check(len(raw) + len(chunk) <= node.size)
                raw.extend(chunk)
        _check(len(raw) == node.size and sha256(raw).hexdigest() == node.checksum)
        return bytes(raw)

    def create(self, parents, raw):
        _check(0 < len(raw) <= _LIMIT, _SIZE)
        checksum = sha256(raw).hexdigest()
        revision = _revision(parents, checksum)
        response = self.request("POST", _UPLOAD, params={"uploadType": "resumable", "fields": "id"},
                                json={"name": self.prefix + revision, "parents": ["appDataFolder"],
                                      "description": json.dumps(parents)},
                                headers={"X-Upload-Content-Length": str(len(raw)),
                                         "X-Upload-Content-Type": "application/octet-stream"})
        location = response.headers["Location"]
        url = urlsplit(location)
        _check(url.scheme == "https" and url.netloc == "www.googleapis.com"
               and url.path == "/upload/drive/v3/files")
        uploaded = self.request("PUT", location, data=raw,
                                headers={"Content-Type": "application/octet-stream"}).json()
        _check(re.fullmatch("[A-Za-z0-9_-]+", uploaded["id"]))
        node = _Node(uploaded["id"], tuple(parents), checksum, len(raw))
        _check(self.download(node) == raw)
        return revision


def _heads(nodes):
    graph = {key: node.parents for key, node in nodes.items()}
    ancestors = {p for parents in graph.values() for p in parents}
    _check(ancestors <= graph.keys(), _RACE)
    TopologicalSorter(graph).prepare()
    return graph.keys() - ancestors


def _content(data):
    return {k: v for k, v in data.items() if k not in ("sync", "pending")}


def _preview(data):
    def describe(blob):
        return f"{len(blob)} bytes, SHA-256 {sha256(blob).hexdigest()}"

    return json.dumps(data, default=describe, sort_keys=True, indent=2, ensure_ascii=False)


def _reconcile(store, data, pack, unpack):
    """Yield a comparison only when needed; resume with the selected index."""
    local = deepcopy(_content(data))
    base = data.get("sync", {}).get("base")
    nodes = store.catalog()
    heads = _heads(nodes)
    _check(not base or base in nodes,
           "Previous snapshot missing. Check the Google account, OAuth project and Drive storage.")

    def read(revision):
        node = nodes[revision]
        wiki = unpack(store.download(node))
        _check(wiki["id"] == local["id"] and wiki["sync"] == {"parents": list(node.parents)})
        return _content(wiki)

    def write(content, parents):
        parents = sorted(parents)
        wiki = dict(content, sync={"parents": parents}, pending=False)
        raw = pack(deepcopy(wiki))
        _check(unpack(raw) == wiki)
        return store.create(parents, raw)

    remote = {key: read(key) for key in sorted(heads)}
    # Never rely on pending alone: an old file or a failed save may have stale flags.
    unchanged = base and local == (remote[base] if base in remote else read(base))
    represented = local in remote.values()
    if not heads or (heads == {base} and not represented):
        winner = local
        revision = write(winner, heads)
    elif len(heads) == 1 and (unchanged or represented):
        revision, winner = next(iter(remote.items()))
    else:
        choices = [] if unchanged and not represented else [("Local", local)]
        for key, wiki in remote.items():
            if not any(wiki == other for _, other in choices):
                choices.append(("Drive " + key[:12], wiki))
        selection = 0
        if len(choices) > 1:
            selection = yield [(label, _preview(wiki)) for label, wiki in choices]
        winner = choices[selection][1]
        _check(store.catalog() == nodes, _RACE)
        # Preserve even the losing offline branch before publishing a resolution.
        if not unchanged and not represented:
            heads.add(write(local, [base] if base else []))
        revision = write(winner, heads)

    final = store.catalog()
    _check(nodes.keys() <= final.keys() and _heads(final) == {revision}, _RACE)
    return dict(winner, sync={"base": revision}, pending=False)


class _Cancelled(Exception):
    pass


class _Worker(QThread):
    error = None
    result = None

    def __init__(self, action):
        super().__init__()
        self.action = action

    def run(self):
        try:
            self.result = self.action()
            if self.isInterruptionRequested():
                self.result = None
        except _Cancelled:
            pass
        except _Error as error:
            self.error = str(error)
        except requests.RequestException:
            self.error = _NETWORK
        except (OSError, MemoryError):
            self.error = "Not enough memory or local storage. Check available resources and retry."
        except Exception:
            self.error = _INVALID


class _Busy(QDialog):
    def __init__(self, parent, worker, title, cancellable):
        super().__init__(parent)
        self.worker = worker
        self.cancellable = cancellable
        self.setWindowTitle("Google Drive")
        layout = QVBoxLayout(self)
        self.label = QLabel(title)
        layout.addWidget(self.label)
        progress = QProgressBar()
        progress.setRange(0, 0)
        layout.addWidget(progress)
        if cancellable:
            buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
            buttons.rejected.connect(self.reject)
            layout.addWidget(buttons)

    def reject(self):
        if self.cancellable:
            self.worker.requestInterruption()
            self.label.setText("Cancelling after the current request or browser sign-in…")


def _run(parent, title, action, cancellable=True):
    worker = _Worker(action)
    dialog = _Busy(parent, worker, title, cancellable)
    worker.finished.connect(dialog.accept, Qt.ConnectionType.QueuedConnection)
    worker.start()
    dialog.exec()
    worker.wait()
    dialog.deleteLater()
    if worker.error:
        raise _Error(worker.error)
    return worker.result


def _compare(parent, previews):
    dialog = QDialog(parent)
    dialog.setWindowTitle("Google Drive — conflicting wikis")
    dialog.resize(1050, 650)
    layout = QVBoxLayout(dialog)
    notice = QLabel("Choose one entire wiki, including deletions, hierarchy, tags, history, records and files. "
                    "Attachments show size and SHA-256. Other versions remain in Drive history. "
                    "Cancel to make a backup or merge manually.")
    notice.setWordWrap(True)
    layout.addWidget(notice)
    split = QSplitter()
    layout.addWidget(split)
    for index, (label, text) in enumerate(previews):
        pane = QWidget()
        column = QVBoxLayout(pane)
        view = QPlainTextEdit()
        view.setReadOnly(True)
        view.setPlainText(text)
        column.addWidget(view)
        buttons = QDialogButtonBox()
        keep = buttons.addButton("Keep " + label, QDialogButtonBox.ButtonRole.ActionRole)
        keep.setAutoDefault(False)
        keep.clicked.connect(lambda checked, i=index: dialog.done(i + 1))
        column.addWidget(buttons)
        split.addWidget(pane)
    cancel = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
    cancel.rejected.connect(dialog.reject)
    cancel.button(QDialogButtonBox.StandardButton.Cancel).setDefault(True)
    layout.addWidget(cancel)
    choice = dialog.exec() - 1
    dialog.deleteLater()
    return choice


def _cancelled():
    return QThread.currentThread().isInterruptionRequested()


def sync(parent, data: dict, pack, unpack) -> tuple[dict, str] | None:
    """Call on the GUI thread with a saved wiki and worker-safe codecs."""
    buttons = QMessageBox.StandardButton
    state = "Pending local changes." if data.get("pending") else "Checking for changes."
    if QMessageBox.question(
        parent, "Google Drive sync",
        f"{state}\nSync the entire saved wiki with Google Drive's private app folder? "
        "This includes pages, history, settings, research and attachments. "
        "Snapshots retain older and deleted content and are encrypted only if your wiki is. "
        "Remote changes including deletions can replace unchanged local data. "
        "Use the same Google account on each device.",
        buttons.Yes | buttons.Cancel, buttons.Cancel,
    ) != buttons.Yes:
        return None

    def start():
        store = _Drive(data["id"], _authorize(), _cancelled)
        return _reconcile(store, data, pack, unpack)

    while True:
        try:
            plan = None
            choice = None

            def advance():
                nonlocal plan
                if plan is None:
                    plan = start()
                try:
                    return plan.send(choice)
                except StopIteration as done:
                    return done.value

            while True:
                result = _run(parent, "Syncing Google Drive… Complete sign-in in your browser if prompted.", advance)
                if result is None:
                    return None
                if isinstance(result, dict):
                    return result, "Synchronized with Google Drive (verified)."
                choice = _compare(parent, result)
                if choice < 0:
                    return None
        except _Error as error:
            if QMessageBox.warning(parent, "Google Drive sync error", str(error) + "\nLocal data unchanged.",
                                   buttons.Retry | buttons.Cancel, buttons.Cancel) != buttons.Retry:
                return None


def disconnect(parent):
    """Forget the local authorization without touching the wiki or Drive files."""
    try:
        _run(parent, "Disconnecting Google Drive…", _forget, False)
    except _Error as error:
        QMessageBox.warning(parent, "Disconnect failed", str(error))
    else:
        QMessageBox.information(parent, "Google Drive", "Local credentials forgotten. Drive snapshots retained.")
