"""Canvas drawing window and picture renderer. The data format is in canvas.py."""
from copy import deepcopy
import math

from PyQt6.QtCore import QLineF, QPointF, QRectF, Qt
from PyQt6.QtGui import QAction, QActionGroup, QColor, QImage, QKeySequence, QPainter, QPainterPath, QPen, QPolygonF
from PyQt6.QtWidgets import (
    QColorDialog, QDialog, QDialogButtonBox, QGraphicsEllipseItem, QGraphicsItem, QGraphicsPathItem,
    QGraphicsRectItem, QGraphicsScene, QGraphicsTextItem, QGraphicsView, QInputDialog, QMessageBox, QToolBar,
    QVBoxLayout,
)


def _item(record):
    """Build a graphics item that carries its own record."""
    kind, color = record["type"], QColor(record["color"])
    pen = QPen(color, 2)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    if kind in ("pen", "arrow"):
        points = [QPointF(*p) for p in record["points"]]
        path = QPainterPath(points[0])
        for point in points[1:]:
            path.lineTo(point)
        if len(points) == 1:
            path.lineTo(points[0] + QPointF(0.1, 0))
        if kind == "arrow":
            line = QLineF(points[1], points[0])
            for turn in (30, -30):
                wing = QLineF(line)
                wing.setLength(14)
                wing.setAngle(line.angle() + turn)
                path.addPolygon(QPolygonF([wing.p1(), wing.p2()]))
        item = QGraphicsPathItem(path)
    elif kind == "card":
        item = QGraphicsRectItem()
        label = QGraphicsTextItem(item)
        label.setPlainText(record["text"])
        label.setTextWidth(220)
        label.setDefaultTextColor(QColor("#202020"))
        item.setRect(0, 0, 220, max(48, label.boundingRect().height()))
        item.setPos(record["x"], record["y"])
        item.setBrush(QColor("#fffdf2"))
    else:
        shape = QGraphicsRectItem if kind == "rect" else QGraphicsEllipseItem
        item = shape(QRectF(record["x"], record["y"], record["w"], record["h"]).normalized())
    item.setPen(pen)
    item.setData(0, record)
    item.setFlags(QGraphicsItem.GraphicsItemFlag.ItemIsMovable | QGraphicsItem.GraphicsItemFlag.ItemIsSelectable)
    return item


def _record(item):
    """The item's record, shifted by however far it has been dragged."""
    record = deepcopy(item.data(0))
    dx, dy = item.pos().x(), item.pos().y()
    if record["type"] == "card":
        record["x"], record["y"] = round(dx), round(dy)
    elif "points" in record:
        record["points"] = [[round(x + dx), round(y + dy)] for x, y in record["points"]]
    else:
        record["x"], record["y"] = round(record["x"] + dx), round(record["y"] + dy)
    return record


def render(records):
    scene = QGraphicsScene()
    for record in records:
        scene.addItem(_item(record))
    area = scene.itemsBoundingRect().adjusted(-16, -16, 16, 16) if records else QRectF(0, 0, 360, 120)
    scale = min(1, 1600 / max(area.width(), area.height()))
    image = QImage(max(1, math.ceil(area.width() * scale)), max(1, math.ceil(area.height() * scale)),
                   QImage.Format.Format_RGB32)
    image.fill(QColor("white"))
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    if records:
        scene.render(painter, QRectF(image.rect()), area)
    else:
        painter.setPen(QColor("#606060"))
        painter.drawText(image.rect(), Qt.AlignmentFlag.AlignCenter, "Empty canvas. Choose Edit canvas to draw.")
    painter.end()
    return image


