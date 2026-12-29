"""Offline dialog and provider tests."""

import json
import os
import unittest
from threading import Event, current_thread, main_thread
from unittest.mock import patch
from uuid import UUID, uuid4

from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication

import services as s


class ServicesTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.request = self.enterContext(patch.object(s.requests.Session, "request"))
        self.keys = self.enterContext(patch.object(s, "keyring"))
        self.keys.get_password.return_value = "saved-key"
        self.review = self.enterContext(patch.object(s, "_review", return_value=True))

    def respond(self, data):
        response = self.request.return_value.__enter__.return_value
        response.status_code = 200
        response.iter_content.return_value = [json.dumps(data).encode()]

    def wait(self, dialog):
        for _ in range(100):
            if not dialog.timer.isActive():
                return
            QTest.qWait(20)
        self.fail("Job did not finish")

    def test_search_partial_failure_and_default_privacy(self):
        dialog = s._Research(None, {}, {})
        dialog.query.setText("search term")
        self.review.return_value = False
        dialog.search()
        self.request.assert_not_called()
        self.review.return_value = True
        self.respond({"resultList": {"result": [{"id": "123", "source": "MED", "title": "Hit"}]}})
        self.request.side_effect = [TimeoutError("private"), self.request.return_value]
        dialog.search()
        self.wait(dialog)
        self.assertEqual(self.request.call_count, 2)
        self.keys.get_password.assert_not_called()
        self.assertIn("Crossref", dialog.status.text())
        self.assertNotIn("private", dialog.status.text())
        self.assertEqual(dialog.hits[0]["provider"], "Europe PMC")
        self.assertIn("europepmc.org/article/MED/123", s._citation(dialog.hits[0]))

    def test_research_ai_selected_sources_and_document_consent(self):
        dialog = s._Research(None, {"1": {"title": "Study", "file": "a"},
                                    "2": {"title": "Unselected"}},
                             {"a": {"name": "study.txt", "text": "private"}})
        dialog.library.setCurrentRow(0)
        with patch.object(s._Assistant, "choose", autospec=True, return_value=None) as choose:
            dialog.ask_ai(dialog.library)
            assistant = choose.call_args.args[0]
            self.assertEqual(len(assistant.inputs), 2)
            assistant.provider.setCurrentIndex(0)
            assistant.model.setText("model")
            self.review.return_value = False
            assistant.send()
            preview = self.review.call_args.args[3]
            self.assertIn("Study", preview)
            self.assertNotIn("private", preview)
            self.assertNotIn("Unselected", preview)
            assistant.listing.item(1).setCheckState(Qt.CheckState.Checked)
            assistant.send()
            self.assertIn("private", self.review.call_args.args[3])
            self.request.assert_not_called()
            self.assertIsNone(dialog.value)
            dialog.show_results(([{"title": "Hit", "provider": "Crossref", "year": "2020"}], []))
            dialog.results.setCurrentRow(0)
            choose.return_value = "Approved notes"
            dialog.ask_ai(dialog.results)
            self.assertIn("Hit", choose.call_args.args[0].inputs[0]["name"])
            self.assertEqual(dialog.value[1], "Approved notes")

    def test_only_doi_matches_group(self):
        crossref = {"message": {"items": [
            {"title": ["Title"], "DOI": "10.1234/Ab", "issued": {"date-parts": [[2022, 1]]}},
            {"title": ["Title"]},
        ]}}
        europe = {"resultList": {"result": [{"title": "Title"}, {"doi": "https://doi.org/10.1234/ab"}]}}
        alex = {"results": [{"doi": "10.1234/ab", "publication_year": 2023}]}
        with patch.object(s, "_request", side_effect=[crossref, europe, alex]) as lookup:
            hits, failed = s._search(list(s._SEARCH), "q", 10, ("", False), Event())
        self.assertFalse(failed)
        self.assertEqual(len(hits), 3)
        self.assertEqual(hits[0]["year"], "2022")
        self.assertEqual(hits[0]["provider"], "Crossref, Europe PMC, OpenAlex")
        self.assertEqual(lookup.call_args.kwargs["params"]["api_key"], "saved-key")
        self.assertNotIn("saved-key", str(hits))

    def test_library_working_copy_files_and_citation(self):
        rid, first, second = (uuid4().hex for _ in range(3))
        files = {first: {"name": "a.pdf"}, second: {"name": "a.pdf"}}
        records = {rid: {"title": "Old", "provider": "Crossref", "doi": "10.1234/a(b)"}}
        dialog = s._Research(None, records, files)
        dialog.library.setCurrentRow(0)

        def edit(editor):
            editor.fields["title"].setText("New [title]")
            editor.file.setCurrentIndex(2)
            return 1

        with patch.object(s._Editor, "exec", edit):
            dialog.edit_selected()
            dialog.edit({})
        new_id = next(key for key in dialog.records if key != rid)
        self.assertEqual(UUID(new_id).version, 4)
        self.assertEqual(dialog.records[new_id]["provider"], "User-entered")
        dialog.library.setCurrentRow(0)
        self.review.return_value = False
        dialog.cite()
        self.assertIsNone(dialog.value)
        self.review.return_value = True
        dialog.cite()
        updated, markdown = dialog.value
        self.assertEqual(updated[rid]["file"], second)
        self.assertIn("user edits: title", markdown)
        self.assertIn("https://doi.org/10.1234/a%28b%29", markdown)
        self.assertEqual(self.review.call_args.args[3], markdown)
        self.assertEqual(records[rid]["title"], "Old")
        self.assertNotIn("file", records[rid])
        self.assertNotIn("javascript:", s._citation({"url": "javascript:bad()"}))
        self.request.assert_not_called()

    def test_ai_selection_preview_and_explicit_approval(self):
        sources = {"Doc": "excerpt", "Other": "private"}
        dialog = s._Assistant(None, "selection", sources)
        dialog.provider.setCurrentText("Gemini")
        dialog.model.setText("model")
        dialog.question.setText("Why?")
        dialog.listing.item(0).setCheckState(Qt.CheckState.Unchecked)
        dialog.listing.item(1).setCheckState(Qt.CheckState.Checked)
        self.review.return_value = False
        dialog.send()
        self.request.assert_not_called()
        self.keys.get_password.assert_not_called()
        self.review.return_value = True
        self.respond({"choices": [{"message": {"content": "**Answer**"}}]})
        dialog.send()
        self.wait(dialog)
        options = self.request.call_args.kwargs
        self.assertFalse(options["allow_redirects"])
        self.assertEqual(options["headers"]["Authorization"], "Bearer saved-key")
        prompt = options["json"]["messages"][1]["content"]
        self.assertIn(prompt, self.review.call_args.args[3])
        self.assertNotIn("private", prompt)
        self.assertNotIn("selection", prompt)
        self.assertIn("excerpt", prompt)
        self.assertIn("Why?", prompt)
        self.assertIsNone(dialog.value)
        dialog.approve.click()
        self.assertIn("Source: Doc", dialog.value)
        self.assertNotIn("Other", dialog.value)
        self.assertIn("unverified", dialog.value)
        self.assertIn("**Answer**", dialog.value)
        self.assertEqual(sources, {"Doc": "excerpt", "Other": "private"})

    def test_chat_review_includes_turns_not_deselected_source(self):
        dialog = s._Assistant(None, "private excerpt", {})
        dialog.provider.setCurrentText("OpenAI")
        dialog.model.setText("example")
        self.respond({"choices": [{"message": {"content": "First answer"}}]})
        dialog.send()
        self.wait(dialog)
        dialog.listing.item(0).setCheckState(Qt.CheckState.Unchecked)
        dialog.question.setText("Explain further")
        self.review.return_value = False
        dialog.send()
        preview = self.review.call_args.args[3]
        self.assertIn("First answer", preview)
        self.assertNotIn("private excerpt", preview)
        self.assertEqual(self.request.call_count, 1)
        dialog.clear_chat()
        dialog.question.setText("Start again")
        dialog.send()
        self.assertNotIn("First answer", self.review.call_args.args[3])
        self.assertFalse(dialog.approve.isEnabled())

    def test_summary_failure_is_private_and_off_gui_thread(self):
        dialog = s._Assistant(None, "paragraph", {})
        dialog.provider.setCurrentText("OpenAI")
        dialog.model.setText("model")
        dialog.key.setText("secret")
        dialog.remember.setChecked(True)
        threads = []

        def fail(*args, **kwargs):
            threads.append(current_thread())
            raise RuntimeError("secret paragraph")

        self.request.side_effect = fail
        dialog.send()
        self.wait(dialog)
        self.assertIsNot(threads[0], main_thread())
        self.keys.set_password.assert_called_once_with("wiki.services", "OpenAI", "secret")
        self.assertIn("Summarize", self.review.call_args.args[3])
        self.assertNotIn("secret", dialog.status.text())
        self.assertNotIn("paragraph", dialog.status.text())
        self.assertFalse(dialog.approve.isEnabled())
        self.assertTrue(dialog.panel.isEnabled())
        self.assertIsNone(dialog.value)

    def test_public_cancel_is_offline(self):
        def cancel():
            self.app.activeModalWidget().reject()

        QTimer.singleShot(0, cancel)
        self.assertIsNone(s.ai(None, "text", {}))
        QTimer.singleShot(0, cancel)
        self.assertIsNone(s.research(None, {}, {}))
        self.request.assert_not_called()
        self.keys.get_password.assert_not_called()


if __name__ == "__main__":
    unittest.main()
