"""Desktop entry point."""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import date, datetime
import difflib
from functools import partial
import html
from importlib.util import find_spec
from pathlib import Path
import re
import sys

from PyQt6.QtCore import QBuffer, QEvent, QIODevice, QRect, QSettings, QSize, Qt, QTimer, QUrl
from PyQt6.QtGui import QAction, QColor, QPainter, QPalette, QTextCursor
from PyQt6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QHBoxLayout,
    QInputDialog, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMainWindow,
    QMenu, QMessageBox, QPlainTextEdit, QProgressBar, QPushButton, QSizePolicy, QSplitter,
    QTabWidget, QTextEdit, QToolButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget,
)

import appearance
import askwiki
import board
import canvas
import citations
import documents
import drive
from editor import Editor, Viewer, export_pdf, infobox_markdown, plain_text, split_fact
import exporter
import graph
from navigation import PageTree, QuickOpen
import obsidian
import services
import spelling
import suggest
import vault

ROLE = Qt.ItemDataRole.UserRole
B = QMessageBox.StandardButton
WIKI = "Wiki (*.wiki)"
BACKUP = "Portable backup (*.zip)"
PDF = "PDF document (*.pdf)"
SUFFIXES = {WIKI: ".wiki", BACKUP: ".zip", PDF: ".pdf"}
LINK = vault.LINK
TEXT_POINTS = 11  # Page text; Qt's default of 9 pt is small for reading.
PAGE_WIDTH, CANVAS_WIDTH, CONTENTS_WIDTH = 760, 900, 200


class TagChips(QWidget):
    """A page's tags as small rounded labels that wrap onto more lines."""

    def __init__(self):
        super().__init__()
        self.tags = []
        policy = self.sizePolicy()
        policy.setHeightForWidth(True)
        self.setSizePolicy(policy)

    def set_tags(self, tags):
        self.tags = tags
        self.setVisible(bool(tags))
        self.updateGeometry()
        self.update()

    def _chips(self, width):
        metrics = self.fontMetrics()
        x, y, height = 0, 0, metrics.height() + 6
        for tag in self.tags:
            size = min(width, metrics.horizontalAdvance(tag) + 20)
            if x and x + size > width:
                x, y = 0, y + height + 6
            yield QRect(x, y, size, height), tag
            x += size + 6

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, width):
        return max((rect.bottom() + 1 for rect, _ in self._chips(width)), default=0)

    def sizeHint(self):
        return QSize(100, self.heightForWidth(max(self.width(), 100)))

    def minimumSizeHint(self):
        return QSize(40, self.fontMetrics().height() + 6)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        for rect, tag in self._chips(self.width()):
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(self.palette().button())
            painter.drawRoundedRect(rect, rect.height() / 2, rect.height() / 2)
            painter.setPen(self.palette().buttonText().color())
            painter.drawText(rect, Qt.AlignmentFlag.AlignCenter,
                             painter.fontMetrics().elidedText(tag, Qt.TextElideMode.ElideRight, rect.width() - 16))
        painter.end()


def fill_template(body, title):
    return body.replace("{{title}}", title).replace("{{date}}", date.today().isoformat())


class _CitationDialog(QDialog):
    """Pick one or more library records to cite."""

    def __init__(self, parent, records):
        super().__init__(parent)
        self.setWindowTitle("Insert citation")
        self.resize(620, 420)
        layout = QVBoxLayout(self)
        search = QLineEdit(placeholderText="Filter by author, title or year")
        layout.addWidget(search)
        self.listing = QListWidget()
        self.listing.setSelectionMode(QListWidget.SelectionMode.ExtendedSelection)
        layout.addWidget(self.listing)
        entries = sorted((record.get("authors", "").casefold(), record.get("year", ""), rid, record)
                         for rid, record in records.items())
        for *_, rid, record in entries:
            label = (f"{record.get('authors') or 'Unknown author'} ({record.get('year') or 'n.d.'}). "
                     f"{record.get('title') or 'Untitled'}")
            item = QListWidgetItem(label, self.listing)
            item.setData(ROLE, rid)
            item.setToolTip(label)
        self.listing.setCurrentRow(0)

        def filter_rows(text):
            words = text.casefold().split()
            for row in range(self.listing.count()):
                item = self.listing.item(row)
                item.setHidden(not all(word in item.text().casefold() for word in words))

        search.textChanged.connect(filter_rows)
        self.listing.itemDoubleClicked.connect(self.accept)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("Cite")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def chosen(self):
        return [item.data(ROLE) for item in self.listing.selectedItems() if not item.isHidden()]


class _InfoboxDialog(QDialog):
    def __init__(self, parent, images, box=None):
        super().__init__(parent)
        self.setWindowTitle("Edit infobox" if box else "Insert infobox")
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
        layout.addWidget(QLabel("Sentence below the image (optional):"))
        self.sentence = QLineEdit()
        layout.addWidget(self.sentence)
        layout.addWidget(QLabel("Facts (optional), one \"Key: Value\" pair per line:"))
        self.facts = QPlainTextEdit()
        self.facts.setPlaceholderText("Capital: Paris\nPopulation: 2.1M")
        layout.addWidget(self.facts)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        if box:
            side, image, sentence, facts = box
            self.side.setCurrentText(side)
            if image:
                if image[1] not in images:
                    self.image.addItem(image[0], image[1])  # Keep a picture that is missing from the library.
                self.image.setCurrentIndex(self.image.findData(image[1]))
            self.sentence.setText(sentence)
            self.sentence.setCursorPosition(0)
            self.facts.setPlainText(facts)

    def values(self):
        return (self.side.currentText(), self.image.currentData(), self.sentence.text(),
                self.facts.toPlainText())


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
        if not path.suffix and pattern in SUFFIXES:
            path = path.with_suffix(SUFFIXES[pattern])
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