class _Board(QGraphicsView):
    def __init__(self, owner):
        super().__init__(owner.scene)
        self.owner = owner
        self.start = self.draft = self.preview = self.before = None
        self.setRenderHint(QPainter.RenderHint.Antialiasing)
        self.setBackgroundBrush(QColor("white"))
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)

    def mousePressEvent(self, event):
        tool = self.owner.tool
        if event.button() != Qt.MouseButton.LeftButton or tool in ("select", "pan"):
            self.before = self.owner.records()
            super().mousePressEvent(event)
            return
        point = self.mapToScene(event.position().toPoint())
        x, y = round(point.x()), round(point.y())
        if tool == "card":
            self.owner.add_card(x, y)
            return
        self.start = [x, y]
        color = self.owner.color
        if tool in ("pen", "arrow"):
            points = [[x, y]] if tool == "pen" else [[x, y], [x, y]]
            self.draft = dict(type=tool, color=color, points=points)
        else:
            self.draft = dict(type=tool, color=color, x=x, y=y, w=0, h=0)
        self._show_draft()

    def mouseMoveEvent(self, event):
        if not self.draft:
            super().mouseMoveEvent(event)
            return
        point = self.mapToScene(event.position().toPoint())
        x, y = round(point.x()), round(point.y())
        kind = self.draft["type"]
        if kind == "pen":
            last = self.draft["points"][-1]
            if math.dist(last, (x, y)) < 3 or len(self.draft["points"]) >= 20000:
                return
            self.draft["points"].append([x, y])
        elif kind == "arrow":
            self.draft["points"][1] = [x, y]
        else:
            sx, sy = self.start
            self.draft.update(x=min(sx, x), y=min(sy, y), w=abs(x - sx), h=abs(y - sy))
        self._show_draft()

    def mouseReleaseEvent(self, event):
        if self.draft:
            record, self.draft = self.draft, None
            self.scene().removeItem(self.preview)
            self.preview = None
            empty = (record["type"] == "arrow" and record["points"][0] == record["points"][1]
                     or record["type"] in ("rect", "ellipse") and record["w"] + record["h"] < 4)
            if not empty:
                self.owner.add(record)
            return
        super().mouseReleaseEvent(event)
        if self.before is not None:
            self.owner.remember(self.before)
            self.before = None

    def mouseDoubleClickEvent(self, event):
        item = self.itemAt(event.position().toPoint())
        item = item.topLevelItem() if item else None
        if self.owner.tool == "select" and item and item.data(0)["type"] == "card":
            self.owner.edit_card(item)
        else:
            super().mouseDoubleClickEvent(event)

    def wheelEvent(self, event):
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier and event.angleDelta().y():
            factor = 1.15 if event.angleDelta().y() > 0 else 1 / 1.15
            if 0.1 <= self.transform().m11() * factor <= 8:
                self.scale(factor, factor)
            event.accept()
        else:
            super().wheelEvent(event)

    def _show_draft(self):
        if self.preview:
            self.scene().removeItem(self.preview)
        self.preview = _item(self.draft)
        self.scene().addItem(self.preview)


