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
            dialog.facts.setPlainText("Capital: Paris")
            return 1

        with patch.object(wiki._InfoboxDialog, "exec", fake_exec):
            w.infobox()
        source_md = w.editor.source()
        self.assertIn("<!--wiki:infobox=Left-->", source_md)
        self.assertIn(f"![flag.png](asset:{key})", source_md)
        self.assertIn("Capital: Paris", source_md)
        with patch.object(wiki._InfoboxDialog, "exec", return_value=0):
            w.infobox()
        self.assertEqual(w.editor.source(), source_md)

    def test_canvas_drawing_is_applied_saved_and_searchable(self):
        w = self.w

        def draw(dialog):
            dialog.add(dict(type="card", color="#000000", x=0, y=0, text="nebula"))
            dialog.add(dict(type="rect", color="#000000", x=0, y=80, w=40, h=30))
            dialog.scene.items()[0].setSelected(True)  # the newest item is on top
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
        w.navigate(self.root)

        def pick(dialog):
            dialog.choose(("page", child))
            return 1

        with patch.object(wiki.graph.GraphDialog, "exec", pick):
            w.graph_view()
        self.assertEqual(w.current, child)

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
