"""References, spelling, navigation, export and asking the wiki; all offline."""

import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QPointF, QSettings, Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QAbstractItemView, QApplication, QMenu, QMessageBox

import askwiki
import citations
import exporter
import navigation
import obsidian
import services
import spelling
import vault
import wiki
from editor import Editor, Viewer

BIB = r"""
@string{jx = "Journal of " # "Examples"}
@comment{ignored}
@article{key1,
  author = {M{\"u}ller, Hans and Jane {van} Dyke and {World Health Organization}},
  title = {The {DNA} of \textit{Cities} \& Towns},
  journal = jx, year = 2020, doi = "https://doi.org/10.1000/xyz_1",
}
@book(key2, title="Second \'Etude", publisher={Press}, date={2019-05-01}, url={https://example.org/a_b})
@misc{broken, title = {Never closed
"""
RID = "abcdef" + "0" * 26
RECORD = dict(title="On Cities", authors="Jane Smith, John Doe", year="2020", journal="Urban Letters",
              doi="10.1000/abc", url="")


class FeatureTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory()))
        for module in (spelling, services.ai_settings):
            self.enterContext(patch.object(module, "preferences", side_effect=lambda m=module.__name__: QSettings(
                str(self.folder / f"{m}.ini"), QSettings.Format.IniFormat)))
        spelling.speller.cache_clear()
        self.addCleanup(spelling.speller.cache_clear)

    def make_wiki(self, pages):
        """pages: (title, body, parent title or "", tags)."""
        data, ids = vault.new("Notes"), {}
        for title, *_ in pages:
            ids[title] = vault.uid()
        for title, body, parent, tags in pages:
            for other, key in ids.items():
                body = body.replace("{%s}" % other, key)
            vault.update(data, ids[title], vault.revision(title, body, ids.get(parent, ""), tags))
        window = wiki.Wiki()
        self.addCleanup(window.close)
        self.addCleanup(setattr, window, "dirty", False)
        path = self.folder / "notes.wiki"
        window.activate(path, data, "", vault.write(path, vault.pack(data)))
        return window, ids

    def test_bibtex_is_read_and_written(self):
        first, second = citations.parse_bibtex(BIB)[:2]
        self.assertEqual(first["authors"], "Hans Müller, Jane van Dyke, World Health Organization")
        self.assertEqual((first["title"], first["journal"], first["year"], first["doi"]),
                         ("The DNA of Cities & Towns", "Journal of Examples", "2020", "10.1000/xyz_1"))
        self.assertEqual((second["title"], second["journal"], second["year"], second["url"]),
                         ("Second Étude", "Press", "2019", "https://example.org/a_b"))
        again = citations.parse_bibtex(citations.to_bibtex({RID: first}))
        self.assertEqual(again, [first])
        europe = citations.to_bibtex({RID: dict(RECORD, authors="Smith J, Doe AB.")})
        self.assertIn("author = {Smith, J and Doe, AB.}", europe)
        self.assertEqual(citations.cite_key(RID, RECORD), "Smith2020-abcdef")
        self.assertEqual(citations.find({RID: RECORD}, "Renamed1999-abcdef"), RID)
        self.assertIsNone(citations.find({RID: RECORD}, "Smith2020-ffffff"))

    def test_research_imports_bibtex_once_and_exports_it(self):
        source, target = self.folder / "in.bib", self.folder / "out.bib"
        source.write_text("@article{a, title={On Cities}, year={2020}, doi={10.1000/abc}}", encoding="utf-8")
        dialog = services._Research(None, {}, {})
        self.addCleanup(dialog.deleteLater)
        with patch.object(services.QFileDialog, "getOpenFileName", return_value=(str(source), "")):
            dialog.import_bibtex()
            self.assertIn("1 record(s) added", dialog.status.text())
            dialog.import_bibtex()
            self.assertIn("0 record(s) added, 1 already", dialog.status.text())
        self.assertEqual([record["title"] for record in dialog.records.values()], ["On Cities"])
        with patch.object(services.QFileDialog, "getSaveFileName", return_value=(str(target), "")):
            dialog.export_bibtex()
        self.assertIn("On Cities", target.read_text(encoding="utf-8"))

    def test_citations_are_numbered_once_and_listed(self):
        viewer = Viewer()
        self.addCleanup(viewer.close)
        viewer.records = {RID: RECORD}
        editor = Editor()
        self.addCleanup(editor.close)
        viewer.render("A.{{cite:Smith2020-abcdef}} B.{{ref: A note}} C.{{cite:Smith2020-abcdef}} "
                      "D.{{cite:Gone-123456}}", editor.images)
        text = viewer.toPlainText()
        self.assertTrue(text.startswith("A.[1] B.[2] C.[1] D.[3]"), text)
        self.assertIn("1. ↑ Jane Smith, John Doe (2020). On Cities. Urban Letters. https://doi.org/10.1000/abc", text)
        self.assertIn("3. ↑ Missing library record: Gone-123456", text)
        self.assertEqual(text.count("On Cities"), 1)

    def test_spelling_underlines_words_but_not_code_links_or_british_spellings(self):
        speller = spelling.speller()
        for word in ("colour", "organise", "centre", "travelled", "don't", "DNA", "iPhone", "datasets"):
            self.assertFalse(speller.misspelled(word), word)
        for word in ("recieve", "populaton", "colourr"):
            self.assertTrue(speller.misspelled(word), word)
        editor = Editor()
        self.addCleanup(editor.close)
        source = "A populaton 😀 of [citty](wiki:abc) `qzx` https://exmaple.org {{cite:Smth-1}}\n\n```\nzzqy\n```"
        editor.load(source, {})
        editor.raw.check_spelling()
        self.assertEqual([word for _, word in editor.raw._marks], ["populaton", "citty"])
        self.assertEqual([cursor.selectedText() for cursor, _ in editor.raw._marks], ["populaton", "citty"])
        editor.load("Teh town has a populaton.\n\n`qzx`", {})
        editor.tabs.setCurrentIndex(Editor.VISUAL)
        editor.visual.check_spelling()
        self.assertEqual([word for _, word in editor.visual._marks], ["Teh", "populaton"])
        self.assertEqual(len(editor.visual.extraSelections()), 2)
        menu = editor.visual.createStandardContextMenu()
        self.addCleanup(menu.deleteLater)
        editor.visual._spelling_menu(menu, editor.visual._marks[1][0].selectionStart() + 2)
        next(a for a in menu.actions() if a.text() == "population").trigger()
        self.assertIn("a population.", editor.source())
        speller.add("Teh")
        editor.visual.check_spelling()
        self.assertEqual(editor.visual._marks, [])
        self.assertIn("teh", spelling.Speller().personal)  # Remembered on this computer.
        editor.set_spelling(False)
        self.assertEqual(editor.visual.extraSelections(), [])

    def test_back_forward_and_quick_open(self):
        window, ids = self.make_wiki([("Home", "", "", []), ("Paris", "", "", []),
                                      ("Day trips", "", "Paris", [])])
        self.assertFalse(window.actions_by_name["Back"].isEnabled())
        window.navigate(ids["Paris"])
        window.navigate(ids["Day trips"])
        window.go(-1)
        self.assertEqual(window.current, ids["Paris"])
        window.go(-1)
        window.go(1)
        self.assertEqual(window.current, ids["Paris"])
        window.navigate(ids["Home"])  # Going somewhere new drops the forward list.
        self.assertFalse(window.actions_by_name["Forward"].isEnabled())
        self.assertEqual([navigation.match_rank(query, "Day trips") for query in ("day", "tri", "y t", "dtp", "zz")],
                         [0, 1, 2, 3, None])
        def pick(dialog):
            dialog.box.setText("trip")
            self.assertIn("Paris", dialog.listing.item(0).text())
            return 1

        with patch.object(navigation.QuickOpen, "exec", pick):
            window.quick_open()
        self.assertEqual(window.current, ids["Day trips"])

    def test_dragging_a_page_changes_its_parent_but_never_into_itself(self):
        window, ids = self.make_wiki([("Home", "", "", []), ("Paris", "", "", []), ("Trips", "", "Paris", [])])
        tree = window.tree
        drop = QAbstractItemView.DropIndicatorPosition
        trips = window.nodes[ids["Trips"]]
        self.assertEqual(tree.new_parent(trips, drop.OnItem), ids["Trips"])
        self.assertEqual(tree.new_parent(trips, drop.AboveItem), ids["Paris"])
        self.assertEqual(tree.new_parent(None, drop.OnViewport), "")
        window.navigate(ids["Home"])
        with patch("wiki.message", return_value=wiki.B.Cancel):
            tree.moved.emit(ids["Trips"], ids["Home"])
        self.assertEqual(window.data["pages"][ids["Trips"]]["parent"], ids["Paris"])
        with patch("wiki.message", return_value=wiki.B.Yes) as asked:
            tree.moved.emit(ids["Paris"], ids["Trips"])
            self.assertIn("inside itself", asked.call_args.args[1])
            tree.moved.emit(ids["Trips"], ids["Home"])
        self.assertEqual(window.data["pages"][ids["Trips"]]["parent"], ids["Home"])
        self.assertEqual(window.current, ids["Home"])

    def test_last_wiki_reopens_unless_turned_off(self):
        window, _ = self.make_wiki([("Home", "", "", [])])
        session = QSettings(str(self.folder / "session.ini"), QSettings.Format.IniFormat)
        window.reopen_last(session)
        window.activate(window.path, window.data, "", window.previous)
        again = wiki.Wiki()
        self.addCleanup(again.close)
        again.reopen_last(session)
        self.assertEqual(again.path, window.path.resolve())
        again.actions_by_name["Reopen last wiki"].trigger()
        third = wiki.Wiki()
        self.addCleanup(third.close)
        third.reopen_last(session)
        self.assertIsNone(third.path)

    def test_declined_conversion_keeps_the_ai_reply(self):
        window, _ = self.make_wiki([("Home", "Intro.", "", [])])
        window.edit_button.click()
        window.editor.tabs.setCurrentIndex(Editor.VISUAL)
        with patch.object(QMessageBox, "exec", return_value=QMessageBox.StandardButton.Cancel), \
                patch("wiki.message"):
            window.insert_assistance("* one\n* two")
        self.assertEqual(window.editor.source(), "Intro.\n\n* one\n* two")

    def test_citation_is_inserted_from_the_library(self):
        window, ids = self.make_wiki([("Home", "Cities grow.", "", [])])
        window.data["records"] = {RID: RECORD}
        with patch.object(wiki._CitationDialog, "exec", return_value=1):
            window.insert_citation()
        self.assertEqual(window.editor.source(), "Cities grow.{{cite:Smith2020-abcdef}}")
        window.view_button.click()
        self.assertIn("On Cities", window.viewer.toPlainText())

    def test_export_can_be_imported_again(self):
        window, ids = self.make_wiki([
            ("Paris", "<!--wiki:infobox=Right-->\nCity of light\nCountry: France\n<!--/wiki-->\n\n"
                      "See [trips](wiki:{Trips}).{{ref: Guide}} "
                      "<!--wiki:ink=1f1f1f;mark=fff176-->Bright<!--/wiki--> `{{ref: code}}`", "", ["travel", "big city"]),
            ("Trips", "Back to [Paris](wiki:{Paris}).{{cite:Smith2020-abcdef}}", "Paris", []),
            ("What: is/this?", "Odd name.", "", [])])
        data = window.data
        data["records"] = {RID: RECORD}
        file_id = vault.uid()
        data["files"][file_id] = dict(name="map.png", blob=b"\x89PNG\r\n\x1a\nmap", pages=[ids["Trips"]])
        files = exporter.build(data, lambda block: None)
        self.assertEqual(set(files), {"Paris/Paris.md", "Paris/Trips.md", "What- is-this-.md",
                                      "attachments/map.png", "references.bib"})
        paris = files["Paris/Paris.md"].decode()
        for expected in ("| **Country** | France |", "[trips](Trips.md)", "==Bright==", "`{{ref: code}}`",
                         "[^1]: Guide", '  - "big-city"'):
            self.assertIn(expected, paris)
        self.assertNotIn("<!--wiki", paris)
        trips = files["Paris/Trips.md"].decode()
        self.assertIn("[Paris](Paris.md)", trips)
        self.assertIn("(../attachments/map.png)", trips)
        self.assertIn("[^1]: Jane Smith", trips)
        folder = exporter.write(self.folder, "Notes", files)
        self.assertEqual(exporter.write(self.folder, "Notes", files).name, "Notes (2)")
        imported = vault.new("Again")
        obsidian.import_vault(folder, imported)
        titles = {page["title"]: key for key, page in imported["pages"].items()}
        self.assertTrue({"Paris", "Trips"} <= set(titles))
        self.assertEqual(imported["pages"][titles["Trips"]]["parent"], titles["Paris"])
        self.assertIn(f"(wiki:{titles['Paris']})", imported["pages"][titles["Trips"]]["body"])
        self.assertIn("travel", imported["pages"][titles["Paris"]]["tags"])

    def test_asking_the_wiki_sends_relevant_pages_and_links_the_answer(self):
        window, ids = self.make_wiki([("Paris", "The Seine crosses the city.", "", []),
                                      ("Bread", "Flour and water.", "", []),
                                      ("Rivers", "The Seine and the Thames are rivers.", "", ["water"])])
        documents = window.documents_to_ask()
        self.assertEqual([doc["title"] for doc in askwiki.rank("Which rivers? The Seine", documents)],
                         ["Rivers", "Paris"])
        self.assertEqual(askwiki.tidy(f"[Paris](wiki:{ids['Paris']}) [no](wiki:bad) ![x](file:///c) [w](http://a)",
                                      {ids["Paris"]}), f"[Paris](wiki:{ids['Paris']}) no x w")
        answer = f"It is the Seine. [Paris](wiki:{ids['Paris']})"
        with patch.object(services.requests.Session, "request") as request, \
                patch.object(services, "keyring") as keys, \
                patch.object(services, "_review", return_value=True) as review:
            keys.get_password.return_value = "key"
            response = request.return_value.__enter__.return_value
            response.status_code = 200
            response.iter_content.return_value = [json.dumps(
                {"choices": [{"message": {"content": answer}}]}).encode()]
            window.ask_wiki()
            dialog = window.ask_dialog
            dialog.provider.setCurrentText("OpenAI")
            dialog.model.setText("model")
            dialog.question.setText("Which river crosses the city?")
            dialog.rank_now()
            dialog.send()
            for _ in range(100):
                if not dialog.timer.isActive():
                    break
                QTest.qWait(20)
        sent = request.call_args.kwargs["json"]["messages"][1]["content"]
        self.assertIn(sent, review.call_args.args[3])
        self.assertNotIn("Flour", sent)
        self.assertIn("It is the Seine.", dialog.output_view.toPlainText())
        window.navigate(ids["Bread"])
        dialog.open_link(wiki.QUrl(f"wiki:{ids['Paris']}"))
        self.assertEqual(window.current, ids["Paris"])
        dialog.reject()
        window.ask_wiki()  # Reopening keeps the answer and can send again.
        self.assertIs(window.ask_dialog, dialog)
        self.assertFalse(dialog.cancelled.is_set())
        self.assertIn("It is the Seine.", dialog.output_view.toPlainText())
        dialog.save_answer()
        self.assertEqual(window.data["pages"][window.current]["title"], "Which river crosses the city?")
        self.assertIn("claims unverified", window.data["pages"][window.current]["body"])


if __name__ == "__main__":
    unittest.main()
