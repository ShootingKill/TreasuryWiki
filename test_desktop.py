import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import wiki
import vault


class DesktopTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = wiki.QApplication.instance() or wiki.QApplication([])

    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "test.wiki"
        self.w = wiki.Wiki()
        self.addCleanup(self.w.deleteLater)
        self.root = vault.uid()
        data = vault.new("Research")
        vault.update(data, self.root, vault.revision("Home"))
        token = vault.write(self.path, vault.pack(data))
        self.w.activate(self.path, data, "", token)

    def test_link_navigation_save_search_delete(self):
        w = self.w
        w.add_page("Child", f"[Parent](wiki:{self.root})", self.root)
        child = w.current
        w.navigate(self.root)
        self.assertIn("Child", w.related.item(0).text())
        w.editor.insert("solstice")
        self.assertTrue(w.dirty)
        with patch("wiki.message", return_value=wiki.B.Cancel):
            w.navigate(child)
        self.assertEqual(w.current, self.root)
        w.title.setText("New name")
        self.assertTrue(w.save())
        self.assertEqual(vault.unpack(self.path.read_bytes())["pages"][self.root]["title"], "New name")
        w.query.setText("solstice")
        w.search()
        self.assertEqual(w.results.count(), 1)
        with patch("wiki.message", return_value=wiki.B.Yes):
            w.delete()
        w.search()
        self.assertFalse(w.results.count())
        self.assertFalse(w.data["pages"])

    def test_related_panel_lists_pages_sharing_tags(self):
        w = self.w
        w.add_page("Astronomy", "", self.root)
        sibling = w.current
        w.edit_button.click()
        w.tags.setText("science, stars")
        w.modified()
        self.assertTrue(w.save())
        w.add_page("Chemistry", "", self.root)
        w.edit_button.click()
        w.tags.setText("science, lab")
        w.modified()
        self.assertTrue(w.save())
        w.navigate(sibling)
        related = [w.related.item(i) for i in range(w.related.count())]
        hit = next(i for i in related if "Chemistry" in i.text())
        self.assertIn("science", hit.text())
        self.assertEqual(hit.data(wiki.ROLE)[0], "Related")
        w.result_open(hit)
        self.assertEqual(w.title.text(), "Chemistry")

    def test_reading_shows_a_heading_and_tag_labels_and_editing_shows_fields(self):
        w = self.w
        w.add_page("Stars", "Text.", self.root)
        w.edit_button.click()
        self.assertFalse(w.title.isHidden() or w.tags.isHidden())
        self.assertTrue(w.heading.isHidden() and w.chips.isHidden())
        w.title.setText("Bright stars")
        w.tags.setText(" science, , sky ")
        w.modified()
        w.view_button.click()
        self.assertTrue(w.title.isHidden() and w.tags.isHidden())
        self.assertEqual(w.heading.text(), "Bright stars")
        self.assertEqual(w.chips.tags, ["science", "sky"])

    def test_side_bar_hides_and_is_remembered_and_find_brings_it_back(self):
        import appearance
        from PyQt6.QtCore import QSettings
        path = str(self.path.with_suffix(".ini"))
        w = self.w
        with patch.object(appearance, "preferences", side_effect=lambda: QSettings(path, QSettings.Format.IniFormat)):
            w.side_button.click()
            self.assertTrue(w.side.isHidden())
            self.assertFalse(w.actions_by_name["Side bar"].isChecked())
            other = wiki.Wiki()
            self.addCleanup(other.deleteLater)
            self.assertTrue(other.side.isHidden())
        w.actions_by_name["Find"].trigger()
        self.assertFalse(w.side.isHidden())

    def test_linked_list_hides_when_empty_and_filters_show_their_count(self):
        w = self.w
        w.add_page("Alone", "[gone](wiki:" + "f" * 32 + ")", "")
        self.assertEqual(w.related.item(0).text(), "Broken page link: gone")
        w.add_page("Empty", "", "")
        self.assertTrue(w.linked.isHidden())
        w.edit_button.click()
        w.tags.setText("science")
        w.modified()
        self.assertTrue(w.save())
        self.assertTrue(w.filter_panel.isHidden())
        w.filters.item(0).setSelected(True)
        self.assertEqual(w.filters_button.text(), "Filters (1)")
        w.clear_search()
        self.assertEqual(w.filters_button.text(), "Filters")

    def test_accepted_suggestions_are_one_undo_step_from_view(self):
        w = self.w
        w.add_page("Notes", "Teh cat.\n\nTeh dog.", "")
        with patch("wiki.suggest.edit", return_value="The cat.\n\nThe dog.") as edit:
            w.suggest_edits("Fix spelling")
        self.assertEqual(edit.call_args.args[1], "Teh cat.\n\nTeh dog.")
        self.assertEqual(edit.call_args.args[4], "Fix spelling")
        self.assertEqual(w.editor.source(), "The cat.\n\nThe dog.")
        self.assertTrue(w.dirty)
        self.assertFalse(w.editor.isHidden())
        w.editor.raw.undo()
        self.assertEqual(w.editor.source(), "Teh cat.\n\nTeh dog.")
        with patch("wiki.suggest.edit", return_value=None):
            w.suggest_edits()
        self.assertEqual(w.editor.source(), "Teh cat.\n\nTeh dog.")

    def test_table_of_contents_jumps_to_heading_and_hides_when_sparse(self):
        w = self.w
        body = "# Overview\n\nIntro text.\n\n## Details\n\nMore text.\n\n## Notes\n\nFinal text."
        w.add_page("Guide", body, self.root)
        self.assertFalse(w.toc.isHidden())
        self.assertEqual(w.toc.topLevelItemCount(), 1)
        details = w.toc.topLevelItem(0).child(0)
        self.assertEqual(details.text(0), "Details")
        w.toc_jump(details)
        self.assertEqual(w.viewer.textCursor().block().text(), "Details")
        w.edit_button.click()
        self.assertTrue(w.toc.isHidden())
        w.view_button.click()
        self.assertFalse(w.toc.isHidden())
        w.add_page("Short", "# Only heading", self.root)
        self.assertTrue(w.toc.isHidden())

    def test_toc_jump_unfolds_a_collapsed_ancestor_section(self):
        w = self.w
        body = "# Overview\n\nIntro text.\n\n## Details\n\nMore text."
        w.add_page("Guide", body, self.root)
        overview = w.viewer.document().begin()
        w.viewer._toggle_fold(overview)
        details_block = w.viewer.document().findBlockByNumber(2)
        self.assertFalse(details_block.isVisible())
        details_item = w.toc.topLevelItem(0).child(0)
        w.toc_jump(details_item)
        self.assertTrue(details_block.isVisible())
        self.assertEqual(w.viewer.textCursor().block().text(), "Details")

    def test_infobox_dialog_inserts_floated_box(self):
        w = self.w
        from PyQt6.QtCore import QBuffer, QIODevice, Qt
        from PyQt6.QtGui import QImage
        buf = QBuffer()
        buf.open(QIODevice.OpenModeFlag.WriteOnly)
        image = QImage(4, 4, QImage.Format.Format_RGB32)
        image.fill(Qt.GlobalColor.blue)
        self.assertTrue(image.save(buf, "PNG"))
        source = self.path.with_name("flag.png")
        source.write_bytes(bytes(buf.data()))
        w.navigate(self.root)
        w.upload(True, [str(source)])
        key = next(iter(w.data["files"]))

        def fake_exec(dialog):
            dialog.side.setCurrentText("Left")
            dialog.image.setCurrentIndex(dialog.image.findData(key))
            dialog.sentence.setText("A flag: *blue* [new].")
            dialog.facts.setPlainText("Capital: Paris")
            return 1

        w.edit_button.click()  # Visual, where generated Markdown used to prompt for review.
        with patch.object(wiki._InfoboxDialog, "exec", fake_exec), \
                patch.object(wiki.QMessageBox, "exec") as prompt:
            w.infobox()
        prompt.assert_not_called()
        source_md = w.editor.source()
        self.assertIn("<!--wiki:infobox=Left-->", source_md)
        self.assertIn(f"![flag.png](asset:{key})", source_md)
        self.assertIn(": A flag: *blue* \\[new\\].\nCapital: Paris", source_md)
        with patch.object(wiki._InfoboxDialog, "exec", return_value=0):
            w.infobox()
        self.assertEqual(w.editor.source(), source_md)

    def test_canvas_drawing_is_applied_saved_and_searchable(self):
        w = self.w

        def draw(dialog):
            dialog.add(dict(type="card", color="#1f1f1f", x=0, y=0, text="nebula"))
            dialog.add(dict(type="rect", color="#1f1f1f", x=0, y=120, w=48, h=36))
            dialog.selection = {1}
            dialog.delete()
            self.assertEqual(len(dialog.records()), 1)
            dialog.undo()
            self.assertEqual(len(dialog.records()), 2)
            dialog.undo()
            return 1

        with patch.object(wiki.QInputDialog, "getText", return_value=("Board", True)), \
                patch.object(wiki.board.CanvasDialog, "exec", draw):
            w.new_canvas()
        board_page = w.current
        self.assertTrue(w.dirty)
        self.assertFalse(w.canvas_button.isHidden())
        self.assertTrue(w.save())
        saved = vault.unpack(self.path.read_bytes())["pages"][board_page]["body"]
        self.assertEqual([item["text"] for item in wiki.canvas.load(saved)], ["nebula"])
        w.query.setText("nebula")
        w.search()
        self.assertEqual(w.results.count(), 1)
        w.query.setText("color")
        w.search()
        self.assertEqual(w.results.count(), 0)

    def test_canvas_arrows_follow_cards_and_stay_consistent(self):
        dialog = wiki.board.CanvasDialog(self.w, [], pages={self.root: "Home"})
        for x in (0, 480):
            dialog.add(dict(type="card", color="#1f1f1f", x=x, y=0, text="note"))
        dialog.commit_draft(dict(type="arrow", color="#1f1f1f", points=[[10, 10], [490, 10]]), [0, 1])
        first, second, arrow = dialog.records()
        self.assertEqual((arrow["from"], arrow["to"]), (first["id"], second["id"]))
        self.assertEqual(arrow["points"][0][0], 240)  # leaves the side facing the other card
        dialog.selection = {1}
        dialog.nudge(0, 600)
        moved = dialog.records()[2]["points"]
        self.assertNotEqual(moved, arrow["points"])
        self.assertEqual(moved[1], [600, 600])  # now enters the top of the lower card
        dialog.undo()
        self.assertEqual(dialog.records(), [first, second, arrow])
        dialog.select_all()
        dialog.duplicate()
        copies = dialog.records()[3:]
        self.assertEqual((copies[2]["from"], copies[2]["to"]), (copies[0]["id"], copies[1]["id"]))
        self.assertNotIn(copies[0]["id"], (first["id"], second["id"]))
        dialog.selection = {0}
        dialog.delete()
        self.assertEqual([r["type"] for r in dialog.records()], ["card", "card", "card", "arrow"])
        dialog.selection = {0}
        with patch.object(wiki.board.QInputDialog, "getItem", return_value=("1. Home", True)):
            dialog.link_page()
        self.assertEqual(dialog.records()[0]["link"], f"wiki:{self.root}")
        self.assertEqual(wiki.canvas.load(wiki.canvas.dumps(dialog.records())), dialog.records())

    def test_canvas_text_is_written_in_place_and_escape_cancels(self):
        from PyQt6.QtCore import QPoint, Qt
        from PyQt6.QtTest import QTest
        dialog = wiki.board.CanvasDialog(self.w, [])
        self.addCleanup(dialog.deleteLater)
        dialog.show()
        self.app.processEvents()
        QTest.mouseDClick(dialog.board.viewport(), Qt.MouseButton.LeftButton, pos=QPoint(300, 200))
        QTest.keyClicks(dialog.textbox, "idea")
        QTest.keyClick(dialog.textbox, Qt.Key.Key_Return, Qt.KeyboardModifier.ControlModifier)
        self.assertEqual([r["text"] for r in dialog.records()], ["idea"])
        dialog.start_edit(0)
        QTest.keyClicks(dialog.textbox, "changed")
        QTest.keyClick(dialog.textbox, Qt.Key.Key_Escape)
        self.assertEqual(dialog.records()[0]["text"], "idea")
        self.assertTrue(dialog.isVisible())
        dialog.new_card(dialog.board.mapToScene(QPoint(100, 100)))
        dialog.finish_edit()
        self.assertEqual(len(dialog.records()), 1)  # an empty card is not kept
        dialog.undo()
        self.assertEqual(dialog.records(), [])
        dialog.done(0)

    def test_canvas_page_card_opens_its_page_from_view(self):
        from PyQt6.QtCore import QPointF, Qt
        from PyQt6.QtGui import QTextCursor
        from PyQt6.QtTest import QTest
        w = self.w
        card = dict(type="card", color="#1f1f1f", x=0, y=0, text="Home", link=f"wiki:{self.root}")
        w.show()
        w.add_page("Map", wiki.canvas.dumps([card]), "")
        self.app.processEvents()
        doc = w.viewer.document()
        position = doc.toPlainText().index("\ufffc")
        cursor = QTextCursor(doc)
        cursor.setPosition(position + 1)
        size = w.viewer.images.intrinsicSize(doc, position, cursor.charFormat())
        cursor.setPosition(position)
        centre = QPointF(w.viewer.cursorRect(cursor).topLeft()) + QPointF(size.width(), size.height()) / 2
        QTest.mouseClick(w.viewer.viewport(), Qt.MouseButton.LeftButton, pos=centre.toPoint())
        self.assertEqual(w.current, self.root)
        self.assertIn("Map", w.related.item(0).text())  # the card counts as a backlink

    def test_canvas_cancel_asks_before_discarding(self):
        dialog = wiki.board.CanvasDialog(self.w, [])
        dialog.add(dict(type="arrow", color="#000000", points=[[0, 0], [50, 50]]))
        buttons = wiki.QMessageBox.StandardButton
        with patch.object(wiki.board.QMessageBox, "question", return_value=buttons.Cancel):
            dialog.show()
            dialog.reject()
        self.assertTrue(dialog.isVisible())
        with patch.object(wiki.board.QMessageBox, "question", return_value=buttons.Discard):
            dialog.reject()
        self.assertFalse(dialog.isVisible())

    def test_tag_pane_nests_tags_and_graph_opens_pages(self):
        w = self.w
        w.add_page("Child", f"[Home](wiki:{self.root})", self.root)
        child = w.current
        w.edit_button.click()
        w.tags.setText("science/physics, science")
        w.modified()
        self.assertTrue(w.save())
        science = w.tag_nodes["science"]
        self.assertEqual(science.text(0), "#science (1)")
        self.assertIs(w.tag_nodes["science/physics"].parent(), science)
        w.navigate(self.root)
        w.tree_tag_open(w.tag_nodes["science/physics"].child(0))
        self.assertEqual(w.current, child)
        nodes, edges = wiki.graph.build(w.data["pages"], children=True, tags=True)
        self.assertEqual(len(nodes), 4)
        self.assertEqual(sorted(edges.values()), ["link", "tag", "tag"])  # a link replaces the hierarchy edge
        w.add_page("Unrelated", "", "")
        everything = wiki.graph.build(w.data["pages"])
        kept, joined = wiki.graph.nearby(*everything, child)
        self.assertEqual({key for _, key in kept}, {self.root, child})
        self.assertEqual(list(joined.values()), ["link"])
        w.navigate(self.root)

        def pick(dialog):
            dialog.choose(("page", child))
            return 1

        with patch.object(wiki.graph.GraphDialog, "exec", pick):
            w.graph_view()
        self.assertEqual(w.current, child)

    def test_infobox_dialog_edits_the_box_at_the_cursor(self):
        w = self.w
        image = vault.uid()
        body = ("Intro.\n\n" + wiki.infobox_markdown("Right", ("my_flag.png", image), [
            ("A sentence.",), ("Code\\_name", "a\\_b"), ("Site", "[x](https://example.org)")]) + "\n\nOutro.")
        w.add_page("Box", body, self.root)
        w.edit_button.click()
        w.editor.visual.setTextCursor(w.editor.visual.document().find("A sentence"))
        seen = []

        def change(dialog):
            seen.append(dialog.values())
            dialog.side.setCurrentText("Left")
            dialog.sentence.setText("Changed: yes")
            return 1

        with patch.object(wiki._InfoboxDialog, "exec", change):
            w.editor._action("Infobox")
        self.assertEqual(seen, [("Right", image, "A sentence.", "Code_name: a_b\nSite: [x](https://example.org)")])
        changed = body.replace("=Right", "=Left").replace("A sentence.", ": Changed: yes")
        self.assertEqual(w.editor.source(), changed)
        self.assertTrue(w.dirty)
        w.editor._action("Undo")
        self.assertIn("infobox=Right", w.editor.source())
        self.assertIn("A sentence.", w.editor.source())
        self.assertEqual(w.editor.source().count("infobox="), 1)
        before = w.editor.source()
        with patch.object(wiki._InfoboxDialog, "exec", return_value=1):
            w.editor._action("Infobox")
        self.assertEqual(w.editor.source(), before)

    def test_unsaved_edits_are_recovered_after_a_crash(self):
        for password in ("", "secret"):
            with self.subTest(password=password):
                w = self.w
                if password:
                    self.assertTrue(w.commit(dict(w.data), password=password))
                w.edit_button.click()
                w.title.setText("Unsaved title")
                w.editor.insert("lost words")
                w.save_draft()  # the timer does this a few seconds after typing
                draft = vault.draft_path(self.path)
                self.assertEqual(b"lost words" in draft.read_bytes(), not password)
                again = wiki.Wiki()
                self.addCleanup(again.deleteLater)
                raw = self.path.read_bytes()
                with patch("wiki.message", return_value=wiki.B.Yes):
                    again.activate(self.path, vault.unpack(raw, password), password, vault.digest(raw))
                self.assertEqual(again.title.text(), "Unsaved title")
                self.assertIn("lost words", again.editor.source())
                self.assertTrue(again.dirty)
                self.assertTrue(again.save())
                self.assertFalse(draft.exists())
                w.dirty = False
                w.activate(self.path, again.data, password, again.previous)

    def test_discarding_edits_removes_the_draft(self):
        w = self.w
        w.edit_button.click()
        w.editor.insert("temporary")
        w.save_draft()
        with patch("wiki.message", return_value=wiki.B.Discard):
            self.assertTrue(w.leave())
        self.assertFalse(vault.draft_path(self.path).exists())

    def test_recycle_bin_restores_and_purges_subtrees(self):
        w = self.w
        attachment = self.path.with_name("a.txt")
        attachment.write_bytes(b"data")
        w.add_page("Parent", "", "")
        parent = w.current
        w.upload(True, [str(attachment)])
        w.add_page("Child", "", parent)
        child = w.current
        w.navigate(parent)
        with patch("wiki.message", return_value=wiki.B.Yes):
            w.delete()
        stored = vault.unpack(self.path.read_bytes())
        self.assertEqual(set(stored["pages"]), {self.root})
        self.assertEqual(next(iter(stored["files"].values()))["pages"], [])

        def press(code):
            return patch.object(wiki.QDialog, "exec", return_value=code)

        with press(1):
            w.recycle_bin()
        self.assertEqual(w.current, parent)
        self.assertEqual(w.data["pages"][child]["parent"], parent)
        self.assertEqual(next(iter(w.data["files"].values()))["pages"], [parent])
        self.assertNotIn("trash", vault.unpack(self.path.read_bytes()))
        with patch("wiki.message", return_value=wiki.B.Yes):
            w.delete()
            with press(3):
                w.recycle_bin()
        self.assertNotIn("trash", w.data)

    def test_revision_comparison_marks_removed_and_added_lines(self):
        marked = wiki.diff_html("same\nold <b>", "same\nnew", False)
        self.assertIn('#fddede;">old &lt;b&gt;', marked)
        self.assertIn('#d9f4e2;">new', marked)
        self.assertIn('pre-wrap;">same', marked)

    def test_typing_brackets_suggests_and_links_pages(self):
        from PyQt6.QtCore import Qt
        from PyQt6.QtTest import QTest
        w = self.w
        w.add_page("Astronomy", "", "")
        target = w.current
        w.add_page("Notes", "Start", "")
        w.show()
        w.edit_button.click()
        for tab in (wiki.Editor.VISUAL, wiki.Editor.MARKDOWN):
            with self.subTest(tab=tab):
                w.editor.tabs.setCurrentIndex(tab)
                edit = w.editor.stack.currentWidget()
                edit.moveCursor(edit.textCursor().MoveOperation.End)
                QTest.keyClicks(edit, " [[astr")
                self.assertFalse(edit.suggestions.isHidden())
                QTest.keyClick(edit, Qt.Key.Key_Return)
                QTest.keyClicks(edit, " after")
                self.assertTrue(edit.suggestions.isHidden())
                self.assertIn(f"[Astronomy](wiki:{target}) after", w.editor.source())
                self.assertNotIn("[[", w.editor.source())

    def test_pasted_picture_is_stored_and_inserted_without_saving_the_draft(self):
        from PyQt6.QtCore import QMimeData, Qt
        from PyQt6.QtGui import QImage
        w = self.w
        w.edit_button.click()
        w.editor.insert("draft text")
        picture = QImage(8, 8, QImage.Format.Format_RGB32)
        picture.fill(Qt.GlobalColor.red)
        clipboard = QMimeData()
        clipboard.setImageData(picture)
        w.editor.visual.insertFromMimeData(clipboard)
        key, stored = next(iter(w.data["files"].items()))
        self.assertEqual((stored["pages"], stored["name"][-4:]), ([self.root], ".png"))
        self.assertIn(f"(asset:{key})", w.editor.source())
        self.assertIn("draft text", w.editor.source())
        self.assertTrue(w.dirty)
        self.assertEqual(vault.unpack(self.path.read_bytes())["pages"][self.root]["body"], "")

    def test_template_daily_note_and_pdf(self):
        w = self.w
        w.add_page("Daily note", "## Plan for {{date}}", "", ["template"])
        w.daily_note()
        today = wiki.date.today().isoformat()
        note = w.current
        self.assertEqual(w.title.text(), today)
        self.assertEqual(w.data["pages"][w.data["pages"][note]["parent"]]["title"], "Journal")
        self.assertIn(f"## Plan for {today}", w.editor.source())
        count = len(w.data["pages"])
        w.navigate(self.root)
        w.daily_note()
        self.assertEqual((w.current, len(w.data["pages"])), (note, count))
        pdf = self.path.with_name("note.pdf")
        with patch("wiki.target", return_value=pdf):
            w.export_pdf()
        self.assertTrue(pdf.read_bytes().startswith(b"%PDF"))

    def test_hover_preview_and_unlinked_mentions(self):
        w = self.w
        w.add_page("Galaxy", "A **huge** system of stars.{{ref: atlas}}", "")
        galaxy = w.current
        w.add_page("Diary", "I read about a galaxy today.", "")
        w.add_page("Linked", f"[Galaxy](wiki:{galaxy})", "")
        w.navigate(galaxy)
        rows = [w.related.item(i).text() for i in range(w.related.count())]
        self.assertEqual([r.split("\n")[0] for r in rows], ["Page: Linked", "Mention: Diary"])
        preview = w.page_preview(galaxy)
        self.assertIn("<b>Galaxy</b>", preview)
        self.assertIn("A huge system of stars.", preview)
        self.assertNotIn("atlas", preview)

    def test_view_preserves_unsaved_edits_and_selection_for_ai(self):
        w = self.w
        self.assertTrue(w.title.isReadOnly() and w.tags.isReadOnly() and w.viewer.isReadOnly())
        self.assertTrue(w.editor.isHidden())
        w.edit_button.click()
        self.assertIs(w.editor.stack.currentWidget(), w.editor.visual)
        w.editor.insert("**draft**")
        w.view_button.click()
        self.assertEqual(w.viewer.toPlainText(), "draft")
        self.assertTrue(w.dirty)
        w.viewer.selectAll()
        with patch("wiki.services.ai", return_value="notes") as ai:
            w.ai()
        self.assertEqual(ai.call_args.args[1], "draft")
        self.assertEqual(w.editor.source(), "**draft**\n\nnotes")
        self.assertFalse(w.title.isReadOnly())
        self.assertTrue(w.viewer.isHidden())

    def test_zoom_does_not_accumulate_or_change_draft(self):
        w = self.w
        w.show()
        self.app.processEvents()
        initial = w.viewer.cursorRect().height()
        w.zoom(10)
        for _ in range(2):
            w.edit_button.click()
            w.view_button.click()
            self.assertAlmostEqual(w.viewer.cursorRect().height(), initial * 2, delta=2)
        w.zoom(0)
        self.assertEqual(w.viewer.cursorRect().height(), initial)
        self.assertFalse(w.dirty)

    def test_zoom_percentage_tracks_wheel_buttons_and_shortcuts(self):
        from PyQt6.QtCore import QPoint, QPointF, Qt
        from PyQt6.QtGui import QWheelEvent
        from PyQt6.QtTest import QTest
        w = self.w
        w.show()
        self.app.processEvents()
        ctrl = Qt.KeyboardModifier.ControlModifier
        for surface in (w.viewer, w.editor.visual, w.editor.raw):
            event = QWheelEvent(QPointF(), QPointF(), QPoint(), QPoint(0, 120),
                                Qt.MouseButton.NoButton, ctrl, Qt.ScrollPhase.NoScrollPhase, False)
            self.app.sendEvent(surface.viewport(), event)
            self.assertEqual(w.zoom_percent.text(), "110%")
            for target in (w.viewer, w.editor.visual, w.editor.raw):
                self.assertEqual(target.page_scale, 1.1)
            w.zoom_percent.click()
            self.assertEqual(w.zoom_percent.text(), "100%")
        w.zoom_in.click()
        QTest.keyClick(w.viewer, Qt.Key.Key_Minus, ctrl)
        self.assertEqual(w.zoom_percent.text(), "100%")
        w.zoom_out.click()
        self.assertEqual(w.zoom_percent.text(), "90%")
        self.assertFalse(w.dirty)

    def test_open_widgets_change_theme_on_first_apply(self):
        from PyQt6.QtCore import QSettings
        import appearance
        self.addCleanup(self.app.setStyleSheet, self.app.styleSheet())
        self.addCleanup(self.app.setPalette, self.app.palette())
        path = str(self.path.with_suffix(".ini"))
        self.w.show()
        self.w.edit_button.click()
        self.w.editor.visual.insertPlainText("Unsaved draft")
        with patch.object(appearance, "preferences", side_effect=lambda: QSettings(path, QSettings.Format.IniFormat)):
            for interface in ("Classic", "Soft"):
                for mode in ("Light", "Dark", "Light"):
                    with self.subTest(interface=interface, mode=mode):
                        dialog = appearance.Appearance(self.w)
                        dialog.interface.setCurrentText(interface)
                        dialog.mode.setCurrentText(mode)
                        dialog.save()
                        self.app.processEvents()
                        window, page, text, accent = appearance.PRESETS[mode]
                        self.assertEqual(self.w.query.palette().text().color().name(), text)
                        self.assertEqual(self.w.view_button.palette().button().color().name(), window)
                        for viewport in (self.w.tree.viewport(), self.w.editor.visual.viewport()):
                            image = viewport.grab().toImage()
                            self.assertEqual(image.pixelColor(image.rect().center()).name(), page)
                        button = self.w.edit_button.grab().toImage()
                        self.assertEqual(button.pixelColor(10, button.height() // 2).name(), accent)
        self.assertTrue(self.w.dirty)
        self.assertEqual(self.w.editor.source(), "Unsaved draft")

    def test_dark_tree_keeps_selected_row_highlight_after_click(self):
        from PyQt6.QtCore import QSettings, Qt
        from PyQt6.QtTest import QTest
        import appearance
        self.addCleanup(self.app.setStyleSheet, self.app.styleSheet())
        self.addCleanup(self.app.setPalette, self.app.palette())
        settings = QSettings(str(self.path.with_suffix(".ini")), QSettings.Format.IniFormat)
        settings.setValue("mode", "Dark")
        w = self.w
        w.add_page("Child", "", self.root)
        child = w.current
        w.show()
        tree = w.tree
        for interface in ("Classic", "Soft"):
            with self.subTest(interface=interface), patch.object(appearance, "preferences", return_value=settings):
                settings.setValue("interface", interface)
                appearance.apply()
                w.navigate(self.root)
                self.app.processEvents()
                rect = tree.visualItemRect(w.nodes[child])
                QTest.mouseClick(tree.viewport(), Qt.MouseButton.LeftButton, pos=rect.center())
                self.assertEqual(w.current, child)
                for focus in (tree, w.viewer):
                    focus.setFocus()
                    self.app.processEvents()
                    image = tree.viewport().grab().toImage()
                    scale = image.devicePixelRatio()
                    y = int(rect.center().y() * scale)
                    bar = image.pixelColor(int((rect.right() - 8) * scale), y)
                    self.assertNotEqual(bar, tree.palette().base().color())
                    # Fusion's focus overlay can round a colour channel by one.
                    gutter = image.pixelColor(int(3 * scale), y)
                    self.assertLessEqual(max(abs(a - b) for a, b in zip(bar.getRgb(), gutter.getRgb())), 1)
                    self.assertEqual(tree.palette().highlightedText().color(), tree.palette().text().color())

    def test_search_and_related_rows_follow_theme_after_focus_change(self):
        from PyQt6.QtCore import QSettings
        import appearance
        self.addCleanup(self.app.setStyleSheet, self.app.styleSheet())
        self.addCleanup(self.app.setPalette, self.app.palette())
        settings = QSettings(str(self.path.with_suffix(".ini")), QSettings.Format.IniFormat)
        w = self.w
        w.add_page("Child", f"[Parent](wiki:{self.root})", self.root)
        w.navigate(self.root)
        w.show()
        w.query.setText("Parent")
        w.search()
        for listing in (w.results, w.related):
            listing.setFocus()
            listing.setCurrentRow(0)
        w.query.setFocus()
        with patch.object(appearance, "preferences", return_value=settings):
            for interface in ("Classic", "Soft"):
                settings.setValue("interface", interface)
                for mode in ("Dark", "Light", "Paper"):
                    settings.setValue("mode", mode)
                    appearance.apply()
                    self.app.processEvents()
                    for listing in (w.results, w.related):
                        with self.subTest(interface=interface, mode=mode, listing=listing):
                            row = listing.visualItemRect(listing.item(0)).intersected(listing.viewport().rect())
                            image = listing.viewport().grab().toImage()
                            scale = image.devicePixelRatio()
                            background = image.pixelColor(int((row.left() + 1) * scale),
                                                          int(row.center().y() * scale))
                            self.assertEqual(background, w.filters.palette().highlight().color())
                            self.assertEqual(listing.palette().highlightedText().color(),
                                             self.app.palette().text().color())

    def test_dark_tag_highlights_survive_focus_change(self):
        from PyQt6.QtCore import QSettings, Qt
        from PyQt6.QtTest import QTest
        import appearance
        self.addCleanup(self.app.setStyleSheet, self.app.styleSheet())
        self.addCleanup(self.app.setPalette, self.app.palette())
        settings = QSettings(str(self.path.with_suffix(".ini")), QSettings.Format.IniFormat)
        settings.setValue("mode", "Dark")
        tags = self.w.filters
        tags.addItems(["science", "exam", "notes"])
        self.w.show()
        self.w.filters_button.setChecked(True)  # The tag list starts behind the Filters button.
        for interface in ("Classic", "Soft"):
            with self.subTest(interface=interface), patch.object(appearance, "preferences", return_value=settings):
                settings.setValue("interface", interface)
                appearance.apply()
                self.app.processEvents()
                tags.clearSelection()
                rows = [tags.visualItemRect(tags.item(i)) for i in range(3)]
                for row in rows[:2]:
                    QTest.mouseClick(tags.viewport(), Qt.MouseButton.LeftButton, pos=row.center())
                self.w.query.setFocus()
                self.app.processEvents()
                image = tags.viewport().grab().toImage()
                scale = image.devicePixelRatio()
                colors = [image.pixelColor(int((r.right() - 8) * scale), int(r.center().y() * scale))
                          for r in rows]
                self.assertEqual(colors[0], colors[1])
                self.assertNotEqual(colors[0], colors[2])
                self.assertEqual(tags.palette().highlightedText().color(), tags.palette().text().color())

    def test_dropdown_rows_tabs_and_check_boxes_stay_visible_in_every_scheme(self):
        from collections import Counter
        from PyQt6.QtCore import QSettings, Qt
        from PyQt6.QtGui import QColor
        from PyQt6.QtWidgets import QCheckBox, QComboBox, QTabBar
        import appearance
        self.addCleanup(self.app.setStyleSheet, self.app.styleSheet())
        self.addCleanup(self.app.setPalette, self.app.palette())
        settings = QSettings(str(self.path.with_suffix(".ini")), QSettings.Format.IniFormat)

        def contrast(first, second):
            return abs(first.lightness() - second.lightness())

        for interface in ("Classic", "Soft"):
            for mode in ("Light", "Dark", "Paper"):
                with self.subTest(interface=interface, mode=mode), patch.object(
                        appearance, "preferences", return_value=settings):
                    settings.setValue("mode", mode)
                    settings.setValue("interface", interface)
                    appearance.apply()

                    combo = QComboBox()
                    combo.addItems(["first", "second", "third"])
                    combo.show()
                    combo.showPopup()
                    view = combo.view()
                    view.setCurrentIndex(combo.model().index(1, 0))
                    self.app.processEvents()
                    image = view.viewport().grab().toImage()
                    scale = image.devicePixelRatio()

                    def pixels(row):
                        rect = view.visualRect(combo.model().index(row, 0))
                        return [image.pixelColor(x, y) for x in range(int(rect.left() * scale),
                                int(rect.right() * scale)) for y in range(int(rect.top() * scale),
                                int(rect.bottom() * scale))]

                    hovered, plain = pixels(1), pixels(2)
                    fill = lambda colours: QColor(Counter(c.name() for c in colours).most_common(1)[0][0])
                    self.assertNotEqual(fill(hovered), fill(plain))
                    self.assertGreater(max(contrast(c, fill(hovered)) for c in hovered), 90)
                    combo.hidePopup()
                    combo.close()

                    box = QCheckBox()
                    box.setStyle(appearance.Style())
                    box.show()
                    self.app.processEvents()
                    shot = box.grab().toImage()
                    paper = shot.pixelColor(shot.width() - 1, 0)
                    self.assertGreater(max(contrast(shot.pixelColor(x, y), paper)
                                           for x in range(shot.width()) for y in range(shot.height())), 60)
                    box.close()

                    tabs = QTabBar()
                    tabs.addTab("Visual")
                    tabs.addTab("Markdown")
                    tabs.show()
                    self.app.processEvents()
                    shot = tabs.grab().toImage()
                    scale = shot.devicePixelRatio()
                    colours = [shot.pixelColor(int((tabs.tabRect(i).left() + 6) * scale),
                                               int(tabs.tabRect(i).center().y() * scale)) for i in (0, 1)]
                    self.assertGreater(contrast(*colours), 30)
                    tabs.close()

    def test_menu_hover_and_checked_backgrounds_are_distinct(self):
        from PyQt6.QtCore import QPoint, QSettings
        import appearance
        self.addCleanup(self.app.setStyleSheet, self.app.styleSheet())
        self.addCleanup(self.app.setPalette, self.app.palette())
        settings = QSettings(str(self.path.with_suffix(".ini")), QSettings.Format.IniFormat)
        menu = self.w.menuBar().actions()[0].menu()
        self.addCleanup(menu.close)
        checked = self.w.actions_by_name["Autosave"]
        checked.setChecked(True)
        normal, hovered = menu.actions()[:2]

        def background(action):
            image = menu.grab().toImage()
            rect = menu.actionGeometry(action)
            scale = image.devicePixelRatio()
            return image.pixelColor(int((rect.right() - 10) * scale), int(rect.center().y() * scale)).name()

        for interface in ("Classic", "Soft"):
            for mode in ("Light", "Dark"):
                with self.subTest(interface=interface, mode=mode), patch.object(
                        appearance, "preferences", return_value=settings):
                    settings.setValue("mode", mode)
                    settings.setValue("interface", interface)
                    appearance.apply()
                    menu.popup(QPoint(30, 30))
                    self.app.processEvents()
                    menu.setActiveAction(hovered)
                    colors = {background(action) for action in (normal, hovered, checked)}
                    menu.setActiveAction(checked)
                    colors.add(background(checked))
                    self.assertEqual(len(colors), 4)
                    for first in colors:
                        for second in colors - {first}:
                            rgb1 = appearance.QColor(first).getRgb()
                            rgb2 = appearance.QColor(second).getRgb()
                            self.assertGreaterEqual(max(abs(a - b) for a, b in zip(rgb1, rgb2)), 24)
                    menu.close()

    def test_appearance_dropdowns_keep_current_choice_visible_on_hover(self):
        from PyQt6.QtCore import QSettings, Qt
        from PyQt6.QtTest import QTest
        import appearance
        self.addCleanup(self.app.setStyleSheet, self.app.styleSheet())
        self.addCleanup(self.app.setPalette, self.app.palette())
        settings = QSettings(str(self.path.with_suffix(".ini")), QSettings.Format.IniFormat)
        for interface in ("Classic", "Soft"):
            for mode in ("Dark", "Light"):
                with self.subTest(interface=interface, mode=mode), patch.object(
                        appearance, "preferences", return_value=settings):
                    settings.setValue("interface", interface)
                    settings.setValue("mode", mode)
                    appearance.apply()
                    dialog = appearance.Appearance(self.w)
                    dialog.show()
                    self.app.processEvents()
                    for combo in (dialog.interface, dialog.mode):
                        combo.showPopup()
                        self.app.processEvents()
                        view = combo.view()
                        current = combo.currentIndex()
                        target = 0 if current else 1
                        rows = [view.visualRect(combo.model().index(i, 0)) for i in range(combo.count())]
                        QTest.mouseMove(view.viewport(), rows[current].center())
                        QTest.mouseMove(view.viewport(), rows[target].center())
                        self.app.processEvents()
                        image = view.viewport().grab().toImage()
                        scale = image.devicePixelRatio()

                        def colour(row, x):
                            return image.pixelColor(int(x * scale), int(rows[row].center().y() * scale))

                        self.assertEqual(combo.currentIndex(), current)
                        self.assertEqual(colour(current, 2), self.app.palette().highlight().color())
                        self.assertNotEqual(colour(current, 7), colour(target, 7))
                        self.assertNotEqual(colour(target, 7), self.app.palette().base().color())
                        QTest.mouseClick(view.viewport(), Qt.MouseButton.LeftButton, pos=rows[target].center())
                        self.assertEqual(combo.currentIndex(), target)
                    dialog.reject()

    def test_theme_is_local_and_persistent(self):
        from PyQt6.QtCore import QSettings
        from PyQt6.QtGui import QPalette
        import appearance
        self.addCleanup(self.app.setPalette, self.app.palette())
        path = str(self.path.with_suffix(".ini"))
        with patch.object(appearance, "preferences", side_effect=lambda: QSettings(path, QSettings.Format.IniFormat)):
            dialog = appearance.Appearance(self.w)
            dialog.mode.setCurrentText("Dark")
            dialog.save()
            self.assertLess(self.app.palette().base().color().lightness(), 100)
            dialog = appearance.Appearance(self.w)
            self.assertEqual(dialog.mode.currentText(), "Dark")
            with patch("appearance.QColorDialog.getColor", return_value=appearance.QColor("#cf7860")):
                dialog.pick(3)
            dialog.save()
            self.app.setPalette(QPalette())
            appearance.apply()
            self.assertEqual(self.app.palette().highlight().color().name(), "#cf7860")
        self.assertFalse(self.w.dirty)

    def test_autosave_preserves_editor_and_disables_after_failure(self):
        w = self.w
        w.edit_button.click()
        w.editor.visual.insertPlainText("draft")
        self.assertFalse(w.autosave_timer.isActive())
        w.actions_by_name["Autosave"].trigger()
        self.assertTrue(w.autosave_timer.isActive())
        w.autosave()
        self.assertFalse(w.dirty)
        self.assertTrue(w.edit_button.isChecked())
        self.assertEqual(vault.unpack(self.path.read_bytes())["pages"][self.root]["body"], "draft")
        w.editor.visual.insertPlainText(" retained")
        self.path.write_bytes(b"external")
        with patch("wiki.message"):
            w.autosave()
        self.assertTrue(w.dirty)
        self.assertFalse(w.actions_by_name["Autosave"].isChecked())
        self.assertEqual(w.editor.source(), "draft retained")

    def test_context_menu_preserves_selection_and_targets_clicked_table(self):
        from PyQt6.QtGui import QContextMenuEvent
        w = self.w
        w.show()
        w.editor.load("Before\n\n| Item |\n| --- |\n| Value |", {})
        with patch.object(w.editor, "_confirm", return_value=True):
            w.edit_button.click()
        self.app.processEvents()
        edit = w.editor.visual

        def right_click(word):
            cursor = edit.document().find(word)
            cursor.setPosition(cursor.selectionStart() + 1)
            pos = edit.cursorRect(cursor).center()
            with patch.object(wiki.QMenu, "exec", lambda menu, point: menus.append(menu)):
                edit.contextMenuEvent(QContextMenuEvent(QContextMenuEvent.Reason.Mouse, pos))
            return {a.text(): a for a in menus[-1].actions()}

        menus = []
        edit.setTextCursor(edit.document().find("Before"))
        actions = right_click("Before")
        self.assertNotIn("Edit table", actions)
        with patch("wiki.services.ai", return_value=None) as ai:
            actions["AI chat"].trigger()
            self.assertEqual(ai.call_args.args[1], "Before")
        table_menu = right_click("Value")["Edit table"].menu()
        next(a for a in table_menu.actions() if a.text() == "Row below").trigger()
        self.assertEqual(edit.textCursor().currentTable().rows(), 3)

    def test_tree_menu_adds_pages_and_canvases(self):
        from PyQt6.QtCore import QPoint
        w = self.w
        w.show()
        self.app.processEvents()
        offered = []

        def right_click(position, choice):
            def pick(menu, point):
                offered.append([a.text() for a in menu.actions() if a.text()])
                return next(a for a in menu.actions() if a.text() == choice)

            with patch.object(wiki.QMenu, "exec", pick), \
                    patch.object(wiki.QInputDialog, "getText", return_value=(choice, True)), \
                    patch.object(wiki.board.CanvasDialog, "exec", return_value=0):
                w.tree_menu(position)

        empty = QPoint(20, w.tree.viewport().height() - 5)
        for choice in ("New page", "New canvas"):
            right_click(empty, choice)
            self.assertEqual(offered[-1], ["New page", "New canvas"])
            page = w.data["pages"][w.current]
            self.assertEqual((page["title"], page["parent"]), (choice, ""))
        for choice, parent in (("New child", self.root), ("New child canvas", self.root), ("New page", "")):
            right_click(w.tree.visualItemRect(w.nodes[self.root]).center(), choice)
            page = w.data["pages"][w.current]
            self.assertEqual((page["title"], page["parent"]), (choice, parent))
            self.assertIs(w.tree.currentItem(), w.nodes[w.current])
        self.assertIn("Delete subtree", offered[-1])
        self.assertIn("wiki-canvas", w.data["pages"][next(
            k for k, p in w.data["pages"].items() if p["title"] == "New child canvas")]["body"])

    def test_tree_menu_respects_cancel_before_acting_on_another_page(self):
        w = self.w
        w.add_page("Child", "", self.root)
        child = w.current
        w.show()
        self.app.processEvents()
        w.editor.insert("draft")
        pos = w.tree.visualItemRect(w.nodes[self.root]).center()
        with patch.object(wiki.QMenu, "exec", lambda menu, point: menu.actions()[-1]), \
                patch("wiki.message", return_value=wiki.B.Cancel) as prompt:
            w.tree_menu(pos)
        prompt.assert_called_once()
        self.assertEqual(w.current, child)
        self.assertTrue(w.dirty)

    def test_settings_checks_follow_saved_state_not_cancelled_actions(self):
        w = self.w
        indexing = w.actions_by_name["Text indexing"]
        encryption = w.actions_by_name["Encryption"]
        with patch("wiki.message", return_value=wiki.B.Yes):
            indexing.trigger()
        self.assertTrue(indexing.isChecked())
        with patch("wiki.message", return_value=wiki.B.Cancel):
            indexing.trigger()
        self.assertTrue(indexing.isChecked())
        with patch.object(w, "ask_password", return_value=None):
            encryption.trigger()
        self.assertFalse(encryption.isChecked())
        self.assertTrue(w.commit(dict(w.data, index=False), password="temporary"))
        self.assertTrue(encryption.isChecked())
        self.assertFalse(indexing.isChecked())

    def test_failed_save_retains_edit(self):
        self.w.editor.insert("draft")
        self.path.write_bytes(b"external")
        with patch("wiki.message") as report:
            self.assertFalse(self.w.save())
            report.assert_called_once()
        self.assertTrue(self.w.dirty)
        self.assertIn("draft", self.w.editor.source())
        self.assertEqual(self.path.read_bytes(), b"external")

    def test_encrypted_wiki_backup_import_keeps_links_and_files(self):
        w = self.w
        source = self.path.with_name("notes.txt")
        source.write_bytes(b"reading list")
        w.upload(True, [str(source), str(source)])
        w.add_page("References", f"[Home](wiki:{self.root})", self.root)
        self.assertTrue(w.commit(dict(w.data), password="test password"))
        original = vault.unpack(self.path.read_bytes(), "test password")
        backup = self.path.with_suffix(".zip")
        destination = self.path.with_name("imported.wiki")
        with patch("wiki.message", return_value=wiki.B.Ok), patch("wiki.target", return_value=backup):
            w.export()
        with patch.object(wiki.QFileDialog, "getOpenFileName", return_value=(str(backup), "")), \
                patch("wiki.target", return_value=destination), patch.object(w, "ask_password", return_value=""):
            w.open(True)
        self.assertEqual(w.path, destination)
        self.assertNotEqual(original["id"], w.data["id"])
        self.assertEqual(original["pages"], w.data["pages"])
        self.assertEqual(original["files"], w.data["files"])
        self.assertEqual(len(w.data["files"]), 2)
