"""Desktop entry point."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from functools import partial
from pathlib import Path
import re
import sys

from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtGui import QAction, QTextCursor
from PyQt6.QtWidgets import (
    QApplication, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QHBoxLayout,
    QInputDialog, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMainWindow,
    QMenu, QMessageBox, QPlainTextEdit, QProgressBar, QPushButton, QSplitter,
    QTabWidget, QToolButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget,
)

import appearance
import board
import canvas
import documents
import drive
from editor import Editor, Viewer, infobox_markdown
import graph
import services
import vault

ROLE = Qt.ItemDataRole.UserRole
B = QMessageBox.StandardButton
WIKI = "Wiki (*.wiki)"
BACKUP = "Portable backup (*.zip)"
LINK = vault.LINK


class _InfoboxDialog(QDialog):
    def __init__(self, parent, images):
        super().__init__(parent)
        self.setWindowTitle("Insert infobox")
        self.resize(420, 360)
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("Float beside the body text:"))
        self.side = QComboBox()
        self.side.addItems(["Right", "Left"])
        layout.addWidget(self.side)
        layout.addWidget(QLabel("Image (optional):"))
        self.image = QComboBox()
        self.image.addItem("None", None)
        for key, name in images.items():
            self.image.addItem(name, key)
        layout.addWidget(self.image)
        layout.addWidget(QLabel("Facts, one \"Key: Value\" pair per line:"))
        self.facts = QPlainTextEdit()
        self.facts.setPlaceholderText("Capital: Paris\nPopulation: 2.1M")
        layout.addWidget(self.facts)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)


def message(parent, text, buttons=B.Ok):
    box = QMessageBox(parent)
    box.setWindowTitle("Wiki")
    box.setTextFormat(Qt.TextFormat.PlainText)
    box.setText(text)
    box.setStandardButtons(buttons)
    box.setDefaultButton(B.Cancel if buttons & B.Cancel else B.Ok)
    return box.exec()


def target(parent, title, pattern, suggested=""):
    name = QFileDialog.getSaveFileName(parent, title, suggested, pattern)[0]
    if name:
        path = Path(name)
        if not path.suffix and pattern in (WIKI, BACKUP):
            path = path.with_suffix(".wiki" if pattern == WIKI else ".zip")
        if path.exists():
            message(parent, "Choose a new filename. Existing files are not overwritten.")
        else:
            return path


def choose(parent, title, items):
    if not items:
        message(parent, "No matching items.")
        return None
    labels = [f"{i}. {label}" for i, label in enumerate(items.values(), 1)]
    label, ok = QInputDialog.getItem(parent, title, "Select", labels, 0, False)
    return list(items)[labels.index(label)] if ok else None


class Busy(QDialog):
    def reject(self):
        # The caller cannot abandon a write while it is in progress.
        pass


def run(parent, title, task):
    dialog = Busy(parent)
    dialog.setWindowTitle(title)
    dialog.setMinimumWidth(320)
    layout = QVBoxLayout(dialog)
    progress = QProgressBar()
    progress.setRange(0, 0)
    layout.addWidget(progress)
    with ThreadPoolExecutor(1) as pool:
        future = pool.submit(task)
        timer = QTimer(dialog)
        timer.timeout.connect(lambda: dialog.accept() if future.done() else None)
        timer.start(25)
        dialog.exec()
        timer.stop()
        try:
            return future.result()
        except (OSError, ValueError, OverflowError, RuntimeError) as exc:
            message(parent, f"{title} failed: {exc}")
            return None


class UserGuide(QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle("Personal Wiki | User guide")
        self.resize(900, 590)
        layout = QVBoxLayout(self)
        self.search = QLineEdit(placeholderText="Search all help topics (Ctrl+F)")
        self.search.setClearButtonEnabled(True)
        layout.addWidget(self.search)
        splitter = QSplitter()
        layout.addWidget(splitter, 1)
        self.topics = QTreeWidget()
        self.topics.setHeaderHidden(True)
        self.topics.setWordWrap(True)
        splitter.addWidget(self.topics)
        article = QWidget()
        content = QVBoxLayout(article)
        self.heading = QLabel()
        self.heading.setTextFormat(Qt.TextFormat.PlainText)
        self.heading.setWordWrap(True)
        self.heading.setStyleSheet("font-size: 19px; font-weight: 600")
        content.addWidget(self.heading)
        self.body = QPlainTextEdit()
        self.body.setReadOnly(True)
        content.addWidget(self.body)
        splitter.addWidget(article)
        splitter.setSizes([305, 595])
        self.sections = []
        for filename in ("README.rst", "editor.rst", "services.rst", "drive.rst"):
            try:
                text = Path(__file__).with_name(filename).read_text(encoding="utf-8")
                # Each underlined subsection is one independently searchable article.
                parts = re.split(r"^(.+)\n-{3,}$", text.replace("``", ""), flags=re.MULTILINE)
                if len(parts) < 3 or not all(part.strip() for part in parts):
                    raise ValueError("Expected a title and nonempty help topics.")
                section = parts[0].splitlines()[0]
                topics = [(title, body.strip()) for title, body in zip(parts[1::2], parts[2::2])]
            except (OSError, ValueError) as exc:
                section = "Guide unavailable"
                topics = [(filename, f"Could not open {filename}: {exc}")]
            self.sections.append((section, topics))

        find = QAction("Search help", self)
        find.setShortcut("Ctrl+F")
        find.triggered.connect(self.focus_search)
        self.addAction(find)
        self.topics.currentItemChanged.connect(self.read_topic)
        self.search.textChanged.connect(self.filter_topics)
        self.search.returnPressed.connect(self.topics.setFocus)
        self.filter_topics("")

    def focus_search(self):
        self.search.setFocus()
        self.search.selectAll()

    def filter_topics(self, query):
        words = query.casefold().split()
        self.topics.clear()
        first = preferred = None
        for section, topics in self.sections:
            group = QTreeWidgetItem([section])
            group.setFlags(group.flags() & ~Qt.ItemFlag.ItemIsSelectable)
            for title, body in topics:
                haystack = f"{section} {title} {body}".casefold()
                if not all(word in haystack for word in words):
                    continue
                item = QTreeWidgetItem(group, [title])
                item.setData(0, ROLE, body)
                if first is None:
                    first = item
                if preferred is None and all(word in title.casefold() for word in words):
                    preferred = item
            if group.childCount():
                self.topics.addTopLevelItem(group)
                group.setExpanded(True)
        if first is None:
            self.heading.setText("No matching topics")
            self.body.setPlainText("Try fewer words or clear the search box to see every topic.")
        else:
            self.topics.setCurrentItem(preferred or first)

    def read_topic(self, item):
        if item is not None and item.parent() is not None:
            self.heading.setText(item.text(0))
            self.body.setPlainText(item.data(0, ROLE))
            if self.search.text().strip():
                self.body.find(self.search.text().strip())


class Wiki(QMainWindow):
    def __init__(self):
        super().__init__()
        appearance.apply()
        self.zoom_steps = 0
        self.data = vault.new("No wiki open")
        self.path = self.previous = None
        self.current = self.password = ""
        self.dirty = False
        self.texts = {}
        self.sync_state = "Local only"
        self.resize(1160, 780)
        self.setAcceptDrops(True)
        self.actions_by_name = {}
        self.user_guide = None
        self.autosave_timer = QTimer(self)
        self.autosave_timer.setSingleShot(True)
        self.autosave_timer.setInterval(10000)
        self.autosave_timer.timeout.connect(self.autosave)
        self.setup_actions()
        self.welcome = QWidget()
        home = QVBoxLayout(self.welcome)
        home.addStretch()
        headline = QLabel("Personal wiki")
        headline.setStyleSheet("font-size:30px;font-weight:600")
        home.addWidget(headline, alignment=Qt.AlignmentFlag.AlignCenter)
        for name in ("Create wiki", "Open wiki", "Import backup"):
            button = QPushButton(name)
            button.setMinimumSize(250, 42)
            button.clicked.connect(self.actions_by_name[name].trigger)
            home.addWidget(button, alignment=Qt.AlignmentFlag.AlignCenter)
        home.addStretch()

        self.split = QSplitter()
        side = QWidget()
        nav = QVBoxLayout(side)
        self.query = QLineEdit(placeholderText="Search text, then press Enter")
        self.query.returnPressed.connect(self.search)
        nav.addWidget(self.query)
        self.scope = QComboBox()
        nav.addWidget(self.scope)
        self.filters = QListWidget()
        self.filters.setObjectName("tagFilters")
        self.filters.setSelectionMode(QListWidget.SelectionMode.MultiSelection)
        self.filters.setMaximumHeight(95)
        nav.addWidget(QLabel("Require all selected tags"))
        nav.addWidget(self.filters)
        row = QHBoxLayout()
        for name, slot in (("Search", self.search), ("Clear", self.clear_search)):
            button = QPushButton(name)
            button.clicked.connect(slot)
            row.addWidget(button)
        nav.addLayout(row)
        self.tabs = QTabWidget()
        self.tree = QTreeWidget()
        self.tree.setObjectName("pageTree")
        self.tree.setHeaderHidden(True)
        self.tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self.tree_menu)
        self.tree.itemClicked.connect(self.tree_open)
        self.tree.itemActivated.connect(self.tree_open)
        self.tabs.addTab(self.tree, "Pages")
        self.results = QListWidget()
        self.results.itemActivated.connect(self.result_open)
        self.tabs.addTab(self.results, "Matches")
        self.tag_tree = QTreeWidget()
        self.tag_tree.setObjectName("tagTree")
        self.tag_tree.setHeaderHidden(True)
        self.tag_tree.itemClicked.connect(self.tree_tag_open)
        self.tag_tree.itemActivated.connect(self.tree_tag_open)
        self.tag_nodes = {}
        self.tabs.addTab(self.tag_tree, "Tags")
        nav.addWidget(self.tabs)
        self.split.addWidget(side)
        self.panel = QWidget()
        page = QVBoxLayout(self.panel)
        modes = QHBoxLayout()
        self.view_button = QPushButton("View")
        self.edit_button = QPushButton("Edit")
        for button, editing, shortcut in ((self.view_button, False, "F6"),
                                          (self.edit_button, True, "Ctrl+E")):
            button.setCheckable(True)
            button.setShortcut(shortcut)
            button.setToolTip(f"{button.text()} ({shortcut})")
            button.clicked.connect(partial(self.set_editing, editing))
            modes.addWidget(button)
        self.canvas_button = QPushButton("Edit canvas")
        self.canvas_button.clicked.connect(lambda: self.edit_canvas())
        modes.addWidget(self.canvas_button)
        modes.addStretch()
        self.zoom_out = QToolButton()
        self.zoom_percent = QToolButton()
        self.zoom_in = QToolButton()
        for button, text, hint, delta in (
            (self.zoom_out, "-", "Zoom out (Ctrl+-)", -1),
            (self.zoom_percent, "100%", "Reset zoom to 100% (Ctrl+0)", 0),
            (self.zoom_in, "+", "Zoom in (Ctrl++)", 1),
        ):
            button.setText(text)
            button.setToolTip(hint)
            button.setAccessibleName(hint)
            button.clicked.connect(lambda checked=False, step=delta: self.zoom(step))
            modes.addWidget(button)
        page.addLayout(modes)
        self.title = QLineEdit(placeholderText="Page title")
        self.title.setStyleSheet("font-size:22px;font-weight:600")
        self.tags = QLineEdit(placeholderText="Tags, separated by commas")
        for field in (self.title, self.tags):
            field.textEdited.connect(self.modified)
            page.addWidget(field)
        self.editor = Editor()
        self.editor.tabs.setTabVisible(2, False)
        self.viewer = Viewer()
        for surface in (self.viewer, self.editor.visual, self.editor.raw):
            surface.extendMenu.connect(self.page_menu)
            surface.zoomRequested.connect(self.zoom)
        self.viewer.follow.connect(self.navigate)
        self.toc = QTreeWidget()
        self.toc.setObjectName("tableOfContents")
        self.toc.setHeaderHidden(True)
        self.toc.setMaximumHeight(130)
        self.toc.itemClicked.connect(self.toc_jump)
        self.toc.hide()
        page.addWidget(self.toc)
        page.addWidget(self.viewer, 1)
        self.editor.changed.connect(self.modified)
        self.editor.follow.connect(self.navigate)
        self.editor.pickLink.connect(self.link)
        self.editor.pickImage.connect(self.image)
        self.editor.pickInfobox.connect(self.infobox)
        page.addWidget(self.editor, 1)
        self.related = QListWidget()
        self.related.setMaximumHeight(100)
        self.related.itemActivated.connect(self.result_open)
        page.addWidget(QLabel("Backlinks, broken links, attachments and related pages"))
        page.addWidget(self.related)
        self.split.addWidget(self.panel)
        self.split.setSizes([285, 875])
        self.split.setCollapsible(1, False)
        self.stack = QWidget()
        layout = QVBoxLayout(self.stack)
        layout.addWidget(self.welcome)
        layout.addWidget(self.split)
        self.setCentralWidget(self.stack)
        self.split.hide()
        self.show_page("")

    def setup_actions(self):
        groups = {
            "&Wiki": [
                ("Create wiki", self.create, "Ctrl+Shift+N"),
                ("Open wiki", self.open, "Ctrl+O"),
                ("Import backup", partial(self.open, True), ""),
                ("Export backup", self.export, ""),
                ("Recovery copy", self.recovery, ""),
                ("Encryption", self.encryption, ""),
                ("History limit", self.retention, ""),
                ("Autosave", self.toggle_autosave, ""),
            ],
            "&Page": [
                ("New page", self.add, "Ctrl+N"),
                ("New child", partial(self.add, True), "Ctrl+Alt+N"),
                ("New canvas", self.new_canvas, ""),
                ("Canvas", self.edit_canvas, "Ctrl+Shift+D"),
                ("Save", self.save, "Ctrl+S"),
                ("Move", self.move, ""),
                ("Revisions", self.history, "Ctrl+H"),
                ("Delete subtree", self.delete, ""),
                ("Find", lambda: self.query.setFocus(), "Ctrl+F"),
                ("Focus tree", lambda: self.tree.setFocus(), "Ctrl+L"),
            ],
            "&Library": [
                ("Attach files", self.upload, "Ctrl+Shift+A"),
                ("Add to library", partial(self.upload, False), ""),
                ("Browse files", self.library, ""),
                ("Import Markdown", self.import_md, ""),
                ("Text indexing", self.indexing, ""),
                ("Rebuild search", self.rebuild, ""),
                ("Research", self.research, ""),
                ("AI chat", self.ai, "Ctrl+Shift+J"),
            ],
            "&Sync": [
                ("Sync / retry", self.sync, ""),
                ("Disconnect Drive", self.disconnect, ""),
            ],
            "&View": [
                ("Graph view", self.graph_view, "Ctrl+G"),
                ("Appearance", lambda: appearance.Appearance(self).exec(), ""),
                ("Zoom in", partial(self.zoom, 1), "Ctrl++"),
                ("Zoom out", partial(self.zoom, -1), "Ctrl+-"),
                ("Reset zoom", partial(self.zoom, 0), "Ctrl+0"),
            ],
            "&Help": [("User guide", self.guide, "Shift+F1")],
        }
        for title, items in groups.items():
            menu = self.menuBar().addMenu(title)
            for name, callback, shortcut in items:
                action = QAction(name, self)
                if name in ("Autosave", "Text indexing", "Encryption"):
                    action.setCheckable(True)
                if shortcut:
                    action.setShortcut(shortcut)
                if name == "Zoom in":
                    action.setShortcuts(["Ctrl++", "Ctrl+="])
                action.triggered.connect(lambda checked=False, fn=callback: fn())
                if name in ("Text indexing", "Encryption"):
                    action.triggered.connect(self.sync_settings)
                self.actions_by_name[name] = action
                menu.addAction(action)
        toolbar = self.addToolBar("Wiki")
        toolbar.setMovable(False)
        for key in ("Open wiki", "New page", "New child", "Save", "Revisions",
                    "Attach files", "Browse files", "Graph view", "Research", "AI chat", "Sync / retry", "User guide"):
            toolbar.addAction(self.actions_by_name[key])

    def guide(self):
        if self.user_guide is None:
            self.user_guide = UserGuide(self)
        self.user_guide.showNormal()
        self.user_guide.raise_()
        self.user_guide.activateWindow()
        self.user_guide.focus_search()

    def toggle_autosave(self):
        self.autosave_timer.stop()
        if self.actions_by_name["Autosave"].isChecked() and self.dirty:
            self.autosave_timer.start()
        self.status()

    def autosave(self):
        if not (self.dirty and self.current and self.actions_by_name["Autosave"].isChecked()):
            return
        if QApplication.activeModalWidget() or QApplication.activePopupWidget():
            self.autosave_timer.start()
            return
        if not self.title.text().strip():
            self.statusBar().showMessage("Autosave paused: enter a page title. Edits are not saved.")
            return
        focus = QApplication.focusWidget()
        if self.commit(self.edited()):
            self.dirty = False
            self.tree.setCurrentItem(self.nodes[self.current])
            self.status()
        else:
            self.actions_by_name["Autosave"].setChecked(False)
            self.statusBar().showMessage("Autosave failed and is now off. Edits retained; retry with Ctrl+S.")
        if focus:
            focus.setFocus()

    def status(self):
        flag = "Unsaved edits" if self.dirty else "Saved"
        if self.actions_by_name["Autosave"].isChecked():
            flag += " (autosave on)"
        self.setWindowTitle(f"{'* ' if self.dirty else ''}{self.data['name']} - Personal wiki")
        if self.path:
            protection = "Encrypted" if self.password else "Not encrypted"
            self.statusBar().showMessage(f"{flag}   |   {self.sync_state}   |   {protection}   |   {self.path}")

    def modified(self):
        self.dirty = True
        if self.actions_by_name["Autosave"].isChecked():
            self.autosave_timer.start()
        self.status()

    def leave(self):
        if not self.dirty:
            return True
        answer = message(self, "Save changes before leaving this page?", B.Save | B.Discard | B.Cancel)
        if answer == B.Discard:
            self.show_page(self.current)
            return True
        return answer == B.Save and self.save()

    def closeEvent(self, event):
        if not self.leave():
            event.ignore()

    def commit(self, data, *, password=None, synced=False):
        if password is None:
            password = self.password
        if not synced:
            data["pending"] = True
        token = run(self, "Saving wiki", lambda: vault.write(
            self.path, vault.pack(data, password), self.previous))
        if not token:
            return False
        self.previous, self.data, self.password = token, data, password
        if not synced:
            self.sync_state = "Pending local changes"
        self.refresh()
        return True

    def activate(self, path, data, password, token):
        self.actions_by_name["Autosave"].setChecked(False)
        self.path, self.data = path, data
        self.password, self.previous = password, token
        self.sync_state = "Pending local changes" if data["pending"] else "Remote status not checked"
        self.welcome.hide()
        self.split.show()
        self.clear_search()
        self.refresh()
        self.show_page(next(iter(data["pages"]), ""))
        self.rebuild()
        try:
            conflicts = [p.name for p in path.parent.iterdir()
                         if p != path and p.stem.startswith(path.stem) and p.suffix == path.suffix]
        except OSError as exc:
            message(self, f"Unable to check for external conflict files: {exc}")
        else:
            if conflicts:
                message(self, "Possible external conflict copies; review separately:\n" + "\n".join(conflicts))

    def create(self):
        if not self.leave():
            return
        name, ok = QInputDialog.getText(self, "New wiki", "Name")
        if not ok or not name.strip():
            return
        data = vault.new(name.strip())
        vault.update(data, vault.uid(), vault.revision("Home"))
        self.create_file(data)

    def create_file(self, data):
        path = target(self, "New wiki - avoid externally synchronized folders", WIKI)
        if path:
            password = self.ask_password()
            if password is None:
                return
            token = run(self, "Creating wiki", lambda: vault.write(path, vault.pack(data, password)))
            if token:
                self.activate(path, data, password, token)

    def open(self, importing=False):
        if not self.leave():
            return
        name = QFileDialog.getOpenFileName(self, "Open", "", BACKUP if importing else WIKI)[0]
        if not name:
            return
        path = Path(name)
        raw = run(self, "Reading wiki", lambda: vault.read(path))
        if raw is None:
            return
        password = ""
        if raw.startswith(vault.MAGIC):
            password, ok = QInputDialog.getText(self, "Unlock", "Password", QLineEdit.EchoMode.Password)
            if not ok:
                return
        data = run(self, "Validating wiki", lambda: vault.unpack(raw, password))
        if data:
            if importing:
                data.update(id=vault.uid(), sync={}, pending=True)
                self.create_file(data)
            else:
                self.activate(path, data, password, vault.digest(raw))

    def ask_password(self):
        password, ok = QInputDialog.getText(
            self, "Wiki encryption",
            "Password (blank for unencrypted). Protects the saved snapshot, not exports,\n"
            "previous copies or open content. Lost passwords cannot be recovered.",
            QLineEdit.EchoMode.Password)
        if not ok:
            return None
        if password:
            repeat, ok = QInputDialog.getText(self, "Confirm", "Repeat password", QLineEdit.EchoMode.Password)
            if not ok or repeat != password:
                message(self, "Password not confirmed. No changes made.")
                return None
        return password

    def encryption(self):
        if self.leave():
            password = self.ask_password()
            if password is not None and password != self.password:
                if message(self, "Rewrite this file with the new protection and start a new Drive identity? "
                           "Existing Drive snapshots are unchanged. Copy the updated file to your other devices.",
                           B.Ok | B.Cancel) == B.Ok:
                    self.commit(dict(self.data, id=vault.uid(), sync={}), password=password)

    def export(self):
        if not self.leave() or message(self, "Export all content and revisions as an UNENCRYPTED ZIP?",
                                       B.Ok | B.Cancel) != B.Ok:
            return
        path = target(self, "Export backup", BACKUP)
        if path:
            run(self, "Exporting", lambda: vault.write(path, vault.pack(dict(self.data, sync={}))))

    def recovery(self):
        path = target(self, "Save independent wiki including current edits", WIKI)
        if path:
            data = self.edited() if self.dirty else deepcopy(self.data)
            data.update(id=vault.uid(), pending=True, sync={})
            run(self, "Saving recovery copy", lambda: vault.write(path, vault.pack(data, self.password)))

    def sync_settings(self):
        self.actions_by_name["Text indexing"].setChecked(self.data["index"])
        self.actions_by_name["Encryption"].setChecked(bool(self.password))

    def refresh(self):
        self.sync_settings()
        pages = self.data["pages"]
        collapsed = {key for key, item in getattr(self, "nodes", {}).items() if not item.isExpanded()}
        self.tree.clear()
        self.nodes = {}
        scope = self.scope.currentData()
        self.scope.clear()
        self.scope.addItem("All branches", "")
        tags = set()
        for key, p in pages.items():
            node = QTreeWidgetItem([p["title"]])
            node.setData(0, ROLE, key)
            self.nodes[key] = node
            self.scope.addItem(p["title"] + " / " + key[:6], key)
            tags.update(p["tags"])
        for key, p in pages.items():
            self.nodes.get(p["parent"], self.tree.invisibleRootItem()).addChild(self.nodes[key])
        for key, node in self.nodes.items():
            node.setExpanded(key not in collapsed)
        self.scope.setCurrentIndex(max(0, self.scope.findData(scope)))
        selected = {i.text() for i in self.filters.selectedItems()}
        self.filters.clear()
        for tag in sorted(tags):
            QListWidgetItem(tag, self.filters).setSelected(tag in selected)
        self.refresh_tags(pages)
        self.results.clear()
        self.tabs.setCurrentIndex(0)
        self.status()

    def refresh_tags(self, pages):
        expanded = {path for path, node in self.tag_nodes.items() if node.isExpanded()}
        self.tag_tree.clear()
        self.tag_nodes = {}
        under, direct = {}, {}
        # A tag such as "science/physics" nests beneath "science".
        for key, page in pages.items():
            for tag in page["tags"]:
                parts = [part.strip() for part in tag.split("/") if part.strip()]
                for depth in range(1, len(parts) + 1):
                    under.setdefault("/".join(parts[:depth]), set()).add(key)
                if parts:
                    direct.setdefault("/".join(parts), set()).add(key)
        for path in sorted(under):
            parent, _, name = path.rpartition("/")
            node = QTreeWidgetItem([f"#{name} ({len(under[path])})"])
            self.tag_nodes.get(parent, self.tag_tree.invisibleRootItem()).addChild(node)
            self.tag_nodes[path] = node
        for path, keys in direct.items():
            for key in sorted(keys, key=lambda k: pages[k]["title"].casefold()):
                child = QTreeWidgetItem(self.tag_nodes[path], [pages[key]["title"]])
                child.setData(0, ROLE, key)
        for path in expanded & self.tag_nodes.keys():
            self.tag_nodes[path].setExpanded(True)

    def tree_tag_open(self, item, column=0):
        if item.data(0, ROLE):
            self.navigate(item.data(0, ROLE))

    def graph_view(self):
        dialog = graph.GraphDialog(self, self.data["pages"], self.current)
        chosen = dialog.chosen if dialog.exec() else None
        dialog.deleteLater()
        if not chosen:
            return
        kind, key = chosen
        if kind == "page":
            self.navigate(key)
            return
        node = self.tag_nodes.get("/".join(part.strip() for part in key.split("/") if part.strip()))
        if node:
            self.tabs.setCurrentWidget(self.tag_tree)
            node.setExpanded(True)
            self.tag_tree.setCurrentItem(node)

    def new_canvas(self):
        if self.leave():
            title, ok = QInputDialog.getText(self, "New canvas", "Title")
            if ok:
                previous = self.current
                self.add_page(title, canvas.dumps([]), "")
                if self.current != previous:
                    self.edit_canvas()

    def edit_canvas(self):
        if not self.current:
            return
        source = self.editor.source()
        try:
            records = canvas.load(source) or []
        except ValueError:
            message(self, "This page's canvas block is damaged. Fix it in Markdown or restore a revision.")
            return
        dialog = board.CanvasDialog(self, records)
        if dialog.exec() and dialog.records() != dialog.original:
            self.editor.replace_source(canvas.put(source, dialog.records()))
            self.canvas_button.show()
            if self.view_button.isChecked():
                self.set_editing(False)
            self.statusBar().showMessage("Drawing applied to the page. Press Ctrl+S to save it.")
        dialog.deleteLater()

    def zoom(self, delta):
        self.zoom_steps = min(20, max(-3, self.zoom_steps + delta)) if delta else 0
        for surface in (self.viewer, self.editor.raw, self.editor.visual):
            surface.set_zoom(self.zoom_steps)
        self.zoom_percent.setText(f"{self.viewer.page_scale:.0%}")
        self.zoom_out.setEnabled(self.zoom_steps > -3)
        self.zoom_in.setEnabled(self.zoom_steps < 20)

    def set_editing(self, editing, checked=False):
        self.edit_button.setChecked(editing)
        self.view_button.setChecked(not editing)
        for field in (self.title, self.tags):
            field.setReadOnly(not editing)
            field.setFrame(editing)
        self.tags.setVisible(editing or bool(self.tags.text()))
        self.editor.setVisible(editing)
        self.viewer.setVisible(not editing)
        if editing:
            if self.first_edit:
                self.first_edit = False
                self.editor.tabs.setCurrentIndex(Editor.VISUAL)
            self.editor.stack.currentWidget().setFocus()
        else:
            self.viewer.render(self.editor.source(), self.editor.images)
            self.viewer.setFocus()
        self.refresh_toc(editing)
        self.canvas_button.setVisible(bool(canvas.BLOCK.search(self.editor.source())))

    def refresh_toc(self, editing):
        self.toc.clear()
        if editing:
            self.toc.hide()
            return
        stack, count = {}, 0
        block = self.viewer.document().begin()
        while block.isValid():
            level = block.blockFormat().headingLevel()
            if level:
                count += 1
                item = QTreeWidgetItem([block.text() or "(untitled heading)"])
                item.setData(0, ROLE, block.position())
                stack.get(level - 1, self.toc.invisibleRootItem()).addChild(item)
                stack[level] = item
                for deeper in [l for l in stack if l > level]:
                    del stack[deeper]
            block = block.next()
        self.toc.expandAll()
        self.toc.setVisible(count > 1)

    def toc_jump(self, item, column=0):
        position = item.data(0, ROLE)
        self.viewer.reveal(position)
        cursor = QTextCursor(self.viewer.document())
        cursor.setPosition(position)
        self.viewer.setTextCursor(cursor)
        self.viewer.ensureCursorVisible()

    def show_page(self, key):
        self.autosave_timer.stop()
        self.first_edit = True
        pages = self.data["pages"]
        self.current = key
        self.panel.setEnabled(bool(key))
        for name, action in self.actions_by_name.items():
            if name in ("Save", "New child", "Canvas", "Move", "Delete subtree", "Revisions", "Attach files",
                        "AI chat"):
                action.setEnabled(bool(key))
            elif name not in ("Create wiki", "Open wiki", "Import backup", "Appearance", "User guide"):
                action.setEnabled(bool(self.path))
        page = pages.get(key, vault.revision(""))
        self.title.setText(page["title"])
        self.tags.setText(", ".join(page["tags"]))
        images = {k: f["blob"] for k, f in self.data["files"].items()
                  if Path(f["name"]).suffix.lower() in vault.IMAGES}
        self.editor.load(page["body"], images)
        self.set_editing(False)
        self.related.clear()
        if key:
            self.tree.setCurrentItem(self.nodes[key])
            for ref in set(LINK.findall(page["body"])) - pages.keys():
                QListWidgetItem("Broken page link: " + ref, self.related)
            for k, p in pages.items():
                if key in LINK.findall(p["body"]):
                    self.result(self.related, "Page", k, p["title"])
            for k, f in self.data["files"].items():
                if key in f["pages"]:
                    self.result(self.related, "File", k, f["name"])
            if page["tags"]:
                shared = set(page["tags"])
                for k, p in pages.items():
                    if k != key and shared.intersection(p["tags"]):
                        common = ", ".join(sorted(shared.intersection(p["tags"])))
                        self.result(self.related, "Related", k, p["title"], f"Shares tag(s): {common}")
        self.dirty = False
        self.status()

    def tree_open(self, item, column):
        self.navigate(item.data(0, ROLE))

    def page_menu(self, menu):
        menu.addSeparator()
        menu.addAction(self.actions_by_name["AI chat"])
        menu.addAction(self.actions_by_name["Research"])

    def tree_menu(self, pos):
        item = self.tree.itemAt(pos)
        if not item:
            return
        key = item.data(0, ROLE)
        menu = QMenu(self.tree)
        for name in ("New child", "Move", "Revisions", "Delete subtree"):
            if name == "Delete subtree":
                menu.addSeparator()
            menu.addAction(name)
        choice = menu.exec(self.tree.viewport().mapToGlobal(pos))
        if choice:
            self.navigate(key)
            if self.current == key:
                self.actions_by_name[choice.text()].trigger()
        elif self.current:
            self.tree.setCurrentItem(self.nodes[self.current])
        menu.deleteLater()

    def navigate(self, key):
        if key not in self.data["pages"]:
            message(self, "Broken link: this page does not exist.")
        elif key != self.current and self.leave():
            self.show_page(key)
        elif self.current:
            self.tree.setCurrentItem(self.nodes[self.current])

    def edited(self):
        data = deepcopy(self.data)
        rev = vault.revision(self.title.text(), self.editor.source(),
                             data["pages"][self.current]["parent"], self.tags.text().split(","))
        vault.update(data, self.current, rev)
        return data

    def save(self):
        if self.dirty and not self.commit(self.edited()):
            return False
        if self.dirty:
            self.show_page(self.current)
        return True

    def add(self, child=False):
        if self.leave():
            title, ok = QInputDialog.getText(self, "New page", "Title")
            if ok:
                self.add_page(title, "", self.current if child else "")

    def add_page(self, title, body, parent):
        data, key = deepcopy(self.data), vault.uid()
        vault.update(data, key, vault.revision(title, body, parent))
        if self.commit(data):
            self.show_page(key)

    def move(self):
        if not self.leave():
            return
        data = deepcopy(self.data)
        pages = data["pages"]
        excluded = vault.subtree(pages, self.current)
        options = {"": "Root", **{k: p["title"] for k, p in pages.items() if k not in excluded}}
        parent = choose(self, "Move beneath", options)
        if parent is not None:
            page = pages[self.current]
            vault.update(data, self.current, vault.revision(page["title"], page["body"], parent, page["tags"]))
            if self.commit(data):
                self.show_page(self.current)

    def delete(self):
        if not self.leave():
            return
        data = deepcopy(self.data)
        keys = vault.subtree(data["pages"], self.current)
        if message(self, f"Delete this entire subtree ({len(keys)} pages) including revisions? "
                   "Files remain in the library.", B.Yes | B.Cancel) == B.Yes:
            for key in keys:
                del data["pages"][key]
            for file in data["files"].values():
                file["pages"] = [k for k in file["pages"] if k not in keys]
            if self.commit(data):
                self.show_page(next(iter(data["pages"]), ""))

    def history(self):
        if not self.leave():
            return
        data = deepcopy(self.data)
        history = data["pages"][self.current]["history"]
        i = choose(self, "Revisions", {i: f"{r['saved']}  {r['title']}" for i, r in enumerate(history)})
        if i is None:
            return
        rev = history[i]
        dialog = QDialog(self)
        dialog.resize(680, 500)
        dialog.setWindowTitle("Inspect revision")
        layout = QVBoxLayout(dialog)
        preview = QPlainTextEdit()
        preview.setReadOnly(True)
        preview.setPlainText(f"{rev['title']}\nTags: {', '.join(rev['tags'])}\nParent: {rev['parent']}\n\n{rev['body']}")
        layout.addWidget(preview)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        buttons.addButton("Restore as new revision", QDialogButtonBox.ButtonRole.AcceptRole)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        if dialog.exec():
            parent = rev["parent"]
            if parent and (parent not in data["pages"] or parent in vault.subtree(data["pages"], self.current)):
                if message(self, "Former parent unavailable. Restore at root?", B.Yes | B.Cancel) != B.Yes:
                    return
                parent = ""
            vault.update(data, self.current, vault.revision(rev["title"], rev["body"], parent, rev["tags"]))
            if self.commit(data):
                self.show_page(self.current)

    def retention(self):
        if not self.leave():
            return
        data = deepcopy(self.data)
        limit, ok = QInputDialog.getInt(self, "Revision limit per page",
            "0 = unlimited (uses more storage). Finite limits discard oldest revisions.",
            data["limit"], 0, 1000000)
        if ok and limit != data["limit"]:
            if limit and (not data["limit"] or limit < data["limit"]):
                if message(self, "Permanently prune older revisions now?", B.Yes | B.Cancel) != B.Yes:
                    return
                for p in data["pages"].values():
                    del p["history"][limit:]
            data["limit"] = limit
            self.commit(data)
            self.show_page(self.current)

    def link(self):
        pages = self.data["pages"]
        key = choose(self, "Link page", {k: p["title"] for k, p in pages.items()})
        if key:
            label = self.editor.selected() or pages[key]["title"]
            self.editor.insert(f"[{escape_label(label)}](wiki:{key})")

    def image(self):
        files = self.data["files"]
        key = choose(self, "Choose uploaded image", {k: f["name"] for k, f in files.items()
                                                     if Path(f["name"]).suffix.lower() in vault.IMAGES})
        if key:
            self.editor.insert(f"![{escape_label(files[key]['name'])}](asset:{key})")

    def infobox(self):
        images = {k: f["name"] for k, f in self.data["files"].items()
                  if Path(f["name"]).suffix.lower() in vault.IMAGES}
        dialog = _InfoboxDialog(self, images)
        if not dialog.exec():
            dialog.deleteLater()
            return
        side, key = dialog.side.currentText(), dialog.image.currentData()
        image = (images[key], key) if key else None
        facts = [(key.strip(), value.strip()) for key, _, value in
                 (line.partition(":") for line in dialog.facts.toPlainText().splitlines()) if key.strip()]
        dialog.deleteLater()
        if not image and not facts:
            message(self, "Choose an image or enter at least one fact.")
            return
        self.editor.insert("\n\n" + infobox_markdown(side, image, facts) + "\n\n")

    def clear_search(self):
        self.scope.setCurrentIndex(0)
        self.query.clear()
        self.filters.clearSelection()
        self.results.clear()
        self.tabs.setCurrentIndex(0)

    def result(self, widget, kind, key, title, snippet=""):
        item = QListWidgetItem(f"{kind}: {title} [{key[:6]}]" + (f"\n{snippet}" if snippet else ""), widget)
        item.setData(ROLE, (kind, key))

    def result_open(self, item):
        if item.data(ROLE):
            kind, key = item.data(ROLE)
            if kind in ("Page", "Related"):
                self.navigate(key)
            else:
                self.library(key)

    def search(self):
        tags = {i.text() for i in self.filters.selectedItems()}
        query, scope = self.query.text(), self.scope.currentData()
        hits = run(self, "Searching", lambda: list(documents.search(self.data, self.texts, query, tags, scope)))
        self.results.clear()
        if hits is not None:
            for hit in hits:
                self.result(self.results, *hit)
            self.tabs.setTabText(1, f"Matches ({len(hits)})")
            self.tabs.setCurrentIndex(1)

    def rebuild(self):
        self.texts = {}
        self.results.clear()
        if self.data["index"]:
            result = run(self, "Indexing documents", lambda: documents.build_index(self.data["files"]))
            if result:
                self.texts, errors = result
                if errors:
                    message(self, "No readable text or extraction limit reached:\n" + "\n".join(errors))

    def indexing(self):
        action = "Disable" if self.data["index"] else "Enable"
        if message(self, f"{action} in-memory indexing of PDF, DOCX, TXT and Markdown files? "
                   "No text is sent to an external provider.", B.Yes | B.Cancel) == B.Yes:
            if self.commit(dict(self.data, index=not self.data["index"])):
                self.rebuild()

    def import_md(self):
        if self.leave():
            name = QFileDialog.getOpenFileName(self, "Import Markdown", "", "Markdown (*.md)")[0]
            if name:
                path = Path(name)
                body = run(self, "Reading Markdown", lambda: vault.read(path, vault.FILE_MAX).decode("utf-8-sig"))
                if body is not None:
                    self.add_page(path.stem, body, "")

    def dragEnterEvent(self, event):
        if self.path and event.mimeData().hasUrls() and all(u.isLocalFile() for u in event.mimeData().urls()):
            event.acceptProposedAction()

    def dropEvent(self, event):
        names = [u.toLocalFile() for u in event.mimeData().urls() if u.isLocalFile()]
        if names and self.path:
            event.setDropAction(Qt.DropAction.CopyAction)
            event.accept()
            self.upload(bool(self.current), names)

    def upload(self, attach=True, names=None):
        if not self.leave():
            return
        if not names:
            names = QFileDialog.getOpenFileNames(self, "Add files (25 MiB each)")[0]
        if not names:
            return

        def collect():
            data = deepcopy(self.data)
            total = sum(len(f["blob"]) for f in data["files"].values())
            for name in names:
                path = Path(name)
                vault.require(path.is_file() and vault.valid_name(path.name), "Select ordinary files only.")
                raw = vault.read(path, vault.FILE_MAX)
                total += len(raw)
                vault.require(total < vault.MAX, "Files exceed wiki capacity (128 MiB).")
                data["files"][vault.uid()] = dict(name=path.name, blob=raw,
                                                  pages=[self.current] if attach else [])
            return data

        data = run(self, "Adding files", collect)
        if data and self.commit(data):
            self.show_page(self.current)
            self.rebuild()

    def library(self, key=None):
        files = self.data["files"]
        key = key or choose(self, "Research library", {k: f"{v['name']} [{k[:6]}]" for k, v in files.items()})
        if not key:
            return
        file = files[key]
        options = {"save": "Save a copy"}
        if self.current and self.current not in file["pages"]:
            options["attach"] = "Attach to current page"
        if key in self.texts:
            options["view"] = "Open extracted text"
        action = choose(self, file["name"], options)
        if action == "save":
            path = target(self, "Save file - only open trusted copies", "Files (*)", file["name"])
            if path:
                run(self, "Copying file", lambda: vault.write(path, file["blob"]))
        elif action == "attach" and self.leave():
            data = deepcopy(self.data)
            data["files"][key]["pages"].append(self.current)
            if self.commit(data):
                self.show_page(self.current)
        elif action == "view":
            dialog = QDialog(self)
            dialog.setWindowTitle(file["name"])
            dialog.resize(650, 520)
            text = QPlainTextEdit()
            text.setReadOnly(True)
            text.setPlainText(self.texts[key])
            QVBoxLayout(dialog).addWidget(text)
            dialog.exec()

    def insert_assistance(self, text):
        if self.view_button.isChecked():
            self.first_edit = False
            self.set_editing(True)
            self.editor.tabs.setCurrentIndex(Editor.MARKDOWN)
            self.editor.raw.moveCursor(QTextCursor.MoveOperation.End)
            if self.editor.source():
                text = "\n\n" + text
        self.editor.insert(text)

    def research(self):
        files = {k: {"name": f["name"], "text": self.texts.get(k, "")}
                 for k, f in self.data["files"].items()}
        result = services.research(self, self.data["records"], files)
        if result:
            records, citation = result
            if records != self.data["records"] and not self.commit(dict(self.data, records=records)):
                return
            if citation:
                if self.current:
                    self.insert_assistance(citation)
                else:
                    message(self, "Create a page before inserting research notes or citations.")

    def ai(self):
        sources = {f"Page: {p['title']} [{k}]": p["body"] for k, p in self.data["pages"].items()}
        sources.update({f"File: {self.data['files'][k]['name']} [{k}]": text for k, text in self.texts.items()})
        selection = (self.viewer.textCursor().selectedText().replace("\u2029", "\n")
                     if self.view_button.isChecked() else self.editor.selected())
        draft = services.ai(self, selection, sources)
        if draft:
            self.insert_assistance(draft)

    def sync(self):
        if not self.leave():
            return
        self.sync_state = "Syncing..."
        self.status()
        result = drive.sync(self, self.data, partial(vault.pack, password=self.password),
                            partial(vault.unpack, password=self.password))
        if result:
            data, status = result
            if self.commit(data, synced=True):
                self.sync_state = status
                self.show_page(self.current if self.current in data["pages"] else next(iter(data["pages"]), ""))
                self.rebuild()
            else:
                self.sync_state = "Sync error saving locally - retry"
        else:
            self.sync_state = "Sync cancelled, conflict or error - retry"
        self.status()

    def disconnect(self):
        drive.disconnect(self)
        self.sync_state = "Local only - pending" if self.data["pending"] else "Local only"
        self.status()


def escape_label(label):
    return re.sub(r"([\\\[\]])", r"\\\1", label)


if __name__ == "__main__":
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    app.setApplicationName("Personal wiki")
    window = Wiki()
    window.show()
    sys.exit(app.exec())
