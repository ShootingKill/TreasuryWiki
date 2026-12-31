"""Offline widget tests, with no filesystem or network fixtures."""

import os
import re
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QBuffer, QIODevice, QMimeData, QPoint, Qt, QTimer
from PyQt6.QtGui import QColor, QImage, QTextCharFormat, QTextCursor, QTextFrameFormat
from PyQt6.QtTest import QSignalSpy, QTest
from PyQt6.QtWidgets import QApplication, QMessageBox, QPushButton

from editor import Editor, Viewer, _markdown, _parse, infobox_markdown
import canvas


ID = "0123456789abcdef" * 2


class EditorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.w = Editor()
        self.addCleanup(self.w.close)
        self.w.show()
        self.app.processEvents()
        dialog = patch.object(QMessageBox, "exec", return_value=QMessageBox.StandardButton.Cancel)
        self.dialog = dialog.start()
        self.addCleanup(dialog.stop)

    def test_conversion_cancel_and_undo(self):
        changed = QSignalSpy(self.w.changed)
        original = "notes\r\n\r\n[ref][id]\r\n\r\n[id]: wiki:" + ID
        self.w.load(original, {})
        self.w.tabs.setCurrentIndex(2)
        self.assertTrue(self.w.visual.isReadOnly())
        self.dialog.assert_not_called()
        self.w.tabs.setCurrentIndex(Editor.VISUAL)
        self.dialog.assert_called_once()
        self.assertEqual(self.w.tabs.currentIndex(), Editor.MARKDOWN)
        self.dialog.return_value = QMessageBox.StandardButton.Ok
        self.w.tabs.setCurrentIndex(Editor.VISUAL)
        self.assertEqual(self.w.tabs.currentIndex(), Editor.VISUAL)
        self.assertEqual(self.w.source(), original)
        self.assertFalse(len(changed))
        self.w.insert("**start** ")
        self.assertTrue(self.w.source().startswith("**start** notes"))
        self.assertTrue(len(changed))
        self.w.visual.undo()
        self.assertEqual(self.w.source(), original)

    def test_format_selection_and_switch(self):
        for mode in (0, 1):
            for action, markup in (
                ("Heading 1", "# sample"), ("Bold", "**sample**"), ("Italic", "*sample*"),
                ("Heading 2", "## sample"), ("Heading 3", "### sample"), ("Strike", "~~sample~~"),
                ("Bullets", "- sample"), ("Numbered", "1. sample"), ("Quote", "> sample"),
                ("Code", "`sample`"), ("Table", "sample\n\n| Column A |"),
            ):
                with self.subTest(mode=mode, action=action):
                    self.w.load("sample", {})
                    self.w.tabs.setCurrentIndex(mode)
                    edit = self.w.stack.currentWidget()
                    edit.selectAll()
                    self.assertEqual(self.w.selected(), "sample")
                    if action == "Bold":
                        QTest.keyClick(edit, Qt.Key.Key_B, Qt.KeyboardModifier.ControlModifier)
                    else:
                        next(a for a in self.w.actions() if a.text() == action).trigger()
                    result = self.w.source()
                    self.assertIn(markup, result)
                    self.w.tabs.setCurrentIndex(2)
                    self.assertIn("sample", self.w.visual.toPlainText())
                    self.w.tabs.setCurrentIndex(Editor.MARKDOWN)
                    self.assertEqual(self.w.raw.toPlainText(), result)

    def test_quote_paint_uses_theme_in_editor_and_viewer(self):
        self.w.load("> passage", {})
        self.w.tabs.setCurrentIndex(Editor.VISUAL)
        viewer = Viewer()
        self.addCleanup(viewer.close)
        viewer.render(self.w.source(), self.w.images)
        viewer.show()
        for surface in (self.w.visual, viewer):
            for accent in ("#235fc0", "#86b8ff"):
                palette = surface.palette()
                palette.setColor(palette.ColorRole.Highlight, QColor(accent))
                surface.setPalette(palette)
                shot = surface.viewport().grab().toImage()
                scale = shot.devicePixelRatio()
                y = int(surface.cursorRect().center().y() * scale)
                self.assertEqual(shot.pixelColor(int(9 * scale), y), QColor(accent))
                self.assertNotEqual(shot.pixelColor(int(16 * scale), y), palette.base().color())
        self.assertEqual(self.w.source(), "> passage")

    def test_indentation_survives_quote_toggle_and_reopen(self):
        editor = self.w
        editor.load("one\n\ntwo", {})
        editor.tabs.setCurrentIndex(Editor.VISUAL)
        editor.visual.selectAll()
        editor._action("Indent")
        editor._action("Quote")
        saved = editor.source()
        self.assertEqual(saved.count("> "), 2)
        editor.load(saved, {})
        editor.tabs.setCurrentIndex(Editor.VISUAL)
        self.dialog.assert_not_called()
        editor.visual.selectAll()
        editor._action("Quote")
        self.assertNotIn(">", editor.visual.toPlainText())
        self.assertFalse(editor.source().startswith(">"))
        self.assertEqual(editor.visual.document().lastBlock().blockFormat().indent(), 1)
        editor._action("Outdent")
        self.assertEqual(editor.source(), "one\n\ntwo")
        editor.visual.undo()
        self.assertEqual(editor.visual.document().firstBlock().blockFormat().indent(), 1)

    def test_symbol_shortcut(self):
        def pick():
            dialog = QApplication.activeModalWidget()
            if dialog is None:
                return
            for button in dialog.findChildren(QPushButton):
                if button.text() == "π":
                    button.click()
                    return
            dialog.reject()

        for mode in (0, 1):
            self.w.load("sample", {})
            self.w.tabs.setCurrentIndex(mode)
            edit = self.w.stack.currentWidget()
            edit.selectAll()
            self.w.activateWindow()
            self.app.processEvents()
            QTimer.singleShot(0, pick)
            QTest.keyClick(edit, Qt.Key.Key_M, Qt.KeyboardModifier.ControlModifier)
            self.app.processEvents()
            self.assertEqual(self.w.source(), "π")

    def test_rich_text_and_image_alignment_reopen(self):
        editor = self.w
        editor.load(f"sample\n\n![test](asset:{ID})", {})
        editor.tabs.setCurrentIndex(Editor.VISUAL)
        visual = editor.visual
        visual.setTextCursor(visual.document().find("sample"))
        editor._style("Center")
        editor._style("Underline")
        editor._style("Superscript")
        editor._style("Font")
        family = editor.family.currentFont().family()
        editor.points.setValue(18)
        with patch("editor.QColorDialog.getColor", side_effect=[QColor("red"), QColor("yellow")]):
            editor._style("Text colour")
            editor._style("Highlight")
        visual.moveCursor(visual.textCursor().MoveOperation.End)
        editor._style("Right")
        saved = editor.source()
        reader = Viewer()
        reader.render(saved, editor.images)
        self.assertEqual(reader.toPlainText(), "sample\n\ufffc")
        cursor = reader.document().find("sample")
        fmt = cursor.charFormat()
        self.assertEqual(fmt.fontFamilies(), [family])
        self.assertEqual(fmt.fontPointSize(), 18)
        self.assertTrue(fmt.fontUnderline())
        self.assertEqual(fmt.verticalAlignment(), QTextCharFormat.VerticalAlignment.AlignSuperScript)
        self.assertEqual(fmt.foreground().color(), QColor("red"))
        self.assertEqual(fmt.background().color(), QColor("yellow"))
        self.assertTrue(cursor.blockFormat().alignment() & Qt.AlignmentFlag.AlignHCenter)
        self.assertTrue(reader.document().lastBlock().blockFormat().alignment() & Qt.AlignmentFlag.AlignRight)
        editor.load(saved, {})
        editor.tabs.setCurrentIndex(Editor.VISUAL)
        self.dialog.assert_not_called()

    def test_script_toggles_follow_cursor_undo_and_context_menu(self):
        editor = self.w
        editor.load("plain value", {})
        editor.tabs.setCurrentIndex(Editor.VISUAL)
        visual = editor.visual
        visual.setTextCursor(visual.document().find("value"))
        sup = editor.style_actions["Superscript"]
        sub = editor.style_actions["Subscript"]
        sup.trigger()
        self.assertTrue(sup.isChecked())
        sub.trigger()
        self.assertTrue(sub.isChecked())
        self.assertFalse(sup.isChecked())
        visual.undo()
        self.assertTrue(sup.isChecked())
        self.assertFalse(sub.isChecked())
        visual.setTextCursor(visual.document().find("plain"))
        self.assertFalse(sup.isChecked())
        visual.setTextCursor(visual.document().find("value"))
        menu = visual.createStandardContextMenu()
        self.addCleanup(menu.deleteLater)
        editor._editor_menu(menu)
        formatting = next(a.menu() for a in menu.actions() if a.text() == "Format")
        action = next(a for a in formatting.actions() if a.text() == "Superscript")
        self.assertTrue(action.isChecked())
        action.trigger()
        self.assertFalse(sup.isChecked())
        self.assertEqual(editor.source(), "plain value")

    def test_typing_mode_lists_and_find_toggles(self):
        editor = self.w
        editor.load("sample", {})
        editor.tabs.setCurrentIndex(Editor.VISUAL)
        bold = editor.format_actions["Bold"]
        bold.trigger()
        self.assertTrue(bold.isChecked())
        editor.visual.insertPlainText("new")
        self.assertIn("**new**", editor.source())
        editor.visual.moveCursor(editor.visual.textCursor().MoveOperation.End)
        self.assertFalse(bold.isChecked())
        bullets = editor.format_actions["Bullets"]
        bullets.trigger()
        self.assertTrue(bullets.isChecked())
        bullets.trigger()
        self.assertFalse(bullets.isChecked())
        self.assertIsNone(editor.visual.textCursor().currentList())
        editor.find_button.click()
        self.assertTrue(editor.find_bar.isVisible())
        editor.load("next", {})
        self.assertFalse(editor.find_button.isChecked())
        self.assertFalse(editor.find_bar.isVisible())

    def test_table_edits_survive_markdown(self):
        editor = self.w
        editor.tabs.setCurrentIndex(Editor.VISUAL)
        editor._action("Table")
        editor.visual.setTextCursor(editor.visual.document().find("Value"))
        editor._table("Row below")
        editor.visual.insertPlainText("new row")
        editor._table("Column right")
        editor.visual.insertPlainText("new column")
        editor.load(editor.source(), {})
        editor.tabs.setCurrentIndex(Editor.VISUAL)
        cursor = editor.visual.document().find("new column")
        table = cursor.currentTable()
        self.assertEqual((table.rows(), table.columns()), (3, 3))
        self.assertEqual(table.cellAt(2, 0).firstCursorPosition().block().text(), "new row")
        editor.visual.setTextCursor(cursor)
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes):
            editor._table("Delete row")
            editor._table("Delete column")
        self.assertEqual((table.rows(), table.columns()), (2, 2))

    def test_infobox_floats_and_survives_markdown(self):
        original = ("Intro.\n\n" + infobox_markdown("Right", ("Flag", ID), [("Capital", "Paris")])
                    + "\n\nOutro.")
        self.dialog.return_value = QMessageBox.StandardButton.Ok
        self.w.load(original, {})
        self.w.tabs.setCurrentIndex(Editor.VISUAL)
        cursor = self.w.visual.document().find("Capital")
        table = cursor.currentTable()
        self.assertEqual(table.format().position(), QTextFrameFormat.Position.FloatRight)
        self.assertEqual(table.cellAt(0, 0).columnSpan(), 2)
        self.assertEqual(table.cellAt(1, 1).firstCursorPosition().block().text(), "Paris")
        serialized = _markdown(self.w.visual.document())
        self.assertIn("<!--wiki:infobox=Right-->", serialized)
        self.assertIn(f"![Flag](asset:{ID})", serialized)
        self.assertIn("Capital: Paris", serialized)
        # A second parse/serialize cycle is stable (no drifting blank lines, as with plain tables).
        reparsed = _markdown(_parse(serialized))
        self.assertEqual(reparsed.strip(), serialized.strip())

    def test_infobox_without_image_or_facts_is_dropped(self):
        original = "Intro.\n\n" + infobox_markdown("Left", None, []) + "\n\nOutro."
        result = _markdown(_parse(original))
        self.assertNotIn("infobox", result)
        self.assertIn("Intro.", result)
        self.assertIn("Outro.", result)

    def test_infobox_text_and_image_labels_survive_repeated_saves(self):
        source = infobox_markdown("Left", ("my_flag [1].png", ID), [
            ("Code_name", "a_b"), ("Time", "1. CET"), ("Big", "<!--wiki:pt=18-->Hi<!--/wiki-->")])
        edited = _parse(source)
        edited.find("Time").insertText("Time: zone")  # as typed into the Visual cell
        once = _markdown(edited)
        self.assertEqual(_markdown(_parse(once)), once)
        self.assertEqual(once.count(f"asset:{ID}"), 1)
        parsed = _parse(once)
        table = parsed.find("CET").currentTable()
        self.assertEqual(table.rows(), 4)
        self.assertEqual(table.cellAt(1, 1).firstCursorPosition().block().text(), "a_b")
        self.assertEqual(table.cellAt(2, 0).firstCursorPosition().block().text(), "Time: zone")
        self.assertEqual(table.cellAt(3, 1).firstCursorPosition().block().text(), "Hi")

    def test_dragging_a_picture_corner_resizes_it_and_the_size_is_saved(self):
        buf = QBuffer()
        buf.open(QIODevice.OpenModeFlag.WriteOnly)
        image = QImage(120, 80, QImage.Format.Format_RGB32)
        image.fill(QColor("red"))
        image.save(buf, "PNG")
        source = (infobox_markdown("Right", ("flag", ID), [("Capital", "Paris")])
                  + f"\n\n![a](asset:{ID})\n\nEnd.")
        self.w.resize(900, 700)
        self.w.load(source, {ID: bytes(buf.data())})
        self.w.tabs.setCurrentIndex(Editor.VISUAL)
        visual = self.w.visual
        document = visual.document()

        def pictures():
            return [i for i in range(document.characterCount()) if document.characterAt(i) == "\ufffc"]

        def drag(position, dx, dy):
            start = visual.picture_rect(position).bottomRight().toPoint() - QPoint(5, 5)
            QTest.mousePress(visual.viewport(), Qt.MouseButton.LeftButton, pos=start)
            QTest.mouseMove(visual.viewport(), start + QPoint(dx, dy))
            QTest.mouseRelease(visual.viewport(), Qt.MouseButton.LeftButton, pos=start + QPoint(dx, dy))
            self.app.processEvents()

        drag(pictures()[1], 60, 40)  # The picture in the text.
        self.assertIn(f"<!--wiki:width=180-->![a](asset:{ID})<!--/wiki-->", self.w.source())
        box = document.find("Capital").currentTable()
        drag(pictures()[0], 180, 80)  # A larger infobox picture widens the box.
        width = visual.picture_rect(pictures()[0]).width()
        self.assertGreater(width, 250)
        self.assertEqual(box.format().width().rawValue(), width + 44)
        saved = self.w.source()
        self.assertEqual(_markdown(_parse(saved)), saved)

        # Typing beside a resized picture stays ordinary text.
        cursor = visual.textCursor()
        cursor.setPosition(pictures()[1] + 1)
        visual.setTextCursor(cursor)
        visual.insertPlainText("after")
        self.assertIn(f"![a](asset:{ID})<!--/wiki-->after", self.w.source())
        visual.undo()

        # Editing the infobox keeps the dragged size.
        visual.setTextCursor(document.find("Capital"))
        side, picture, sentence, facts = self.w.read_infobox()
        self.assertEqual((picture, sentence, facts), (("flag", ID), "", "Capital: Paris"))
        self.w.replace_infobox(infobox_markdown(side, picture, [("Capital", "Lyon")]))
        self.assertEqual(self.w.source(), saved.replace("Paris", "Lyon"))
        visual.undo()

        visual.set_picture_width(pictures()[1], 0)
        self.assertIn(f"\n![a](asset:{ID})\n", self.w.source())
        visual.undo()
        self.assertEqual(self.w.source(), saved)

        self.w.tabs.setCurrentIndex(Editor.PREVIEW)
        drag(pictures()[1], -90, -60)
        self.assertEqual(self.w.source(), saved)

    def test_dragging_table_and_infobox_lines_resizes_them_and_the_sizes_are_saved(self):
        buf = QBuffer()
        buf.open(QIODevice.OpenModeFlag.WriteOnly)
        image = QImage(300, 200, QImage.Format.Format_RGB32)
        image.fill(QColor("red"))
        image.save(buf, "PNG")
        source = (infobox_markdown("Left", ("flag", ID), [("Capital", "Paris")])
                  + f"\n\nText.\n\n| A | B |\n| --- | --- |\n| ![cell](asset:{ID}) | two |\n\nEnd.")
        self.w.resize(1000, 800)
        self.w.load(source, {ID: bytes(buf.data())})
        self.w.tabs.setCurrentIndex(Editor.VISUAL)
        visual = self.w.visual

        def table(index):
            return visual.document().rootFrame().childFrames()[index]

        def lines(index):
            return [round(x) for x in visual.table_lines(table(index))[0]]

        def picture_width(index):
            position = [i for i in range(visual.document().characterCount())
                        if visual.document().characterAt(i) == "\ufffc"][index]
            return round(visual.picture_rect(position).width())

        def drag(index, line, dx):
            xs, _, bottom = visual.table_lines(table(index))
            start = QPoint(round(xs[line]), round(bottom) - 12)
            QTest.mouseMove(visual.viewport(), start)
            QTest.mousePress(visual.viewport(), Qt.MouseButton.LeftButton, pos=start)
            QTest.mouseMove(visual.viewport(), start + QPoint(dx, 0))
            QTest.mouseRelease(visual.viewport(), Qt.MouseButton.LeftButton, pos=start + QPoint(dx, 0))
            self.app.processEvents()

        def size(pattern, expected):
            found = int(re.search(pattern, self.w.source())[1])
            self.assertAlmostEqual(found, expected, delta=1)  # Mouse positions are whole pixels.
            return found

        xs = lines(1)
        drag(1, 1, 100 - (xs[1] - xs[0]))  # Narrowing a column shrinks its picture to fit.
        column = size(r"\| <!--wiki:columns=(\d+),0-->A \| B \|", 100)
        self.assertEqual(picture_width(1), column - 9)
        drag(0, 2, 80)  # The right edge of a left-hand infobox.
        box = size(r"<!--wiki:infobox=Left;width=(\d+)-->", 300)
        self.assertEqual(picture_width(0), box - 44)
        xs = lines(0)
        drag(0, 1, 90 - (xs[1] - xs[0]))
        label = size(rf"<!--wiki:infobox=Left;width={box};label=(\d+)-->", 90)
        saved = self.w.source()
        self.assertEqual(_markdown(_parse(saved)), saved)
        self.assertEqual(_markdown(_parse(_markdown(_parse(saved)))), saved)

        visual.setTextCursor(visual.document().find("Capital"))
        side, picture, _, _ = self.w.read_infobox()
        self.w.replace_infobox(infobox_markdown(side, picture, [("Capital", "Lyon")]))
        self.assertEqual(self.w.source(), saved.replace("Paris", "Lyon"))
        visual.undo()

        cell = table(1).cellAt(1, 0).firstCursorPosition().position()
        visual.set_picture_width(cell, 150)  # Widens its column.
        self.assertIn("columns=159,0", self.w.source())
        visual.undo()
        visual.setTextCursor(table(1).cellAt(1, 0).firstCursorPosition())
        self.w._table("Column right")
        self.assertIn(f"columns={column},{column},0", self.w.source())
        visual.undo()
        self.assertEqual(self.w.source(), saved)

        visual.set_column_widths(table(1), [])
        visual.set_box_sizes(table(0), 0, 0)
        self.assertNotIn("wiki:columns", self.w.source())
        self.assertIn("<!--wiki:infobox=Left-->", self.w.source())

        # Sizes survive pasting as a snippet, and folding in View mode.
        self.w.load("", {ID: bytes(buf.data())})
        self.w.tabs.setCurrentIndex(Editor.VISUAL)
        self.w.insert(f"# Title\n\n{saved}", confirm=False)
        for expected in (f"columns={column},0", f"width={box};label={label}"):
            self.assertIn(expected, self.w.source())
        viewer = Viewer()
        self.addCleanup(viewer.close)
        viewer.render(f"# Title\n\n{saved}", self.w.images)
        heading = viewer.document().begin()
        sizes = [frame.format() for frame in viewer.document().rootFrame().childFrames()]
        viewer._toggle_fold(heading)
        viewer._toggle_fold(heading)
        self.assertEqual([frame.format() for frame in viewer.document().rootFrame().childFrames()], sizes)

    def test_table_after_a_quote_keeps_its_header_and_column_widths(self):
        source = "> Note.\n\n| <!--wiki:columns=120,0-->**Year** | Event |\n| --- | --- |\n| 1 | 2 |"
        document = _parse(source)
        header = document.rootFrame().childFrames()[0].cellAt(0, 0)
        self.assertEqual(header.firstCursorPosition().block().text(), "Year")
        self.assertEqual(_markdown(document), source.replace("**", ""))  # Headers are bold anyway.

    def test_infobox_sentence_spans_the_box_below_the_image(self):
        sentence = "Note: opened at 5:00, see https://example.org."
        source = infobox_markdown("Right", ("a.png", ID), [(sentence,), ("Capital", "Paris")])
        source += "\n\nBody."
        self.w.load(source, {})
        self.w.tabs.setCurrentIndex(Editor.VISUAL)
        self.dialog.assert_not_called()
        doc = self.w.visual.document()
        table = doc.find("Capital").currentTable()
        cell = table.cellAt(1, 0)
        self.assertEqual(cell.columnSpan(), 2)
        self.assertEqual(cell.firstCursorPosition().block().text(), sentence)
        self.assertLess(cell.firstCursorPosition().block().begin().fragment().charFormat().fontWeight(), 700)
        self.assertEqual(table.cellAt(2, 1).firstCursorPosition().block().text(), "Paris")
        self.assertEqual(_markdown(doc), source)
        plain = _markdown(_parse(infobox_markdown("Left", None, [("Only a sentence.",)])))
        self.assertIn("\nOnly a sentence.\n", plain)

    def test_references_are_numbered_listed_and_clickable(self):
        viewer = Viewer()
        self.addCleanup(viewer.close)
        viewer.resize(400, 300)
        source = "One.{{ref: Smith_2020}} Two.{{ref: [Web](https://example.org)}} `{{ref: code}}`"
        viewer.render(source, self.w.images)
        viewer.show()
        self.app.processEvents()
        self.assertEqual(viewer.toPlainText().split("\n"), [
            "One.[1] Two.[2] {{ref: code}}", "References", "1. ↑ Smith_2020", "2. ↑ Web"])
        cursor = QTextCursor(viewer.document())
        cursor.setPosition(viewer.citations["back:1"])
        left = viewer.cursorRect(cursor)
        cursor.movePosition(QTextCursor.MoveOperation.NextCharacter)
        click = QPoint((left.x() + viewer.cursorRect(cursor).x()) // 2, left.center().y())
        QTest.mouseClick(viewer.viewport(), Qt.MouseButton.LeftButton, pos=click)
        self.assertEqual(viewer.textCursor().block().text(), "1. ↑ Smith_2020")
        self.assertEqual(_markdown(_parse(_markdown(_parse(source)))), _markdown(_parse(source)))

    def test_canvas_picture_survives_visual_editing(self):
        block = canvas.dumps([{"type": "card", "color": "#000000", "x": 0, "y": 0, "text": "a_b <!--/wiki-->"}])
        source = f"Before.\n\n```\ncode\n```\n\n{block}\n\nAfter."
        self.w.load(source, {})
        self.w.tabs.setCurrentIndex(Editor.VISUAL)
        self.dialog.assert_not_called()
        self.assertNotIn("wiki-canvas", self.w.visual.toPlainText())
        self.w.visual.moveCursor(QTextCursor.MoveOperation.End)
        self.w.visual.insertPlainText(" typed")
        self.assertEqual(self.w.source(), source + " typed")
        damaged = "```wiki-canvas\n[{\"type\":\"nope\"}]\n```"
        self.assertIn("nope", _parse(damaged).toPlainText())

    def test_delete_table_cancel_and_undo(self):
        original = "Before\n\n| Item |\n| --- |\n| Value |\n\nAfter"
        self.dialog.return_value = QMessageBox.StandardButton.Ok
        self.w.load(original, {})
        self.w.tabs.setCurrentIndex(Editor.VISUAL)
        visual = self.w.visual
        visual.setTextCursor(visual.document().find("Value"))
        with patch.object(QMessageBox, "question", side_effect=[
            QMessageBox.StandardButton.Cancel, QMessageBox.StandardButton.Yes
        ]):
            self.w._table("Delete table")
            self.assertEqual(self.w.source(), original)
            self.w._table("Delete table")
        self.assertEqual(self.w.source(), "Before\n\nAfter")
        visual.undo()
        self.assertEqual(self.w.source(), original)

    def test_replace_all_is_one_undo_step(self):
        self.w.load("one two one", {})
        self.w.tabs.setCurrentIndex(Editor.VISUAL)
        self.w.needle.setText("one")
        self.w.replacement.setText("one more")
        self.w._find()
        self.assertEqual(self.w.selected(), "one")
        self.w._replace_all()
        self.assertEqual(self.w.source(), "one more two one more")
        self.assertIn("5 words", self.w.counts.text())
        self.w.visual.undo()
        self.assertEqual(self.w.source(), "one two one")

    def test_picker_and_visual_insert(self):
        self.w.load("replace", {})
        self.w.tabs.setCurrentIndex(Editor.VISUAL)
        self.w.visual.selectAll()
        links, images = QSignalSpy(self.w.pickLink), QSignalSpy(self.w.pickImage)
        QTest.keyClick(self.w.visual, Qt.Key.Key_K, Qt.KeyboardModifier.ControlModifier)
        self.assertEqual(len(links), 1)
        self.w.insert(f"[go](wiki:{ID})")
        self.w._action("Image")
        self.assertEqual(len(images), 1)
        self.w.insert(f"![alt](asset:{ID})")
        self.assertEqual(self.w.source(), f"[go](wiki:{ID})![alt](asset:{ID})")
        self.w._action("Undo")
        self.assertEqual(self.w.source(), f"[go](wiki:{ID})")
        self.w._action("Redo")
        self.assertIn("![alt]", self.w.source())

    def test_web_link_selection_round_trip_and_confirmed_click(self):
        url = "https://example.org/path?a=1&b=2"
        for mode in (Editor.VISUAL, Editor.MARKDOWN):
            self.w.load("Read more", {})
            self.w.tabs.setCurrentIndex(mode)
            edit = self.w.stack.currentWidget()
            edit.selectAll()
            with patch("editor.QInputDialog.getText", return_value=(url, True)):
                self.w._action("Web link")
            self.assertEqual(self.w.source(), f"[Read more]({url})")
            self.w.load(self.w.source(), {})
            self.w.tabs.setCurrentIndex(Editor.PREVIEW)
            self.app.processEvents()
            view = self.w.visual
            pos = view.cursorRect().center() + QPoint(2, 0)
            self.assertEqual(view.anchorAt(pos), url)
            with patch("editor.QDesktopServices.openUrl") as launch:
                self.dialog.return_value = QMessageBox.StandardButton.Cancel
                QTest.mouseClick(view.viewport(), Qt.MouseButton.LeftButton, pos=pos)
                launch.assert_not_called()
                self.dialog.return_value = QMessageBox.StandardButton.Open
                QTest.mouseClick(view.viewport(), Qt.MouseButton.LeftButton, pos=pos)
                launch.assert_called_once()
                self.assertEqual(launch.call_args.args[0].toString(), url)

    def test_plain_address_and_blocked_links_do_not_launch(self):
        self.dialog.return_value = QMessageBox.StandardButton.Open
        with patch("editor.QDesktopServices.openUrl") as launch:
            for text in ("https://example.org", "[file](file:///blocked)",
                         "[login](https://user@example.org)", "[bad](javascript:alert)"):
                self.w.load(text, {})
                self.w.tabs.setCurrentIndex(Editor.PREVIEW)
                self.app.processEvents()
                edit = self.w.visual
                pos = edit.cursorRect().center() + QPoint(2, 0)
                QTest.mouseClick(edit.viewport(), Qt.MouseButton.LeftButton, pos=pos)
            self.dialog.assert_not_called()
            launch.assert_not_called()

    def test_click_only_exact_page_links(self):
        followed = QSignalSpy(self.w.follow)
        for target in ("file:///blocked", "https://invalid.example", f"wiki:{ID}?x",
                       "wiki:abc", f"asset:{ID}", f"wiki:{ID}"):
            self.w.load(f"[click]({target})", {})
            self.w.tabs.setCurrentIndex(2)
            self.app.processEvents()
            edit = self.w.visual
            pos = edit.cursorRect().center() + QPoint(2, 0)
            self.assertEqual(edit.anchorAt(pos), target)
            QTest.mouseClick(edit.viewport(), Qt.MouseButton.LeftButton, pos=pos)
        self.assertEqual(list(followed), [[ID]])

    def test_page_zoom_scales_rendered_image_and_explicit_text(self):
        buf = QBuffer()
        buf.open(QIODevice.OpenModeFlag.WriteOnly)
        image = QImage(50, 30, QImage.Format.Format_RGB32)
        image.fill(Qt.GlobalColor.red)
        self.assertTrue(image.save(buf, "PNG"))
        source = f"![a](asset:{ID})\n\n<!--wiki:pt=18-->Hi<!--/wiki-->"
        self.w.load(source, {ID: bytes(buf.data())})
        self.w.tabs.setCurrentIndex(Editor.VISUAL)
        viewer = Viewer()
        viewer.resize(400, 240)
        viewer.render(source, self.w.images)
        viewer.show()
        self.addCleanup(viewer.close)
        for surface in (viewer, self.w.visual):
            for steps, factor in ((0, 1), (10, 2), (-2, 0.8), (0, 1)):
                surface.set_zoom(steps)
                self.app.processEvents()
                shot = surface.viewport().grab().toImage()
                ratio = shot.devicePixelRatio()
                width = sum(shot.pixelColor(x, int(18 * ratio)) == QColor("red")
                            for x in range(shot.width()))
                self.assertAlmostEqual(width / ratio, 50 * factor, delta=1)
                text = surface.document().lastBlock().layout().lineAt(0).naturalTextWidth()
                if steps == 0:
                    baseline = text
                self.assertAlmostEqual(text, baseline * factor, delta=3)
        self.assertEqual(self.w.source(), source)

    def test_line_toggles_switch_on_and_off_without_stacking(self):
        start = QTextCursor.MoveOperation.Start
        end = QTextCursor.MoveOperation.End
        keep = QTextCursor.MoveMode.KeepAnchor
        self.dialog.return_value = QMessageBox.StandardButton.Ok
        for source, action, expected in (
                ("one\n\ntwo", "Heading 2", "## one\n\n## two"),
                ("- item", "Heading", "- # item"),
                ("> quoted", "Heading", "> # quoted"),
                ("line", "Bullets", "- line"),
                ("line", "Numbered", "1. line"),
                ("line", "Quote", "> line")):
            for mode in (Editor.MARKDOWN, Editor.VISUAL):
                if mode == Editor.VISUAL and source.startswith(("-", ">")):
                    continue
                with self.subTest(source=source, action=action, mode=mode):
                    self.w.load(source, {})
                    self.w.tabs.setCurrentIndex(mode)
                    edit = self.w.stack.currentWidget()
                    for text in (expected, source):
                        edit.moveCursor(start)
                        cursor = edit.textCursor()
                        cursor.movePosition(end, keep)
                        edit.setTextCursor(cursor)
                        self.w._action(action)
                        self.assertEqual(self.w.source(), text)

    def test_nested_lists_tasks_and_rules_survive_visual_saves(self):
        source = ("- Day one\n    - Louvre\n        - Wing\n- Day two\n\n1. Pack\n    1. Bag\n2. Book\n\n"
                  "- [ ] passport\n- [x] tickets\n\n---\n\nEnd.")
        once = _markdown(_parse(source))
        self.assertEqual(once, _markdown(_parse(once)))
        for expected in ("- Day one\n    - Louvre\n        - Wing\n- Day two", "    1. Bag\n2. Book",
                         "- [ ] passport\n- [x] tickets", "\n\n---\n\nEnd."):
            self.assertIn(expected, once)

    def test_visual_heading_styles_the_whole_paragraph_and_new_text(self):
        self.w.load("some plain words", {})
        self.w.tabs.setCurrentIndex(Editor.VISUAL)
        visual = self.w.visual
        visual.setTextCursor(visual.document().find("plain"))
        self.w._action("Heading")
        runs = visual.document().begin().begin().fragment()
        self.assertEqual((runs.length(), runs.charFormat().fontWeight()), (len("some plain words"), 700))
        self.w.load("", {})
        self.w.tabs.setCurrentIndex(Editor.VISUAL)
        self.w._action("Heading")
        visual.insertPlainText("Title")
        self.assertEqual(visual.textCursor().charFormat().fontWeight(), 700)
        self.assertEqual(self.w.source(), "# Title")

    def test_one_toolbar_row_offers_styles_and_shows_table_tools_only_in_tables(self):
        self.dialog.return_value = QMessageBox.StandardButton.Ok
        self.w.load("## Head\n\n> said\n\nSome **bold** words\n\n| A |\n| --- |\n| cell |", {})
        self.w.tabs.setCurrentIndex(Editor.VISUAL)
        visual = self.w.visual
        for word, style in (("Head", "Heading 2"), ("said", "Quote"), ("words", "Normal text")):
            visual.setTextCursor(visual.document().find(word))
            self.assertEqual(self.w.style_button.text(), f"{style} ▾")
            self.assertFalse(self.w.table_tools.isVisible())
            self.w.format_actions["Normal"].trigger()
        self.assertTrue(self.w.source().startswith("Head\n\nsaid\n\nSome **bold** words"), self.w.source())
        visual.setTextCursor(visual.document().find("cell"))
        self.assertTrue(self.w.table_tools.isVisible())
        self.assertFalse(self.w.style_button.isEnabled())
        self.w.tabs.setCurrentIndex(Editor.MARKDOWN)
        self.assertFalse(self.w.table_tools.isVisible() or self.w.style_actions["Underline"].isVisible())
        self.w.load("> ## Quoted head", {})
        self.w.format_actions["Normal"].trigger()
        self.assertEqual(self.w.source(), "Quoted head")

    def test_line_toggles_are_unavailable_in_table_cells(self):
        self.dialog.return_value = QMessageBox.StandardButton.Ok
        self.w.load("Text\n\n| A |\n| --- |\n| cell |", {})
        self.w.tabs.setCurrentIndex(Editor.VISUAL)
        visual = self.w.visual
        visual.setTextCursor(visual.document().find("cell"))
        for name in ("Heading", "Bullets", "Quote"):
            self.assertFalse(self.w.format_actions[name].isEnabled())
        visual.setTextCursor(visual.document().find("Text"))
        self.assertTrue(self.w.format_actions["Heading"].isEnabled())

    def test_quick_clicks_fold_and_unfold_without_selecting(self):
        viewer = Viewer()
        self.addCleanup(viewer.close)
        viewer.resize(400, 300)
        viewer.render("# Overview\n\nIntro.", self.w.images)
        viewer.show()
        self.app.processEvents()
        heading = viewer.document().begin()
        centre = viewer.cursorRect(QTextCursor(heading)).center()
        QTest.mouseDClick(viewer.viewport(), Qt.MouseButton.LeftButton, pos=centre)  # includes the first click
        self.assertEqual(heading.userState(), -1)
        self.assertFalse(viewer.textCursor().hasSelection())

    def test_heading_fold_click_hides_nested_section_and_reveal_restores_it(self):
        viewer = Viewer()
        self.addCleanup(viewer.close)
        viewer.resize(400, 300)
        viewer.render("# Overview\n\nIntro.\n\n## Details\n\nDetail text.\n\n## Notes\n\nNote text.",
                     self.w.images)
        viewer.show()
        self.app.processEvents()
        doc = viewer.document()
        overview = doc.begin()
        intro, details, detail_text, notes = (doc.findBlockByNumber(i) for i in (1, 2, 3, 4))
        rect = viewer.cursorRect(QTextCursor(overview))
        QTest.mouseClick(viewer.viewport(), Qt.MouseButton.LeftButton, pos=rect.center())
        self.assertEqual(overview.userState(), 1)
        for block in (intro, details, detail_text, notes):
            self.assertFalse(block.isVisible())
        QTest.mouseClick(viewer.viewport(), Qt.MouseButton.LeftButton, pos=rect.center())
        self.assertEqual(overview.userState(), -1)
        for block in (intro, details, detail_text, notes):
            self.assertTrue(block.isVisible())
        below = QPoint(rect.center().x(), viewer.viewport().height() - 5)
        viewer._toggle_fold(notes)
        QTest.mouseClick(viewer.viewport(), Qt.MouseButton.LeftButton, pos=below)
        self.assertEqual(notes.userState(), 1)  # empty space below a heading does not toggle it
        viewer._toggle_fold(notes)
        # Folding a subsection only hides its own content, not a following sibling heading.
        viewer._toggle_fold(details)
        self.assertFalse(detail_text.isVisible())
        self.assertTrue(notes.isVisible())
        viewer._toggle_fold(overview)
        self.assertFalse(notes.isVisible())
        self.assertFalse(details.isVisible())  # hidden transitively by the folded ancestor
        viewer.reveal(notes.position())
        self.assertTrue(notes.isVisible())
        self.assertTrue(details.isVisible())
        self.assertFalse(detail_text.isVisible())  # the inner fold survives unfolding its ancestor

    def test_folding_collapses_tables_infoboxes_and_quote_shading(self):
        viewer = Viewer()
        self.addCleanup(viewer.close)
        viewer.resize(400, 400)
        viewer.render("## One\n\n" + infobox_markdown("Right", None, [("Capital", "Paris")])
                      + "\n\n| A |\n| --- |\n| 1 |\n\n> quoted\n\n## Two\n\nEnd.", self.w.images)
        viewer.show()

        def picture():
            self.app.processEvents()
            return viewer.viewport().grab().toImage()

        def heights():
            doc = viewer.document()
            return [doc.documentLayout().frameBoundingRect(t).height() for t in doc.rootFrame().childFrames()]

        opened, sizes = picture(), heights()
        viewer._toggle_fold(viewer.document().begin())
        folded = picture()
        self.assertEqual(heights(), [0, 0])
        plain = Viewer()
        self.addCleanup(plain.close)
        plain.resize(400, 400)
        plain.render("## One\n\n## Two\n\nEnd.", self.w.images)
        plain.show()
        self.app.processEvents()
        # Nothing but the two headings and the remaining text is drawn: no grid lines or shading.
        colours = lambda image: {image.pixel(x, y) for x in range(image.width()) for y in range(image.height())}
        self.assertLessEqual(colours(folded), colours(plain.viewport().grab().toImage()))
        viewer._toggle_fold(viewer.document().begin())
        self.assertEqual(picture(), opened)
        self.assertEqual(heights(), sizes)

    def test_click_zoomed_image_opens_independent_preview(self):
        from PyQt6.QtWidgets import QGraphicsView
        buf = QBuffer()
        buf.open(QIODevice.OpenModeFlag.WriteOnly)
        image = QImage(80, 50, QImage.Format.Format_RGB32)
        image.fill(Qt.GlobalColor.red)
        self.assertTrue(image.save(buf, "PNG"))
        self.w.images.reset({ID: bytes(buf.data())})
        viewer = Viewer()
        self.addCleanup(viewer.close)
        viewer.render(f"![a](asset:{ID})", self.w.images)
        viewer.set_zoom(10)
        viewer.show()
        self.app.processEvents()
        QTest.mouseClick(viewer.viewport(), Qt.MouseButton.LeftButton, pos=QPoint(200, 20))
        self.assertIsNone(viewer.findChild(QGraphicsView))
        QTest.mouseClick(viewer.viewport(), Qt.MouseButton.LeftButton, pos=QPoint(120, 20))
        view = viewer.findChild(QGraphicsView)
        self.assertIsNotNone(view)
        self.assertTrue(view.isVisible())
        self.assertEqual(view.scene().items()[0].pixmap().size(), image.size())
        buttons = {b.text(): b for b in view.window().findChildren(QPushButton)}
        buttons["100%"].click()
        buttons["+"].click()
        self.assertGreater(view.transform().m11(), 1)
        QTest.keyClick(view, Qt.Key.Key_Escape)
        self.assertFalse(view.isVisible())
        self.assertEqual(viewer.page_scale, 2)

    def test_images_are_memory_only(self):
        buf = QBuffer()
        buf.open(QIODevice.OpenModeFlag.WriteOnly)
        image = QImage(5, 5, QImage.Format.Format_RGB32)
        image.fill(Qt.GlobalColor.red)
        self.assertTrue(image.save(buf, "PNG"))
        urls = [f"asset:{ID}", f"asset:{ID}/bad", "file:///blocked.png",
                "relative.png", "https://invalid.example/x", "data:image/png,abc"]
        self.w.load(" ".join(f"![a]({url})" for url in urls), {ID: bytes(buf.data())})
        self.w.tabs.setCurrentIndex(2)
        self.w.grab()
        for url in urls:
            self.assertEqual(self.w.images.cache[url].isNull(), url != urls[0])
        self.w.load(f"![a]({urls[0]})", {ID: b"<svg/>"})
        self.w.tabs.setCurrentIndex(2)
        self.w.grab()
        self.assertTrue(self.w.images.cache[urls[0]].isNull())

    def test_html_and_rich_paste(self):
        tag = '<img src="file:///blocked.png">'
        self.w.load(tag, {})
        self.w.tabs.setCurrentIndex(2)
        self.assertEqual(self.w.visual.toPlainText(), tag)
        for mode in (0, 1):
            self.w.load("", {})
            self.w.tabs.setCurrentIndex(mode)
            edit = self.w.stack.currentWidget()
            mime = QMimeData()
            mime.setHtml(tag)
            edit.insertFromMimeData(mime)
            self.assertEqual(self.w.source(), "")
            mime.setText("plain")
            edit.insertFromMimeData(mime)
            self.assertEqual(self.w.source(), "plain")
            self.assertFalse(edit.acceptDrops())


if __name__ == "__main__":
    unittest.main()
