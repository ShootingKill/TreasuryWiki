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
