"""Finding and reorganising pages: quick open and the draggable page list."""

from PyQt6.QtCore import QEvent, Qt, QTimer, pyqtSignal
from PyQt6.QtWidgets import (
    QAbstractItemView, QDialog, QLineEdit, QListWidget, QListWidgetItem, QTreeWidget, QVBoxLayout,
)

ROLE = Qt.ItemDataRole.UserRole


class PageTree(QTreeWidget):
    """Dragging a page asks for a new parent; the wiki does the move and rebuilds the list."""

    moved = pyqtSignal(str, str)  # Page and new parent; "" is the top level.

    def __init__(self):
        super().__init__()
        self.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)

    def dragEnterEvent(self, event):
        # Files dragged from elsewhere go to the window, which attaches them.
        if event.source() is self:
            super().dragEnterEvent(event)
        else:
            event.ignore()

    def dragMoveEvent(self, event):
        if event.source() is self:
            super().dragMoveEvent(event)
        else:
            event.ignore()

    def new_parent(self, target, position):
        """The parent a drop on or beside this item would give."""
        if target is None or position == QAbstractItemView.DropIndicatorPosition.OnViewport:
            return ""
        if position != QAbstractItemView.DropIndicatorPosition.OnItem:
            target = target.parent()
        return target.data(0, ROLE) if target else ""

    def dropEvent(self, event):
        item = self.currentItem()
        if event.source() is not self or item is None:
            event.ignore()
            return
        key = item.data(0, ROLE)
        parent = self.new_parent(self.itemAt(event.position().toPoint()), self.dropIndicatorPosition())
        event.setDropAction(Qt.DropAction.IgnoreAction)  # Otherwise Qt would remove the dragged row.
        event.accept()
        QTimer.singleShot(0, lambda: self.moved.emit(key, parent))


def match_rank(query, title):
    """Lower is a better match; None when the title does not match."""
    query, title = query.casefold().strip(), title.casefold()
    if title.startswith(query):
        return 0
    if any(word.startswith(query) for word in title.split()):
        return 1
    if query in title:
        return 2
    letters = iter(title)
    return 3 if all(letter in letters for letter in query if not letter.isspace()) else None


class QuickOpen(QDialog):
    def __init__(self, parent, pages):
        """pages maps each ID to (title, titles of the pages above it)."""
        super().__init__(parent)
        self.setWindowTitle("Quick open")
        self.resize(520, 420)
        self.pages = pages
        layout = QVBoxLayout(self)
        self.box = QLineEdit(placeholderText="Type part of a page name, then press Enter")
        self.listing = QListWidget()
        layout.addWidget(self.box)
        layout.addWidget(self.listing)
        self.box.textChanged.connect(self.fill)
        self.box.returnPressed.connect(self.open)
        self.box.installEventFilter(self)
        self.listing.itemActivated.connect(self.open)
        self.fill("")

    def fill(self, query):
        ranked = sorted((rank, title.casefold(), key, title, path) for key, (title, path) in self.pages.items()
                        if (rank := match_rank(query, title)) is not None)
        self.listing.clear()
        for *_, key, title, path in ranked[:200]:
            item = QListWidgetItem(f"{title}    —  {path}" if path else title, self.listing)
            item.setData(ROLE, key)
        self.listing.setCurrentRow(0)

    def chosen(self):
        item = self.listing.currentItem()
        return item.data(ROLE) if item else ""

    def open(self, *_):
        if self.chosen():
            self.accept()

    def eventFilter(self, source, event):
        # Arrows move through the list while the typing stays in the box.
        if event.type() == QEvent.Type.KeyPress and event.key() in (Qt.Key.Key_Up, Qt.Key.Key_Down):
            step = 1 if event.key() == Qt.Key.Key_Down else -1
            self.listing.setCurrentRow(max(0, min(self.listing.currentRow() + step, self.listing.count() - 1)))
            return True
        return super().eventFilter(source, event)
