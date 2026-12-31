"""Offline Obsidian import tests using a throwaway vault."""

import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QImage

import obsidian
import vault
import wiki


class ObsidianImportTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = wiki.QApplication.instance() or wiki.QApplication([])

    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory())) / "My Vault"
        picture = QImage(4, 4, QImage.Format.Format_RGB32)
        picture.fill(Qt.GlobalColor.red)
        (self.folder / "assets").mkdir(parents=True)
        self.assertTrue(picture.save(str(self.folder / "assets" / "red dot.png"), "PNG"))
        self.assertTrue(picture.save(str(self.folder / "assets" / "old.bmp"), "BMP"))
        (self.folder / "assets" / "paper.pdf").write_bytes(b"%PDF-1.4")
        self.note("Home", "---\ntags: [Science, space/planets]\naliases:\n  - Start\nrating: 5\n---\n"
                  "First line\nSecond line #idea and #2024\n"
                  "See [[Mars]], [[Planets/Mars|the red one]], [[Mars#Moons]] and [[Nowhere]].\n"
                  "| Link | Note |\n| --- | --- |\n| [[Mars\\|in a table]] | ==bright== |\n\n"
                  "> [!warning]- Take care\n> hot\n> very hot\n\n"
                  "`[[Mars]] #code ==x==`\n\n```\n[[Mars]] #block\nline one\nline two\n```\n"
                  "Fact.[^1] Aside.^[inline note]\n\n[^1]: A source.\n")
        self.note("Planets", "Folder note about planets.")
        self.note("Planets/Mars", "![[red dot.png|200]]\n![[old.bmp]]\n![dot](../assets/red%20dot.png)\n"
                  "[paper](../assets/paper.pdf) and [[Start]] and [home](../Home.md) "
                  "[web](https://example.org/#part)\n![[Home]]\n- one\n- two\n\ttabbed")
        self.note("Journal/2024/Day", "quiet")
        self.note(".trash/Old", "deleted")
        (self.folder / ".obsidian").mkdir()
        (self.folder / ".obsidian" / "app.json").write_text("{}")
        (self.folder / "Board.canvas").write_text("{}")

    def note(self, name, text):
        path = self.folder / f"{name}.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def snapshot(self):
        return {p: p.read_bytes() for p in self.folder.rglob("*") if p.is_file()}

    def test_notes_links_files_and_tags_come_across_and_the_vault_is_untouched(self):
        before = self.snapshot()
        data = vault.new("Test")
        root, summary = obsidian.import_vault(self.folder, data)
        self.assertEqual(self.snapshot(), before)
        vault.unpack(vault.pack(data))  # the result is a valid wiki
        pages = {p["title"]: (k, p) for k, p in data["pages"].items()}
        self.assertEqual(set(pages), {"My Vault", "Home", "Planets", "Mars", "Journal", "2024", "Day"})
        self.assertEqual(pages["My Vault"][0], root)
        self.assertEqual(pages["Mars"][1]["parent"], pages["Planets"][0])
        self.assertEqual(pages["Day"][1]["parent"], pages["2024"][0])
        self.assertEqual(pages["2024"][1]["parent"], pages["Journal"][0])
        self.assertEqual(pages["Planets"][1]["body"], "Folder note about planets.")

        home = pages["Home"][1]
        mars = pages["Mars"][0]
        self.assertEqual(home["tags"], ["idea", "science", "space/planets"])
        body = home["body"]
        for expected in ("First line\n\nSecond line", f"[Mars](wiki:{mars})", f"[the red one](wiki:{mars})",
                         f"| [in a table](wiki:{mars}) | {obsidian._HIGHLIGHT}bright<!--/wiki--> |",
                         "[[Nowhere]]", "> **Warning: Take care**\n>\n> hot\n>\n> very hot",
                         "`[[Mars]] #code ==x==`", "```\n[[Mars]] #block\nline one\nline two\n```",
                         "Fact.{{ref: A source.}} Aside.{{ref: inline note}}",
                         "## Properties\n\n```\naliases:\n  - Start\nrating: 5\n```"):
            self.assertIn(expected, body)
        self.assertNotIn("tags:", body)
        self.assertNotIn("[^1]", body)

        names = sorted(f["name"] for f in data["files"].values())
        self.assertEqual(names, ["old.png", "paper.pdf", "red dot.png"])
        self.assertTrue(all(mars in f["pages"] for f in data["files"].values()))
        body = pages["Mars"][1]["body"]
        dot = next(k for k, f in data["files"].items() if f["name"] == "red dot.png")
        self.assertEqual(body.count(f"(asset:{dot})"), 2)
        for expected in ("(attached file: paper.pdf)", f"[Start](wiki:{pages['Home'][0]})",
                         f"[home](wiki:{pages['Home'][0]})", "[web](https://example.org/#part)",
                         f"[Home](wiki:{pages['Home'][0]})", "- one\n- two\n\ttabbed"):
            self.assertIn(expected, body)
        for expected in ("4 notes, in 7 pages", "Links that point nowhere (1)", "Canvases",
                         "Links to a heading", "Embedded notes"):
            self.assertIn(expected, summary)

    def test_cancel_adds_nothing_and_import_adds_the_pages(self):
        path = self.folder.parent / "test.wiki"
        w = wiki.Wiki()
        self.addCleanup(w.deleteLater)
        data = vault.new("Research")
        vault.update(data, vault.uid(), vault.revision("Start page"))
        w.activate(path, data, "", vault.write(path, vault.pack(data)))
        real = wiki.QDialog.exec
        for answer, count in ((0, 1), (1, 8)):
            def respond(dialog):
                if dialog.windowTitle() == "Import Obsidian vault":
                    return answer
                return real(dialog)

            with patch.object(wiki.QFileDialog, "getExistingDirectory", return_value=str(self.folder)), \
                    patch.object(wiki.QDialog, "exec", respond):
                w.import_obsidian()
            self.assertEqual(len(vault.unpack(path.read_bytes())["pages"]), count)
        self.assertEqual(w.title.text(), "My Vault")


if __name__ == "__main__":
    unittest.main()
