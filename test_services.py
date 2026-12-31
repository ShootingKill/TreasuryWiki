"""Offline dialog and provider tests."""

import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from threading import Event, current_thread, main_thread
from unittest.mock import patch
from uuid import UUID, uuid4

from PyQt6.QtCore import QSettings, Qt, QTimer
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication

import services as s
import suggest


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
        # AI preferences go to a throwaway file, never the real ones.
        self.settings_file = str(Path(self.enterContext(TemporaryDirectory())) / "ai.ini")
        self.enterContext(patch.object(s.ai_settings, "preferences",
                                       side_effect=lambda: QSettings(self.settings_file, QSettings.Format.IniFormat)))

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

    def test_suggested_edits_are_placed_safely_or_skipped(self):
        article = ("Paris has two million people.\n\nSee ![map](asset:1) and [Louvre](wiki:2).\n\n"
                   "Old line.\nOld line.\n\n```wiki-canvas\n{\"secret\": 1}\n```\n")
        edit = lambda old, new: {"old": old, "new": new, "reason": "", "evidence": ""}
        prepared = suggest.prepare(article, [
            edit("two  million", "2.1 million"),  # Spacing may differ.
            edit("See ![map](asset:1) and [Louvre](wiki:2).", "See the [Louvre](wiki:2)."),
            edit("Old line.", "New line."),
            edit("secret", "gone"),
            edit("million people", "million residents"),
            edit("not there", "x"),
        ], (0, len(article)))
        self.assertEqual([item["problem"] for item in prepared], [
            "", "", "the text appears more than once", "it would change a canvas drawing",
            "it overlaps another change", "the text doesn't match yours"])
        self.assertEqual(prepared[0]["warnings"], [])
        self.assertEqual(prepared[1]["warnings"], ["Removes a picture"])
        self.assertEqual(suggest.apply_edits(article, prepared[:1]), article.replace("two million", "2.1 million"))
        for reply in ("Here you go!", '{"edits": "no"}', '{"note": "x"}', '{"edits": [1]}'):
            with self.subTest(reply=reply), self.assertRaises(ValueError):
                suggest.parse_edits(reply)
        edits, note = suggest.parse_edits('```json\n{"edits": [{"old": "a\nb", "new": "c"}, {"old": "", "new": "d"}],'
                                          ' "note": "n"}\n```')
        self.assertEqual(([item["old"] for item in edits], note), (["a\nb"], "n"))

    def test_only_the_selected_paragraph_is_edited(self):
        article = "First **bold** words here.\n\nSecond paragraph.\n\n| A |\n| --- |\n| cell |"
        self.assertEqual(suggest.passage(article, ""), (0, len(article)))
        for selection, expected in (("Second", "Second"), ("bold words", "First **bold** words here."),
                                    ("cell", "cell")):
            start, end = suggest.passage(article, selection)
            self.assertEqual(article[start:end], expected)
        start, end = suggest.passage(article, "words here.\nSecond")
        self.assertEqual(article[start:end], article[:article.index("\n\n|")])

    def test_suggested_edits_apply_only_what_is_ticked(self):
        article = "Teh cat.\n\nA dog barkd."
        dialog = suggest._Suggest(None, article, "", {"Paper": "Dogs bark.", "Other": "private"}, "Fix spelling")
        dialog.provider.setCurrentText("OpenAI")
        dialog.model.setText("model")
        dialog.listing.item(0).setCheckState(Qt.CheckState.Checked)
        self.review.return_value = False
        dialog.send()
        self.request.assert_not_called()
        self.review.return_value = True
        self.respond({"choices": [{"message": {"content": "I fixed it!"}}]})
        dialog.send()
        self.wait(dialog)
        self.assertIn("did not reply with a list", dialog.status.text())
        self.assertEqual(dialog.reply.toPlainText(), "I fixed it!")
        self.respond({"choices": [{"message": {"content": json.dumps({"edits": [
            {"old": "Teh cat.", "new": "The cat.", "reason": "Spelling"},
            {"old": "A dog barkd.", "new": "A dog barked.", "evidence": "Dogs bark."}]})}}]})
        shown = []

        def untick_first(changes):
            shown.append(len(changes.boxes))
            changes.boxes[0].setChecked(False)
            self.assertEqual(changes.apply.text(), "Apply 1 change")
            return changes.DialogCode.Accepted

        with patch.object(suggest._Changes, "exec", untick_first):
            dialog.send()
            self.wait(dialog)
        prompt = self.request.call_args.kwargs["json"]["messages"][1]["content"]
        self.assertIn(prompt, self.review.call_args.args[3])
        self.assertNotIn("private", prompt)
        self.assertEqual(shown, [2])
        self.assertEqual(dialog.value, "Teh cat.\n\nA dog barked.")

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
        self.assertFalse(dialog.details.isHidden())
        self.assertIn("RuntimeError", dialog.report)
        self.assertNotIn("secret", dialog.report)
        self.assertNotIn("paragraph", dialog.report)

    def test_debug_details_explain_a_rejected_request_without_the_key(self):
        dialog = s._Assistant(None, "paragraph", {})
        dialog.provider.setCurrentText("Gemini")
        dialog.model.setText("wrong-model")
        dialog.key.setText("my-private-key")
        response = self.request.return_value.__enter__.return_value
        response.status_code, response.reason = 404, "Not Found"
        response.iter_content.return_value = [json.dumps(
            [{"error": {"message": "models/wrong-model is not found for my-private-key"}}]).encode()]
        dialog.send()
        self.wait(dialog)
        for expected in ("Provider: Gemini", "Model ID: wrong-model", "HTTP 404 Not Found",
                         "models/wrong-model is not found for [key]", "model ID was not found"):
            self.assertIn(expected, dialog.report)
        self.assertNotIn("my-private-key", dialog.report)
        with patch.object(s.QDialog, "exec", return_value=0):
            dialog.details.click()
        self.respond({"choices": [{"message": {"content": "Answer"}}]})
        dialog.send()
        self.wait(dialog)
        self.assertTrue(dialog.details.isHidden())
        self.assertEqual(self.request.call_args.kwargs["timeout"], (5, 180))  # searches keep 45 seconds

    def test_debug_details_cover_missing_key_and_connection_failures(self):
        dialog = s._Assistant(None, "paragraph", {})
        dialog.provider.setCurrentText("OpenAI")
        dialog.model.setText("model")
        self.keys.get_password.return_value = None
        dialog.send()
        self.wait(dialog)
        self.assertIn("No API key to send", dialog.report)
        self.request.assert_not_called()
        dialog.key.setText("sk-abcdefgh12345")
        self.request.side_effect = s.requests.ConnectionError("refused ?key=sk-abcdefgh12345")
        dialog.send()
        self.wait(dialog)
        self.assertIn("could not be reached", dialog.report)
        self.assertIn("ConnectionError: refused ?key=[key]", dialog.report)

    def test_settings_shape_the_request_and_model_is_remembered_without_the_key(self):
        settings = s.ai_settings.SettingsDialog(None)
        settings.instructions.setPlainText("Reply in French.")
        settings.quick.setPlainText("Translate this.\n\nShorten this.")
        settings.effort.setCurrentIndex(settings.effort.findData("low"))
        settings.length.setValue(500)
        settings.wait.setValue(300)
        settings.creativity.setValue(0.0)
        settings.history.setChecked(False)
        settings.label.setChecked(False)
        settings.save()

        dialog = s._Assistant(None, "paragraph", {})
        self.assertEqual([dialog.quick.itemText(i) for i in range(dialog.quick.count())],
                         ["Translate this.", "Shorten this."])
        dialog.quick.setCurrentIndex(1)
        dialog.use_quick()
        self.assertEqual(dialog.question.text(), "Shorten this.")
        dialog.provider.setCurrentText("Gemini")
        dialog.model.setText("my-model")
        dialog.key.setText("private-key")
        self.respond({"choices": [{"message": {"content": "Bonjour"}, "finish_reason": "length"}]})
        for question in ("first", "second"):
            dialog.question.setText(question)
            dialog.send()
            self.wait(dialog)
        sent = self.request.call_args.kwargs
        payload = sent["json"]
        self.assertEqual((payload["reasoning_effort"], payload["max_completion_tokens"], payload["temperature"]),
                         ("low", 500, 0.0))
        self.assertEqual([m["role"] for m in payload["messages"]], ["system", "user"])
        self.assertEqual(payload["messages"][0]["content"], "Reply in French.")
        self.assertEqual(sent["timeout"], (5, 300))
        self.assertIn("thinking effort low", self.review.call_args.args[2])
        self.assertIn("cut off", dialog.status.text())
        self.assertIn("AI draft", dialog.draft.toPlainText())
        dialog.insert()
        self.assertEqual(dialog.value, "Bonjour")

        again = s._Assistant(None, "", {})
        self.assertEqual((again.provider.currentText(), again.model.text()), ("Gemini", "my-model"))
        self.assertNotIn("private-key", Path(self.settings_file).read_text())

        restored = s.ai_settings.SettingsDialog(None)
        restored.show_values(s.ai_settings.DEFAULTS)
        restored.save()
        self.assertEqual(s.ai_settings.load(), s.ai_settings.DEFAULTS)

    def test_defaults_send_no_extra_options_and_an_empty_cut_off_reply_is_explained(self):
        dialog = s._Assistant(None, "paragraph", {})
        dialog.provider.setCurrentText("OpenAI")
        dialog.model.setText("model")
        self.respond({"choices": [{"message": {"content": ""}, "finish_reason": "length"}]})
        dialog.send()
        self.wait(dialog)
        self.assertEqual(set(self.request.call_args.kwargs["json"]), {"model", "messages"})
        self.assertIn("cut off before any text", dialog.report)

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