def diff_html(old, new, dark):
    """Line-by-line comparison; removed lines are red and added lines green."""
    colours = {"- ": "#5a2a30" if dark else "#fddede", "+ ": "#1f4a31" if dark else "#d9f4e2"}
    rows = []
    for line in difflib.ndiff(old.splitlines(), new.splitlines()):
        mark, text = line[:2], html.escape(line[2:]) or "&nbsp;"
        if mark != "? ":
            fill = f" background-color:{colours[mark]};" if mark in colours else ""
            rows.append(f'<p style="margin:0; white-space:pre-wrap;{fill}">{text}</p>')
    return "".join(rows)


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
        self.session = None  # Device settings for reopening; set when the app starts, not in tests.
        self.back_pages, self.ahead_pages = [], []
        self.ask_dialog = None
        self.autosave_timer = QTimer(self)
        self.autosave_timer.setSingleShot(True)
        self.autosave_timer.setInterval(10000)
        self.autosave_timer.timeout.connect(self.autosave)
        self.draft_timer = QTimer(self)
        self.draft_timer.setSingleShot(True)
        self.draft_timer.setInterval(3000)
        self.draft_timer.timeout.connect(self.save_draft)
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
        self.side = QWidget()
        nav = QVBoxLayout(self.side)
        search_row = QHBoxLayout()
        self.query = QLineEdit(placeholderText="Search text, then press Enter")
        self.query.setClearButtonEnabled(True)
        self.query.returnPressed.connect(self.search)
        search_row.addWidget(self.query)
        self.filters_button = QPushButton("Filters")
        self.filters_button.setCheckable(True)
        self.filters_button.setToolTip("Show branch and tag filters")
        search_row.addWidget(self.filters_button)
        nav.addLayout(search_row)
        self.filter_panel = QWidget()
        self.filter_panel.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)
        filtering = QVBoxLayout(self.filter_panel)
        filtering.setContentsMargins(0, 0, 0, 0)
        self.scope = QComboBox()
        filtering.addWidget(self.scope)
        self.filters = QListWidget()
        self.filters.setObjectName("tagFilters")
        self.filters.setSelectionMode(QListWidget.SelectionMode.MultiSelection)
        self.filters.setMaximumHeight(95)
        filtering.addWidget(QLabel("Require all selected tags"))
        filtering.addWidget(self.filters)
        row = QHBoxLayout()
        for name, slot in (("Search", self.search), ("Clear", self.clear_search)):
            button = QPushButton(name)
            button.clicked.connect(slot)
            row.addWidget(button)
        filtering.addLayout(row)
        self.filter_panel.hide()
        self.filters_button.toggled.connect(self.filter_panel.setVisible)
        # The count shows that a search is being narrowed while the panel is closed.
        self.filters.itemSelectionChanged.connect(self.count_filters)
        self.scope.currentIndexChanged.connect(self.count_filters)
        nav.addWidget(self.filter_panel)
        self.tabs = QTabWidget()
        self.tree = PageTree()
        self.tree.moved.connect(self.move_page)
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
        self.split.addWidget(self.side)
        self.panel = QWidget()
        page = QVBoxLayout(self.panel)
        modes = QHBoxLayout()
        self.side_button = QToolButton()
        self.side_button.clicked.connect(self.toggle_side)
        modes.addWidget(self.side_button)
        self.nav_buttons = {}
        for name, text in (("Back", "‹"), ("Forward", "›")):
            button = self.nav_buttons[name] = QToolButton()
            button.setText(text)
            button.setAccessibleName(name)
            button.setToolTip(f"{name} (Alt+{'Left' if name == 'Back' else 'Right'})")
            button.clicked.connect(partial(self.go, -1 if name == "Back" else 1))
            modes.addWidget(button)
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
        self.tags = QLineEdit(placeholderText="Tags, separated by commas")
        for field in (self.title, self.tags):
            field.textEdited.connect(self.modified)
        self.chips = TagChips()
        self.heading = QLabel()  # The title when reading; unlike the title field, it wraps.
        self.heading.setTextFormat(Qt.TextFormat.PlainText)
        self.heading.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.heading.setWordWrap(True)
        self.heading.setMinimumWidth(1)
        self.heading.setStyleSheet("font-size:30px;font-weight:600")
        self.title.setStyleSheet("font-size:22px;font-weight:600")
        self.editor = Editor()
        self.editor.tabs.setTabVisible(2, False)
        self.viewer = Viewer()
        for surface in (self.viewer, self.editor.visual, self.editor.raw):
            font = surface.font()
            font.setPointSizeF(TEXT_POINTS)
            surface.setFont(font)
            surface.extendMenu.connect(self.page_menu)
            surface.zoomRequested.connect(self.zoom)
        self.viewer.follow.connect(self.navigate)
        self.viewer.preview = self.page_preview
        self.editor.imagesPasted.connect(self.insert_images)
        self.editor.changed.connect(self.modified)
        self.editor.follow.connect(self.navigate)
        self.editor.pickLink.connect(self.link)
        self.editor.pickImage.connect(self.image)
        self.editor.pickInfobox.connect(self.infobox)
        self.editor.pickCitation.connect(self.insert_citation)
        self.toc = QTreeWidget()
        self.toc.setObjectName("tableOfContents")
        self.toc.setHeaderHidden(True)
        self.toc.setWordWrap(True)
        self.toc.setIndentation(14)
        self.toc.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.toc.itemClicked.connect(self.toc_jump)
        self.contents = QWidget()
        self.contents.setFixedWidth(CONTENTS_WIDTH)
        side_column = QVBoxLayout(self.contents)
        side_column.setContentsMargins(0, 0, 0, 0)
        label = QLabel("Contents")
        label.setStyleSheet("font-weight:600")
        side_column.addWidget(label)
        side_column.addWidget(self.toc)
        self.toc.hide()
        self.contents.hide()
        # The page itself: heading, tags, then the text with its contents beside it.
        self.sheet = QWidget()
        self.sheet.setObjectName("sheet")
        self.sheet.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.sheet.installEventFilter(self)
        sheet = QVBoxLayout(self.sheet)
        for widget in (self.heading, self.title, self.tags, self.chips):
            sheet.addWidget(widget)
        body = QHBoxLayout()
        body.setSpacing(16)
        body.addWidget(self.viewer, 1)
        body.addWidget(self.editor, 1)
        body.addWidget(self.contents)
        sheet.addLayout(body, 1)
        self.column = QWidget()
        column = QVBoxLayout(self.column)
        column.setContentsMargins(0, 0, 0, 0)
        column.addWidget(self.sheet, 1)
        self.related = QListWidget()
        self.related.itemActivated.connect(self.result_open)
        self.linked = QWidget()  # Hidden when nothing links to or from the page.
        linked = QVBoxLayout(self.linked)
        linked.setContentsMargins(0, 0, 0, 0)
        linked.addWidget(QLabel("Linked pages and files"))
        linked.addWidget(self.related)
        column.addWidget(self.linked)
        centred = QHBoxLayout()
        centred.addStretch(1)
        centred.addWidget(self.column, 1000)  # Takes the width up to its limit; the rest is split evenly.
        centred.addStretch(1)
        page.addLayout(centred, 1)
        self.split.addWidget(self.panel)
        self.split.setSizes([285, 875])
        self.split.setCollapsible(0, False)  # The button hides it, so it cannot be dragged out of sight.
        self.split.setCollapsible(1, False)
        self.show_side(appearance.preferences().value("sidebar", True, type=bool))
        self.actions_by_name["Reopen last wiki"].setChecked(True)
        available = find_spec("spellchecker") is not None
        checking = available and spelling.preferences().value("enabled", True, type=bool)
        spell_action = self.actions_by_name["Spell check"]
        spell_action.setChecked(checking)
        if not available:
            spell_action.setText("Spell check (install pyspellchecker)")
        self.editor.set_spelling(checking)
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
                ("Reopen last wiki", self.toggle_reopen, ""),
                ("Export as Markdown", self.export_markdown, ""),
            ],
            "&Page": [
                ("New page", self.add, "Ctrl+N"),
                ("New child", partial(self.add, True), "Ctrl+Alt+N"),
                ("New from template", self.new_from_template, ""),
                ("Today's note", self.daily_note, "Ctrl+Alt+T"),
                ("New canvas", self.new_canvas, ""),
                ("New child canvas", partial(self.new_canvas, True), ""),
                ("Canvas", self.edit_canvas, "Ctrl+Shift+D"),
                ("Save", self.save, "Ctrl+S"),
                ("Move", self.move, ""),
                ("Revisions", self.history, "Ctrl+H"),
                ("Delete subtree", self.delete, ""),
                ("Recycle bin", self.recycle_bin, ""),
                ("Export page as PDF", self.export_pdf, ""),
                ("Find", self.find, "Ctrl+F"),
                ("Quick open", self.quick_open, "Ctrl+P"),
                ("Back", partial(self.go, -1), "Alt+Left"),
                ("Forward", partial(self.go, 1), "Alt+Right"),
                ("Focus tree", self.focus_tree, "Ctrl+L"),
            ],
            "&Library": [
                ("Attach files", self.upload, "Ctrl+Shift+A"),
                ("Add to library", partial(self.upload, False), ""),
                ("Browse files", self.library, ""),
                ("Import Markdown", self.import_md, ""),
                ("Import Obsidian vault", self.import_obsidian, ""),
                ("Text indexing", self.indexing, ""),
                ("Rebuild search", self.rebuild, ""),
                ("Research", self.research, ""),
                ("Insert citation", self.insert_citation, ""),
                ("Ask your wiki", self.ask_wiki, ""),
                ("AI chat", self.ai, "Ctrl+Shift+J"),
                ("Suggest edits", self.suggest_edits, "Ctrl+Shift+E"),
            ],
            "&Sync": [
                ("Sync / retry", self.sync, ""),
                ("Disconnect Drive", self.disconnect, ""),
            ],
            "&View": [
                ("Graph view", self.graph_view, "Ctrl+G"),
                ("Side bar", self.toggle_side, "Ctrl+\\"),
                ("Spell check", self.toggle_spelling, ""),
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
                if name in ("Autosave", "Text indexing", "Encryption", "Side bar", "Reopen last wiki",
                            "Spell check"):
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
        # Only the everyday tools; every command is also in the menus.
        for key in ("New page", "Save", "Attach files", "Graph view", "AI chat"):
            toolbar.addAction(self.actions_by_name[key])

    def show_side(self, visible=True):
        """Show or hide the side bar with search, the page tree and tags."""
        self.side.setVisible(visible)
        self.side_button.setText("«" if visible else "»")
        self.side_button.setToolTip(f"{'Hide' if visible else 'Show'} side bar (Ctrl+\\)")
        self.side_button.setAccessibleName(self.side_button.toolTip())
        self.actions_by_name["Side bar"].setChecked(visible)

    def toggle_side(self):
        visible = self.side.isHidden()
        self.show_side(visible)
        appearance.preferences().setValue("sidebar", visible)

    def find(self):
        self.show_side()  # For this search only; the remembered choice stays.
        self.query.setFocus()

    def focus_tree(self):
        self.show_side()
        self.tree.setFocus()

    def count_filters(self):
        count = len(self.filters.selectedItems()) + bool(self.scope.currentData())
        self.filters_button.setText(f"Filters ({count})" if count else "Filters")

    def toggle_spelling(self):
        enabled = self.actions_by_name["Spell check"].isChecked()
        spelling.preferences().setValue("enabled", enabled)
        self.editor.set_spelling(enabled)

    def toggle_reopen(self):
        if self.session:
            self.session.setValue("reopen", self.actions_by_name["Reopen last wiki"].isChecked())

    def reopen_last(self, session):
        """At startup, open the wiki used last time unless that was turned off."""
        self.session = session
        enabled = session.value("reopen", True, type=bool)
        self.actions_by_name["Reopen last wiki"].setChecked(enabled)
        path = session.value("last", "", type=str)
        if enabled and path and Path(path).is_file():
            self.open_path(Path(path))

    def go(self, step):
        """Back (-1) or forward (1) through the pages visited."""
        source, other = ((self.back_pages, self.ahead_pages) if step < 0
                         else (self.ahead_pages, self.back_pages))
        while source and (source[-1] not in self.data["pages"] or source[-1] == self.current):
            source.pop()  # Deleted since it was visited.
        if source and self.leave():
            key, previous = source.pop(), self.current
            if previous:
                other.append(previous)
            self.show_page(key, remember=False)
        self.update_nav()

    def update_nav(self):
        for name, pages in (("Back", self.back_pages), ("Forward", self.ahead_pages)):
            enabled = any(key in self.data["pages"] and key != self.current for key in pages)
            self.actions_by_name[name].setEnabled(enabled)
            self.nav_buttons[name].setEnabled(enabled)

    def quick_open(self):
        if not self.path:
            return
        pages = self.data["pages"]

        def above(key):
            titles, parent = [], pages[key]["parent"]
            while parent:
                titles.append(pages[parent]["title"])
                parent = pages[parent]["parent"]
            return " / ".join(reversed(titles))

        dialog = QuickOpen(self, {key: (page["title"], above(key)) for key, page in pages.items()})
        if dialog.exec() and dialog.chosen():
            self.navigate(dialog.chosen())
        dialog.deleteLater()

    def move_page(self, key, parent):
        """Move a page dragged in the page list beneath a new parent."""
        pages = self.data["pages"]
        if key not in pages or (parent and parent not in pages) or pages[key]["parent"] == parent:
            return
        moving = vault.subtree(pages, key)
        if parent in moving:
            message(self, "A page cannot be moved inside itself.")
            return
        destination = pages[parent]["title"] if parent else "the top level"
        below = f" and its {len(moving) - 1} subpage(s)" if len(moving) > 1 else ""
        confirmed = message(self, f"Move “{pages[key]['title']}”{below} to {destination}?", B.Yes | B.Cancel)
        if confirmed != B.Yes or not self.leave():
            if self.current:
                self.tree.setCurrentItem(self.nodes[self.current])  # Dragging had highlighted the other page.
            return
        data = deepcopy(self.data)
        page = data["pages"][key]
        vault.update(data, key, vault.revision(page["title"], page["body"], parent, page["tags"]))
        if self.commit(data):
            self.show_page(self.current)

    def canvas_png(self, block):
        try:
            records = canvas.load(block)
        except ValueError:
            return None
        if records is None:
            return None
        paper = QPalette()
        for role, color in ((QPalette.ColorRole.Base, "white"), (QPalette.ColorRole.Text, "black"),
                            (QPalette.ColorRole.Highlight, "#235fc0")):
            paper.setColor(role, QColor(color))
        image = board.render(records, paper)
        buffer = QBuffer()
        buffer.open(QIODevice.OpenModeFlag.WriteOnly)
        image.save(buffer, "PNG")
        return bytes(buffer.data())

    def export_markdown(self):
        if not self.path or not self.leave():
            return
        if self.password and message(self, "The exported files will not be encrypted. Continue?",
                                     B.Yes | B.Cancel) != B.Yes:
            return
        parent = QFileDialog.getExistingDirectory(self, "Choose a folder to export into")
        if not parent:
            return
        files = exporter.build(self.data, self.canvas_png)
        folder = run(self, "Exporting", lambda: exporter.write(Path(parent), self.data["name"], files))
        if folder:
            pages = len(self.data["pages"])
            message(self, f"Exported {pages} page(s) and {len(self.data['files'])} file(s) to:\n{folder}\n\n"
                          "Revisions and the recycle bin are not included.")

    def insert_citation(self):
        if not self.current:
            return
        records = self.data["records"]
        if not records:
            message(self, "Your library is empty. Add references in Library > Research, or import BibTeX there.")
            return
        dialog = _CitationDialog(self, records)
        chosen = dialog.chosen() if dialog.exec() else []
        dialog.deleteLater()
        if not chosen:
            return
        if self.view_button.isChecked():
            self.first_edit = False
            self.set_editing(True)
            self.editor.tabs.setCurrentIndex(Editor.MARKDOWN)
            self.editor.raw.moveCursor(QTextCursor.MoveOperation.End)
        self.editor.insert_marker("".join(f"{{{{cite:{citations.cite_key(rid, records[rid])}}}}}"
                                          for rid in chosen))

    def documents_to_ask(self):
        pages = [dict(id=key, title=page["title"], tags=page["tags"], text=canvas.searchable(page["body"]),
                      page=True) for key, page in self.data["pages"].items() if page["body"].strip()]
        files = [dict(id=key, title=self.data["files"][key]["name"], tags=[], text=text, page=False)
                 for key, text in self.texts.items() if text.strip() and key in self.data["files"]]
        return pages + files

    def ask_wiki(self):
        if not self.path:
            return
        if self.ask_dialog is None:
            self.ask_dialog = askwiki.AskWiki(self, self.documents_to_ask())
            self.ask_dialog.follow.connect(self.navigate)
            self.ask_dialog.keep.connect(self.keep_answer)
        else:
            self.ask_dialog.set_documents(self.documents_to_ask())
        self.ask_dialog.show()
        self.ask_dialog.raise_()
        self.ask_dialog.activateWindow()

    def close_ask(self):
        if self.ask_dialog is not None:
            self.ask_dialog.reject()
            self.ask_dialog.deleteLater()
            self.ask_dialog = None

    def keep_answer(self, question, answer):
        if self.leave():
            title = " ".join(question.split())[:80] or "Answer"
            note = "**AI answer — claims unverified.**"
            self.add_page(title, f"{note}\n\n{answer}", "")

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
            self.drop_draft()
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
        # Not restarted on each keystroke, so continuous typing is still captured.
        if not self.draft_timer.isActive():
            self.draft_timer.start()
        self.status()

    def save_draft(self):
        if not (self.path and self.current and self.dirty):
            return
        draft = dict(wiki=self.data["id"], page=self.current, title=self.title.text(), tags=self.tags.text(),
                     body=self.editor.source())
        try:
            vault.write_draft(self.path, draft, self.password)
        except OSError:
            self.statusBar().showMessage("Could not write the recovery draft. Save soon.")

    def drop_draft(self):
        self.draft_timer.stop()
        if self.path:
            try:
                vault.draft_path(self.path).unlink(missing_ok=True)
            except OSError:
                self.statusBar().showMessage("Could not remove the old recovery draft.")

    def offer_draft(self):
        """Restore edits left behind when the app closed unexpectedly."""
        try:
            draft = vault.read_draft(self.path, self.password)
        except (OSError, ValueError) as exc:
            message(self, f"{exc}\nIt was left at {vault.draft_path(self.path)}")
            return
        if not draft or draft["wiki"] != self.data["id"]:
            return
        page = self.data["pages"].get(draft["page"])
        saved = page and (page["title"], ", ".join(page["tags"]), page["body"])
        if saved == (draft["title"], draft["tags"], draft["body"]) or message(
                self, f"Unsaved edits to “{draft['title']}” were found. Restore them?",
                B.Yes | B.Discard) == B.Discard:
            self.drop_draft()
            return
        if page:
            self.show_page(draft["page"])
        else:
            self.add_page(draft["title"].strip() or "Recovered page", "", "")
        self.title.setText(draft["title"])
        self.tags.setText(draft["tags"])
        self.editor.load(draft["body"], self.editor.images.data)
        self.first_edit = False  # Stay in Markdown; no conversion prompt for recovered text.
        self.set_editing(True)
        self.modified()
        self.save_draft()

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
        self.close_ask()
        self.actions_by_name["Autosave"].setChecked(False)
        self.path, self.data = path, data
        self.password, self.previous = password, token
        self.sync_state = "Pending local changes" if data["pending"] else "Remote status not checked"
        self.welcome.hide()
        self.split.show()
        self.clear_search()
        self.refresh()
        self.show_page(next(iter(data["pages"]), ""))
        self.back_pages, self.ahead_pages = [], []
        self.update_nav()
        if self.session:
            self.session.setValue("last", str(path.resolve()))
        self.rebuild()
        self.offer_draft()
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
        if name:
            self.open_path(Path(name), importing)

    def open_path(self, path, importing=False):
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

    def new_canvas(self, child=False):
        if self.leave():
            title, ok = QInputDialog.getText(self, "New canvas", "Title")
            if ok:
                previous = self.current
                self.add_page(title, canvas.dumps([]), previous if child else "")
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
        titles = {k: p["title"] for k, p in self.data["pages"].items() if k != self.current}
        dialog = board.CanvasDialog(self, records, self.title.text(), titles)
        accepted = dialog.exec()
        if accepted and dialog.records() != dialog.original:
            self.editor.replace_source(canvas.put(source, dialog.records()))
            self.canvas_button.show()
            if self.view_button.isChecked():
                self.set_editing(False)
            self.statusBar().showMessage("Drawing applied to the page. Press Ctrl+S to save it.")
        target = dialog.open_page if accepted else ""
        dialog.deleteLater()
        if target:
            self.navigate(target)

    def zoom(self, delta):
        self.zoom_steps = min(20, max(-3, self.zoom_steps + delta)) if delta else 0
        for surface in (self.viewer, self.editor.raw, self.editor.visual):
            surface.set_zoom(self.zoom_steps)
        self.zoom_percent.setText(f"{self.viewer.page_scale:.0%}")
        self.zoom_out.setEnabled(self.zoom_steps > -3)
        self.zoom_in.setEnabled(self.zoom_steps < 20)
        self.fit_column()

    def fit_column(self):
        """Keep lines a comfortable length; canvas drawings and the contents need more room."""
        width = CANVAS_WIDTH if canvas.BLOCK.search(self.editor.source()) else PAGE_WIDTH
        width = round(width * self.viewer.page_scale) + 48  # The sheet's side padding.
        if not self.toc.isHidden():
            width += CONTENTS_WIDTH + 16
        self.column.setMaximumWidth(width)

    def set_editing(self, editing, checked=False):
        self.edit_button.setChecked(editing)
        self.view_button.setChecked(not editing)
        for field in (self.title, self.tags):
            field.setReadOnly(not editing)
            field.setFrame(editing)
        # Reading shows a plain page with a heading; editing shows boxed fields.
        self.sheet.setStyleSheet("" if editing else "#sheet { background: palette(base); border-radius: 12px; }"
                                 "#sheet QTextEdit, #sheet QTreeWidget { border: none; padding: 0; }")
        self.sheet.layout().setContentsMargins(*((0, 0, 0, 0) if editing else (24, 18, 24, 12)))
        self.title.setCursorPosition(0)
        self.title.setVisible(editing)
        self.heading.setText(self.title.text())
        self.heading.setVisible(not editing)
        self.tags.setVisible(editing)
        self.chips.set_tags([] if editing else [tag.strip() for tag in self.tags.text().split(",") if tag.strip()])
        self.editor.setVisible(editing)
        self.viewer.setVisible(not editing)
        if editing:
            if self.first_edit:
                self.first_edit = False
                self.editor.tabs.setCurrentIndex(Editor.VISUAL)
            self.editor.stack.currentWidget().setFocus()
        else:
            self.viewer.records = self.data["records"]
            self.viewer.render(self.editor.source(), self.editor.images)
            self.viewer.setFocus()
        self.refresh_toc(editing)
        self.canvas_button.setVisible(bool(canvas.BLOCK.search(self.editor.source())))
        self.fit_column()

    def refresh_toc(self, editing):
        self.toc.clear()
        if editing:
            self.toc.hide()
            self.contents.hide()
            return
        stack, count = {}, 0
        block = self.viewer.document().begin()
        while block.isValid():
            level = block.blockFormat().headingLevel()
            if level:
                count += 1
                item = QTreeWidgetItem([block.text() or "(untitled heading)"])
                item.setData(0, ROLE, block.position())
                item.setToolTip(0, item.text(0))
                stack.get(level - 1, self.toc.invisibleRootItem()).addChild(item)
                stack[level] = item
                for deeper in [l for l in stack if l > level]:
                    del stack[deeper]
            block = block.next()
        self.toc.expandAll()
        self.toc.setVisible(count > 1)
        self.show_contents()

    def show_contents(self):
        """The contents give way to the text when the page is too narrow for both."""
        self.contents.setVisible(not self.toc.isHidden() and self.sheet.width() >= 640)

    def eventFilter(self, source, event):
        if event.type() == QEvent.Type.Resize and source is self.sheet:
            self.show_contents()
        return super().eventFilter(source, event)

    def toc_jump(self, item, column=0):
        position = item.data(0, ROLE)
        self.viewer.reveal(position)
        cursor = QTextCursor(self.viewer.document())
        cursor.setPosition(position)
        self.viewer.setTextCursor(cursor)
        self.viewer.ensureCursorVisible()

    def show_page(self, key, remember=True):
        self.autosave_timer.stop()
        if self.dirty:
            self.drop_draft()  # The edits are being saved or discarded.
        self.first_edit = True
        pages = self.data["pages"]
        if remember and self.current and key and key != self.current:
            self.back_pages = [*self.back_pages, self.current][-50:]
            self.ahead_pages = []
        self.current = key
        self.panel.setEnabled(bool(key))
        for name, action in self.actions_by_name.items():
            if name in ("Save", "New child", "New child canvas", "Canvas", "Move", "Delete subtree", "Revisions",
                        "Attach files", "AI chat", "Suggest edits", "Export page as PDF", "Insert citation"):
                action.setEnabled(bool(key))
            elif name not in ("Create wiki", "Open wiki", "Import backup", "Appearance", "User guide",
                              "Reopen last wiki", "Spell check"):
                action.setEnabled(bool(self.path))
        self.update_nav()
        page = pages.get(key, vault.revision(""))
        self.title.setText(page["title"])
        self.tags.setText(", ".join(page["tags"]))
        images = {k: f["blob"] for k, f in self.data["files"].items()
                  if Path(f["name"]).suffix.lower() in vault.IMAGES}
        self.editor.set_pages({k: p["title"] for k, p in pages.items() if k != key})
        self.editor.load(page["body"], images)
        self.set_editing(False)
        self.related.clear()
        if key:
            self.tree.setCurrentItem(self.nodes[key])
            for ref in set(LINK.findall(page["body"])) - pages.keys():
                label = re.search(rf"\[([^\[\]]+)\]\(wiki:{ref}\)", page["body"])
                QListWidgetItem(f"Broken page link: {label[1] if label else ref[:6]}", self.related)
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
            title = page["title"]
            if len(title) >= 3:
                mention = re.compile(rf"(?<!\w){re.escape(title)}(?!\w)", re.IGNORECASE)
                for k, p in pages.items():
                    # Only parse pages whose source could contain the title.
                    if (k != key and key not in LINK.findall(p["body"]) and mention.search(p["body"])
                            and mention.search(plain_text(p["body"]))):
                        self.result(self.related, "Mention", k, p["title"], "Names this page without linking it")
        self.fit_related()
        self.dirty = False
        self.status()

    def tree_open(self, item, column):
        self.navigate(item.data(0, ROLE))

    def page_menu(self, menu):
        menu.addSeparator()
        menu.addAction(self.actions_by_name["AI chat"])
        edits = menu.addMenu("AI edits")
        for name, instruction in suggest.QUICK_EDITS.items():
            edits.addAction(name).triggered.connect(lambda checked=False, text=instruction: self.suggest_edits(text))
        edits.addSeparator()
        edits.addAction(self.actions_by_name["Suggest edits"])
        menu.addAction(self.actions_by_name["Research"])

    def tree_menu(self, pos):
        item = self.tree.itemAt(pos)
        key = item.data(0, ROLE) if item else ""
        menu = QMenu(self.tree)
        for name in ("New page", "New canvas"):
            menu.addAction(name)
        if item:
            for name in ("New child", "New child canvas", None, "Move", "Revisions", None, "Delete subtree"):
                if name:
                    menu.addAction(name)
                else:
                    menu.addSeparator()
        choice = menu.exec(self.tree.viewport().mapToGlobal(pos))
        if choice:
            name = choice.text()
            if name not in ("New page", "New canvas"):  # The rest act on the clicked page.
                self.navigate(key)
            if name in ("New page", "New canvas") or self.current == key:
                self.actions_by_name[name].trigger()
        if self.current:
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

    def add_page(self, title, body, parent, tags=()):
        data, key = deepcopy(self.data), vault.uid()
        vault.update(data, key, vault.revision(title, body, parent, tags))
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
        if message(self, f"Move this page and its subpages ({len(keys)} in total) to the recycle bin?",
                   B.Yes | B.Cancel) == B.Yes:
            vault.trash_pages(data, self.current)
            if self.commit(data):
                self.show_page(next(iter(data["pages"]), ""))

    def recycle_bin(self):
        if not self.leave():
            return
        trash = self.data.get("trash", {})
        if not trash:
            message(self, "The recycle bin is empty.")
            return
        dialog = QDialog(self)
        dialog.setWindowTitle("Recycle bin")
        dialog.resize(560, 380)
        layout = QVBoxLayout(dialog)
        listing = QListWidget()
        for key, entry in sorted(trash.items(), key=lambda item: item[1]["deleted"], reverse=True):
            extra = len(entry["pages"]) - 1
            subpages = f" (+{extra} subpages)" if extra else ""
            title = entry["pages"][entry["root"]]["title"]
            when = entry["deleted"].replace("T", " ")[:16]
            QListWidgetItem(f"{title}{subpages}  —  deleted {when} UTC", listing).setData(ROLE, key)
        listing.setCurrentRow(0)
        layout.addWidget(listing)
        row = QHBoxLayout()
        for code, label in enumerate(("Restore", "Delete permanently", "Empty bin"), 1):
            button = QPushButton(label)
            button.clicked.connect(lambda checked=False, value=code: dialog.done(value))
            row.addWidget(button)
        row.addStretch()
        close = QPushButton("Close")
        close.clicked.connect(dialog.reject)
        row.addWidget(close)
        layout.addLayout(row)
        action = dialog.exec()
        key = listing.currentItem().data(ROLE)
        dialog.deleteLater()
        if not action:
            return
        data = deepcopy(self.data)
        root = self.current
        if action == 1:
            root = vault.restore_pages(data, key)
        else:
            question = ("Permanently delete these pages and their history?" if action == 2 else
                        "Permanently delete everything in the recycle bin?")
            if message(self, question, B.Yes | B.Cancel) != B.Yes:
                return
            if action == 2:
                del data["trash"][key]
            if action == 3 or not data["trash"]:
                del data["trash"]
        if self.commit(data):
            self.show_page(root)

    def history(self):
        if not self.leave():
            return
        data = deepcopy(self.data)
        current = data["pages"][self.current]
        history = current["history"]
        i = choose(self, "Revisions", {i: f"{r['saved']}  {r['title']}" for i, r in enumerate(history)})
        if i is None:
            return
        rev = history[i]
        dialog = QDialog(self)
        dialog.resize(760, 560)
        dialog.setWindowTitle("Inspect revision")
        layout = QVBoxLayout(dialog)
        compare = QCheckBox("Highlight changes (red: only in this revision, green: added since)")
        preview = QTextEdit()
        preview.setReadOnly(True)

        def describe(revision):
            return f"{revision['title']}\nTags: {', '.join(revision['tags'])}\n\n{revision['body']}"

        def show(highlight):
            if highlight:
                preview.setHtml(diff_html(describe(rev), describe(current),
                                          preview.palette().base().color().lightness() < 128))
            else:
                preview.setPlainText(describe(rev))

        compare.toggled.connect(show)
        compare.setChecked(True)
        layout.addWidget(compare)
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
        box = self.editor.read_infobox()  # None inserts a new box.
        dialog = _InfoboxDialog(self, images, box)
        initial = dialog.values()
        accepted = dialog.exec()
        side, key, sentence, facts = values = dialog.values()
        alt = dialog.image.currentText()
        dialog.deleteLater()
        if not accepted or box and values == initial:
            return
        if box and box[1] and box[1][1] == key:
            alt = box[1][0]
        image = (alt, key) if key else None
        rows = [(sentence.strip(),), *map(split_fact, facts.splitlines())]
        rows = [row for row in rows if any(row)]
        if not image and not rows:
            message(self, "Choose an image, or enter a sentence or fact."
                    + (" To remove the box, use Edit table > Delete table." if box else ""))
            return
        markdown = infobox_markdown(side, image, rows)
        if box:
            self.editor.replace_infobox(markdown)
        else:
            self.editor.insert(f"\n\n{markdown}\n\n", confirm=False)  # Generated here, nothing to review.

    def clear_search(self):
        self.scope.setCurrentIndex(0)
        self.query.clear()
        self.filters.clearSelection()
        self.results.clear()
        self.tabs.setCurrentIndex(0)

    def result(self, widget, kind, key, title, snippet=""):
        code = "" if widget is self.related else f" [{key[:6]}]"
        item = QListWidgetItem(f"{kind}: {title}{code}" + (f"\n{snippet}" if snippet else ""), widget)
        item.setData(ROLE, (kind, key))

    def fit_related(self):
        """Show the linked list only as tall as needed; a short code tells same-named entries apart."""
        items = [self.related.item(i) for i in range(self.related.count())]
        names = Counter(item.text().split("\n")[0] for item in items)
        for item in items:
            name, *rest = item.text().split("\n")
            if names[name] > 1 and item.data(ROLE):
                item.setText("\n".join([f"{name} [{item.data(ROLE)[1][:6]}]", *rest]))
        self.linked.setVisible(bool(items))
        rows = sum(self.related.sizeHintForRow(i) for i in range(len(items)))
        self.related.setFixedHeight(min(110, rows + 16))

    def result_open(self, item):
        if item.data(ROLE):
            kind, key = item.data(ROLE)
            if kind in ("Page", "Related", "Mention"):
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

    def import_obsidian(self):
        if not self.leave():
            return
        folder = QFileDialog.getExistingDirectory(self, "Choose your Obsidian vault folder")
        if not folder:
            return
        data = deepcopy(self.data)
        result = run(self, "Reading Obsidian vault", lambda: obsidian.import_vault(folder, data))
        if not result:
            return
        root, summary = result
        dialog = QDialog(self)
        dialog.setWindowTitle("Import Obsidian vault")
        dialog.resize(620, 460)
        layout = QVBoxLayout(dialog)
        layout.addWidget(QLabel("Nothing has been added yet. Your Obsidian folder will not be changed."))
        report = QPlainTextEdit()
        report.setReadOnly(True)
        report.setPlainText(summary)
        layout.addWidget(report)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        buttons.addButton("Import", QDialogButtonBox.ButtonRole.AcceptRole)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        accepted = dialog.exec()
        dialog.deleteLater()
        if accepted and self.commit(data):
            self.show_page(root)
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
            over = self.childAt(event.position().toPoint())
            if (self.editor.isVisible() and over and self.editor.isAncestorOf(over)
                    and all(Path(name).suffix.lower() in vault.IMAGES for name in names)):
                self.insert_images(names)
            else:
                self.upload(bool(self.current), names)

    def insert_images(self, pictures):
        """Store pasted or dropped pictures and place them at the cursor, keeping the unsaved draft."""
        if not self.current:
            return

        def collect():
            data = deepcopy(self.data)
            total = sum(len(f["blob"]) for f in data["files"].values())
            added = []
            for number, picture in enumerate(pictures, 1):
                if isinstance(picture, str):
                    name, raw = Path(picture).name, vault.read(Path(picture), vault.FILE_MAX)
                else:
                    buffer = QBuffer()
                    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
                    vault.require(picture.save(buffer, "PNG"), "The copied picture could not be read.")
                    name, raw = f"pasted-{datetime.now():%Y%m%d-%H%M%S}-{number}.png", bytes(buffer.data())
                total += len(raw)
                vault.require(vault.valid_name(name) and len(raw) <= vault.FILE_MAX and total < vault.MAX,
                              "Picture too large, or the wiki is full.")
                key = vault.uid()
                data["files"][key] = dict(name=name, blob=raw, pages=[self.current])
                added.append(key)
            return data, added

        result = run(self, "Adding pictures", collect)
        if not result:
            return
        data, added = result
        if self.commit(data):
            self.tree.setCurrentItem(self.nodes[self.current])
            for key in added:
                self.editor.images.data[key] = self.data["files"][key]["blob"]
            self.editor.insert("\n\n".join(
                f"![{escape_label(self.data['files'][key]['name'])}](asset:{key})" for key in added), confirm=False)

    def new_from_template(self):
        if not self.leave():
            return
        pages = self.data["pages"]
        templates = {k: p["title"] for k, p in pages.items() if "template" in p["tags"]}
        if not templates:
            message(self, "Tag a page “template” to use it as a template.")
            return
        key = choose(self, "Template", templates)
        if key:
            title, ok = QInputDialog.getText(self, "New page from template", "Title")
            if ok:
                self.add_page(title, fill_template(pages[key]["body"], title), "",
                              [t for t in pages[key]["tags"] if t != "template"])

    def daily_note(self):
        """Open today's note beneath Journal, creating it if needed."""
        if not self.leave():
            return
        today = date.today().isoformat()
        pages = self.data["pages"]
        journal = next((k for k, p in pages.items() if not p["parent"] and p["title"] == "Journal"), None)
        existing = next((k for k, p in pages.items() if p["title"] == today and p["parent"] == journal), None)
        if journal and existing:
            self.navigate(existing)
            return
        data, key = deepcopy(self.data), vault.uid()
        if not journal:
            journal = vault.uid()
            vault.update(data, journal, vault.revision("Journal"))
        template = next((p for p in pages.values()
                         if p["title"].casefold() == "daily note" and "template" in p["tags"]), None)
        body = fill_template(template["body"], today) if template else ""
        vault.update(data, key, vault.revision(today, body, journal, ["journal"]))
        if self.commit(data):
            self.show_page(key)
            self.set_editing(True)

    def export_pdf(self):
        if not self.current:
            return
        if self.password and message(self, "The PDF will not be encrypted. Continue?",
                                     B.Yes | B.Cancel) != B.Yes:
            return
        title = self.title.text().strip() or "Page"
        suggested = re.sub(r'[\\/:*?"<>|]', "-", title) + ".pdf"
        path = target(self, "Export page as PDF", PDF, suggested)
        if path:
            try:
                export_pdf(path, title, self.editor.source(), self.editor.images.data, self.data["records"])
                vault.require(path.stat().st_size > 0, "Nothing was written.")
            except (OSError, ValueError) as exc:
                message(self, f"PDF export failed: {exc}")
            else:
                self.statusBar().showMessage(f"Exported {path}")

    def page_preview(self, key):
        page = self.data["pages"].get(key)
        if not page:
            return ""
        text = plain_text(page["body"])
        text = text[:300] + "…" if len(text) > 300 else text
        return f"<p><b>{html.escape(page['title'])}</b></p><p>{html.escape(text) or '<i>Empty page</i>'}</p>"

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
        if not self.editor.insert(text):
            # The conversion was declined. The reply must not be lost: add it unconverted instead.
            self.editor.tabs.setCurrentIndex(Editor.MARKDOWN)
            self.editor.raw.moveCursor(QTextCursor.MoveOperation.End)
            self.editor.raw.insertPlainText(("\n\n" if self.editor.source() else "") + text.lstrip("\n"))
            message(self, "Nothing was converted. The text was added at the end of the page in Markdown; "
                          "Ctrl+Z removes it.")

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

    def suggest_edits(self, instruction=""):
        if not self.current:
            return
        article = self.editor.source()
        if not article.strip():
            message(self, "Write something on this page first. To draft from nothing, use AI chat.")
            return
        sources = {f"Page: {p['title']} [{k[:6]}]": p["body"]
                   for k, p in self.data["pages"].items() if k != self.current}
        sources.update({f"File: {self.data['files'][k]['name']} [{k[:6]}]": text for k, text in self.texts.items()})
        selection = (self.viewer.textCursor().selectedText().replace("\u2029", "\n")
                     if self.view_button.isChecked() else self.editor.selected())
        revised = suggest.edit(self, article, selection, sources, instruction)
        if revised is None or revised == article:
            return
        if self.view_button.isChecked():
            self.first_edit = False
            self.set_editing(True)
        # In Markdown the changes are one undo step and nothing else gets converted.
        self.editor.tabs.setCurrentIndex(Editor.MARKDOWN)
        self.editor.replace_source(revised)
        self.statusBar().showMessage("Changes applied. Ctrl+Z undoes them; Ctrl+S saves.")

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
    app.setStyle(appearance.Style())
    app.setApplicationName("Personal wiki")
    window = Wiki()
    window.show()
    window.reopen_last(QSettings("PersonalWiki", "App"))
    sys.exit(app.exec())