class CanvasDialog(QDialog):
    def __init__(self, parent, records):
        super().__init__(parent)
        self.setWindowTitle("Canvas")
        self.resize(1000, 700)
        self.tool, self.color = "select", "#1f1f1f"
        self.undone, self.redone = [], []
        self.scene = QGraphicsScene(self)
        self.board = _Board(self)
        self._show(records)
        self.original = self.records()

        layout = QVBoxLayout(self)
        bar = QToolBar()
        layout.addWidget(bar)
        group = QActionGroup(self)
        self.tools = {}
        for name, label, key in (("select", "Select / move", "V"), ("pan", "Pan", "H"), ("pen", "Pen", "P"),
                                 ("arrow", "Arrow", "A"), ("rect", "Rectangle", "R"),
                                 ("ellipse", "Ellipse", "O"), ("card", "Card", "C")):
            action = bar.addAction(label)
            action.setCheckable(True)
            action.setShortcut(key)
            action.setToolTip(f"{label} ({key})")
            action.triggered.connect(lambda checked, tool=name: self.set_tool(tool))
            group.addAction(action)
            self.tools[name] = action
        bar.addSeparator()
        for label, keys, callback in (
            ("Colour", [], self.choose_color), ("Delete", ["Del", "Backspace"], self.delete),
            ("Undo", ["Ctrl+Z"], self.undo), ("Redo", ["Ctrl+Y"], self.redo), ("Fit", [], self.fit),
        ):
            action = QAction(label, self)
            action.setShortcuts([QKeySequence(key) for key in keys])
            action.triggered.connect(lambda checked=False, fn=callback: fn())
            bar.addAction(action)
        layout.addWidget(self.board, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        apply = buttons.addButton("Apply to page", QDialogButtonBox.ButtonRole.AcceptRole)
        apply.setAutoDefault(False)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.tools["select"].setChecked(True)
        self.set_tool("select")

    def set_tool(self, tool):
        self.tool = tool
        self.tools[tool].setChecked(True)
        modes = {"select": QGraphicsView.DragMode.RubberBandDrag, "pan": QGraphicsView.DragMode.ScrollHandDrag}
        self.board.setDragMode(modes.get(tool, QGraphicsView.DragMode.NoDrag))
        self.board.setInteractive(tool != "pan")

    def records(self):
        return [_record(item) for item in self.scene.items(Qt.SortOrder.AscendingOrder)
                if item.parentItem() is None]

    def _show(self, records):
        self.scene.clear()
        for record in records:
            self.scene.addItem(_item(record))
        room = QRectF(-2000, -1500, 4000, 3000)
        self.scene.setSceneRect(room.united(self.scene.itemsBoundingRect().adjusted(-500, -500, 500, 500)))

    def remember(self, before):
        if before != self.records():
            self.undone.append(before)
            del self.undone[:-100]
            self.redone.clear()

    def add(self, record):
        before = self.records()
        if len(before) >= 5000:
            QMessageBox.warning(self, "Canvas", "A canvas holds at most 5000 items.")
            return
        self.scene.addItem(_item(record))
        self.remember(before)

    def add_card(self, x, y):
        text, ok = QInputDialog.getMultiLineText(self, "Card", "Text")
        if ok and text.strip():
            self.add(dict(type="card", color=self.color, x=x, y=y, text=text[:4000]))

    def edit_card(self, item):
        record = _record(item)
        text, ok = QInputDialog.getMultiLineText(self, "Card", "Text", record["text"])
        if ok and text.strip():
            before = self.records()
            self._show([dict(record, text=text[:4000]) if r == record else r for r in before])
            self.remember(before)

    def choose_color(self):
        color = QColorDialog.getColor(QColor(self.color), self, "Colour")
        if color.isValid():
            self.recolor(color.name())

    def recolor(self, color):
        self.color = color
        selected = self.scene.selectedItems()
        if selected:
            before = self.records()
            chosen = [_record(item) for item in selected]
            self._show([dict(r, color=color) if r in chosen else r for r in before])
            self.remember(before)

    def delete(self):
        before = self.records()
        for item in self.scene.selectedItems():
            self.scene.removeItem(item)
        self.remember(before)

    def undo(self):
        if self.undone:
            self.redone.append(self.records())
            self._show(self.undone.pop())

    def redo(self):
        if self.redone:
            self.undone.append(self.records())
            self._show(self.redone.pop())

    def fit(self):
        area = self.scene.itemsBoundingRect()
        if area.isEmpty():
            self.board.resetTransform()
        else:
            self.board.fitInView(area.adjusted(-20, -20, 20, 20), Qt.AspectRatioMode.KeepAspectRatio)

    def showEvent(self, event):
        super().showEvent(event)
        self.board.centerOn(self.scene.itemsBoundingRect().center())

    def reject(self):
        if self.records() != self.original and QMessageBox.question(
                self, "Canvas", "Discard the changes to this drawing?",
                QMessageBox.StandardButton.Discard | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Cancel) != QMessageBox.StandardButton.Discard:
            return
        super().reject()
