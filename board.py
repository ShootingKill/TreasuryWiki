"""Canvas drawing window and picture renderer. The data format is in canvas.py."""
from copy import deepcopy
from functools import lru_cache
import math
from uuid import uuid4

from PyQt6.QtCore import QLineF, QPointF, QRectF, QSize, Qt
from PyQt6.QtGui import (
    QAbstractTextDocumentLayout, QAction, QColor, QFont, QIcon, QImage, QKeySequence, QPainter, QPainterPath,
    QPainterPathStroker, QPalette, QPen, QPixmap, QPolygonF, QTextDocument, QTextOption,
)
from PyQt6.QtWidgets import (
    QApplication, QColorDialog, QDialog, QFrame, QGraphicsItem, QGraphicsScene, QGraphicsView, QHBoxLayout,
    QInputDialog, QLabel, QMenu, QMessageBox, QPlainTextEdit, QPushButton, QToolButton, QVBoxLayout,
)

INK = "#1f1f1f"
# Name, colour saved in the drawing, and how it is shown on a dark page.
SWATCHES = (("Ink", INK, "#e6e9ef"), ("Red", "#d64545", "#ff8585"), ("Orange", "#d9822b", "#ffb466"),
            ("Green", "#2f9e62", "#62d597"), ("Blue", "#2f6fdb", "#82b1ff"), ("Purple", "#8256c8", "#bfa0ff"))
_DARK = {light: dark for _, light, dark in SWATCHES}
_BOXES = ("card", "rect", "ellipse")
GRID, SNAP, CARD_WIDTH, PAD = 24, 12, 240, 14
HINTS = {
    "select": "Drag to move, drag the corner dot to resize, double-click to write. Alt turns off snapping.",
    "pan": "Drag to move around the board.",
    "pen": "Drag to draw freehand.",
    "arrow": "Drag from one card or shape to another to connect them.",
    "rect": "Drag to draw a rectangle.",
    "ellipse": "Drag to draw an ellipse.",
    "card": "Click to place a card, then type. Ctrl+Enter finishes.",
}
# Toolbar icons as polylines on a 20 x 20 grid.
_GLYPHS = {
    "select": [[(5, 3), (5, 16), (8.5, 12.5), (11, 17.5), (13, 16.5), (10.5, 12), (15, 12), (5, 3)]],
    "pan": [[(10, 2), (10, 18)], [(2, 10), (18, 10)], [(7.5, 4.5), (10, 2), (12.5, 4.5)],
            [(7.5, 15.5), (10, 18), (12.5, 15.5)], [(4.5, 7.5), (2, 10), (4.5, 12.5)],
            [(15.5, 7.5), (18, 10), (15.5, 12.5)]],
    "pen": [[(3, 17), (4, 13), (13.5, 3.5), (16.5, 6.5), (7, 16), (3, 17)], [(11.5, 5.5), (14.5, 8.5)]],
    "arrow": [[(4, 16), (16, 4)], [(8, 4), (16, 4), (16, 12)]],
    "rect": [[(3, 5), (17, 5), (17, 15), (3, 15), (3, 5)]],
    "ellipse": [],
    "card": [[(4, 3), (16, 3), (16, 17), (4, 17), (4, 3)], [(7, 7), (13, 7)], [(7, 10), (13, 10)],
             [(7, 13), (10, 13)]],
    "link": [[(8, 12), (12, 8)], [(9, 6), (12.5, 2.5), (17.5, 7.5), (14, 11)],
             [(11, 14), (7.5, 17.5), (2.5, 12.5), (6, 9)]],
    "duplicate": [[(7, 7), (17, 7), (17, 17), (7, 17), (7, 7)], [(13, 4), (13, 3), (3, 3), (3, 13), (4, 13)]],
    "delete": [[(3, 5), (17, 5)], [(8, 5), (8, 3), (12, 3), (12, 5)], [(5, 5), (6, 17), (14, 17), (15, 5)],
               [(8.3, 8), (8.6, 14)], [(11.7, 8), (11.4, 14)]],
    "undo": [[(7, 4), (3, 8), (7, 12)], [(3, 8), (12, 8), (15.5, 9.5), (17, 12.5), (15.5, 15.5), (12, 17)]],
    "redo": [[(13, 4), (17, 8), (13, 12)], [(17, 8), (8, 8), (4.5, 9.5), (3, 12.5), (4.5, 15.5), (8, 17)]],
    "fit": [[(3, 7), (3, 3), (7, 3)], [(13, 3), (17, 3), (17, 7)], [(17, 13), (17, 17), (13, 17)],
            [(7, 17), (3, 17), (3, 13)]],
}


def _mix(first, second, weight):
    return QColor.fromRgbF(*(a + (b - a) * weight for a, b in zip(first.getRgbF()[:3], second.getRgbF()[:3])))


class _Theme:
    def __init__(self, palette):
        self.paper = palette.base().color()
        self.text = palette.text().color()
        self.accent = palette.highlight().color()
        self.dark = self.paper.lightness() < 128
        self.muted = _mix(self.paper, self.text, 0.55)
        self.edge = _mix(self.paper, self.text, 0.2)

    def ink(self, color):
        return QColor(_DARK.get(color, color) if self.dark else color)


def _font(bold=False, size=14):
    font = QFont(QApplication.font())
    font.setPixelSize(size)
    font.setBold(bold)
    return font


def _document(text, width, bold=False, center=False):
    doc = QTextDocument()
    doc.setDocumentMargin(0)
    doc.setDefaultFont(_font(bold))
    option = QTextOption()
    option.setWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
    if center:
        option.setAlignment(Qt.AlignmentFlag.AlignHCenter)
    doc.setDefaultTextOption(option)
    doc.setPlainText(text)
    doc.setTextWidth(max(20, width))
    return doc


def _draw_text(painter, doc, x, y, color):
    context = QAbstractTextDocumentLayout.PaintContext()
    context.palette.setColor(QPalette.ColorRole.Text, color)
    painter.save()
    painter.translate(x, y)
    doc.documentLayout().draw(painter, context)
    painter.restore()


@lru_cache(maxsize=1024)
def _card_height(text, width, linked):
    height = _document(text, width - 2 * PAD, linked).size().height() + 2 * PAD
    return max(52, height + 22 * linked)


def _rect(record):
    if record["type"] == "card":
        width = record.get("w", CARD_WIDTH)
        return QRectF(record["x"], record["y"], width, _card_height(record["text"], width, "link" in record))
    return QRectF(record["x"], record["y"], record["w"], record["h"]).normalized()


def _boxes(records):
    return {r["id"]: _rect(r) for r in records if r["type"] in _BOXES and "id" in r}


def _route(record, boxes):
    """Path, ends and tip direction of an arrow. Attached ends leave from a side of their box."""
    rects = [boxes.get(record.get(name)) for name in ("from", "to")]
    points = [QPointF(*p) for p in record["points"]]
    centres = [rect.center() if rect else point for rect, point in zip(rects, points)]
    ends, normals = [], []
    for i, rect in enumerate(rects):
        if rect:
            toward = centres[1 - i] - centres[i]
            if abs(toward.x()) * rect.height() > abs(toward.y()) * rect.width():
                normal = QPointF(math.copysign(1, toward.x()), 0)
            else:
                normal = QPointF(0, math.copysign(1, toward.y()))
            end = rect.center() + QPointF(normal.x() * rect.width() / 2, normal.y() * rect.height() / 2)
        else:
            end = points[i]
            toward = centres[1 - i] - end
            normal = toward / (math.hypot(toward.x(), toward.y()) or 1)
        ends.append(end)
        normals.append(normal)
    start, tip = ends
    curved = any(rects)
    reach = max(30, min(QLineF(start, tip).length() * 0.45, 180))
    second = tip + normals[1] * reach
    into = tip - second if curved else tip - start
    direction = into / (math.hypot(into.x(), into.y()) or 1)
    path = QPainterPath(start)
    back = tip - direction * 9
    if curved:
        path.cubicTo(start + normals[0] * reach, second, back)
    else:
        path.lineTo(back)
    return path, start, tip, direction


def _smooth(points):
    path = QPainterPath(points[0])
    if len(points) == 1:
        path.lineTo(points[0] + QPointF(0.1, 0))
    for current, following in zip(points[1:], points[2:]):
        path.quadTo(current, (current + following) / 2)
    path.lineTo(points[-1])
    return path


class _Node(QGraphicsItem):
    """One drawn item. Geometry is in board coordinates; the item itself never moves."""

    def __init__(self, theme, index):
        super().__init__()
        self.theme, self.index = theme, index
        self.editing = False

    def load(self, record, boxes):
        self.prepareGeometryChange()
        self.record = record
        kind = record["type"]
        if kind in _BOXES:
            self.rect = _rect(record)
            self.outline = QPainterPath()
            if kind == "ellipse":
                self.outline.addEllipse(self.rect)
            else:
                self.outline.addRoundedRect(self.rect, 10, 10)
            self.hit = self.outline
            self.bounds = self.rect.adjusted(-8, -8, 8, 12)
        else:
            if kind == "arrow":
                self.outline, self.start, self.tip, self.direction = _route(record, boxes)
            else:
                self.outline = _smooth([QPointF(*p) for p in record["points"]])
            stroker = QPainterPathStroker()
            stroker.setWidth(12)
            self.hit = stroker.createStroke(self.outline)
            self.hit.setFillRule(Qt.FillRule.WindingFill)
            self.bounds = self.hit.boundingRect().adjusted(-10, -10, 10, 10)
        self.update()

    def boundingRect(self):
        return self.bounds

    def shape(self):
        return self.hit

    def paint(self, painter, option, widget=None):
        record, theme = self.record, self.theme
        kind = record["type"]
        color = theme.ink(record["color"])
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if kind == "card":
            self._paint_card(painter, color)
        elif kind in _BOXES:
            fill = QColor(color)
            fill.setAlpha(24)
            painter.setBrush(fill)
            painter.setPen(QPen(color, 2))
            painter.drawPath(self.outline)
            if record.get("text") and not self.editing:
                doc = _document(record["text"], self.rect.width() - 2 * PAD, center=True)
                _draw_text(painter, doc, self.rect.left() + PAD,
                           self.rect.center().y() - doc.size().height() / 2, theme.text)
        else:
            pen = QPen(color, 2.6 if kind == "pen" else 2)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawPath(self.outline)
            if kind == "arrow":
                side = QPointF(-self.direction.y(), self.direction.x()) * 5.5
                base = self.tip - self.direction * 12
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(color)
                painter.drawPolygon(QPolygonF([self.tip, base + side, base - side]))

    def _paint_card(self, painter, color):
        record, theme, rect = self.record, self.theme, self.rect
        painter.setPen(Qt.PenStyle.NoPen)
        for spread, alpha in ((4, 6), (2, 10), (0, 16)):
            painter.setBrush(QColor(0, 0, 0, alpha * (3 if theme.dark else 1)))
            painter.drawRoundedRect(rect.adjusted(-spread, -spread + 3, spread, spread + 3),
                                    10 + spread, 10 + spread)
        plain = record["color"] == INK
        surface = _mix(theme.paper, theme.text, 0.06) if theme.dark else theme.paper
        painter.setBrush(surface if plain else _mix(surface, color, 0.1))
        painter.setPen(QPen(theme.edge if plain else _mix(theme.paper, color, 0.65), 1.2))
        painter.drawRoundedRect(rect, 10, 10)
        linked = "link" in record
        if not self.editing:
            doc = _document(record["text"], rect.width() - 2 * PAD, linked)
            _draw_text(painter, doc, rect.left() + PAD, rect.top() + PAD, theme.text)
        if linked:
            painter.setFont(_font(size=12))
            painter.setPen(theme.accent)
            painter.drawText(QRectF(rect.left() + PAD, rect.bottom() - 28, rect.width() - 2 * PAD, 18),
                             Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, "↗  Linked page")


def _build(records, theme):
    boxes = _boxes(records)
    nodes = []
    for index, record in enumerate(records):
        node = _Node(theme, index)
        node.load(record, boxes)
        node.setZValue(index)
        nodes.append(node)
    return nodes


def _area(nodes):
    if not nodes:
        return QRectF(0, 0, 420, 130)
    area = nodes[0].boundingRect()
    for node in nodes[1:]:
        area = area.united(node.boundingRect())
    return area.adjusted(-20, -20, 20, 20)


def render(records, palette):
    """The drawing as a picture for View, in the current colour scheme."""
    theme = _Theme(palette)
    scene = QGraphicsScene()
    nodes = _build(records, theme)
    for node in nodes:
        scene.addItem(node)
    area = _area(nodes)
    fit = min(1, 1600 / max(area.width(), area.height()))
    width, height = max(1, math.ceil(area.width() * fit)), max(1, math.ceil(area.height() * fit))
    image = QImage(2 * width, 2 * height, QImage.Format.Format_ARGB32_Premultiplied)
    image.setDevicePixelRatio(2)
    image.fill(theme.paper)
    painter = QPainter(image)
    painter.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.TextAntialiasing)
    painter.setPen(QPen(theme.edge, 1))
    painter.setBrush(_mix(theme.paper, theme.text, 0.025))
    painter.drawRoundedRect(QRectF(0.5, 0.5, width - 1, height - 1), 12, 12)
    if records:
        scene.render(painter, QRectF(0, 0, area.width() * fit, area.height() * fit), area)
    else:
        painter.setFont(_font())
        painter.setPen(theme.muted)
        painter.drawText(QRectF(0, 0, width, height), Qt.AlignmentFlag.AlignCenter,
                         "Empty canvas. Choose Edit canvas to draw.")
    painter.end()
    return image


def link_at(records, across, down):
    """Page ID of the card at this fraction of the rendered picture, or an empty string."""
    nodes = _build(records, _Theme(QApplication.palette()))
    area = _area(nodes)
    point = QPointF(area.left() + across * area.width(), area.top() + down * area.height())
    for node in reversed(nodes):
        if "link" in node.record and node.rect.contains(point):
            return node.record["link"].removeprefix("wiki:")
    return ""


def _icon(name, color, checked):
    icon = QIcon()
    for state, ink in ((QIcon.State.Off, color), (QIcon.State.On, checked)):
        pixmap = QPixmap(40, 40)
        pixmap.setDevicePixelRatio(2)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        pen = QPen(ink, 1.5)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        if name == "ellipse":
            painter.drawEllipse(QRectF(2.5, 4, 15, 12))
        elif name.startswith("#"):
            painter.setPen(QPen(ink, 1.5) if state == QIcon.State.On else Qt.PenStyle.NoPen)
            painter.setBrush(QColor(name))
            painter.drawEllipse(QRectF(3, 3, 14, 14))
        for line in _GLYPHS.get(name, []):
            painter.drawPolyline(QPolygonF([QPointF(*p) for p in line]))
        painter.end()
        icon.addPixmap(pixmap, QIcon.Mode.Normal, state)
    return icon


class _TextBox(QPlainTextEdit):
    """In-place editor over a card or shape."""

    def __init__(self, owner, parent):
        super().__init__(parent)
        self.owner = owner

    def keyPressEvent(self, event):
        control = event.modifiers() & Qt.KeyboardModifier.ControlModifier
        if event.key() == Qt.Key.Key_Escape:
            self.owner.finish_edit(cancel=True)
        elif control and event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.owner.finish_edit()
        else:
            super().keyPressEvent(event)

    def focusOutEvent(self, event):
        super().focusOutEvent(event)
        if event.reason() != Qt.FocusReason.PopupFocusReason:
            self.owner.finish_edit()


class _Board(QGraphicsView):
    def __init__(self, owner):
        super().__init__(owner.scene)
        self.owner = owner
        self.mode = self.draft = self.preview = self.band = self.target = self.before = None
        self.space = False
        self.ends = [None, None]
        self.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.TextAntialiasing)
        self.setViewportUpdateMode(QGraphicsView.ViewportUpdateMode.FullViewportUpdate)
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setSceneRect(-100000, -100000, 200000, 200000)
        self.setMouseTracking(True)

    def drawBackground(self, painter, rect):
        theme = self.owner.theme
        painter.fillRect(rect, theme.paper)
        spacing = GRID
        while spacing * self.transform().m11() < 16:
            spacing *= 2
        pen = QPen(_mix(theme.paper, theme.text, 0.18), 2)
        pen.setCosmetic(True)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(pen)
        x = math.floor(rect.left() / spacing) * spacing
        while x <= rect.right():
            y = math.floor(rect.top() / spacing) * spacing
            while y <= rect.bottom():
                painter.drawPoint(QPointF(x, y))
                y += spacing
            x += spacing

    def drawForeground(self, painter, rect):
        owner, theme = self.owner, self.owner.theme
        pen = QPen(theme.accent, 1.5)
        pen.setCosmetic(True)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        for index in owner.selection:
            node = owner.nodes[index]
            if node.record["type"] in _BOXES:
                painter.drawRoundedRect(node.rect.adjusted(-4, -4, 4, 4), 13, 13)
            else:
                glow = QColor(theme.accent)
                glow.setAlpha(80)
                wide = QPen(glow, 8)
                wide.setCapStyle(Qt.PenCapStyle.RoundCap)
                painter.save()
                painter.setPen(wide)
                painter.drawPath(node.outline)
                painter.restore()
        handle = owner.handle()
        if handle is not None:
            radius = 5 / self.transform().m11()
            painter.setBrush(theme.paper)
            painter.drawEllipse(handle, radius, radius)
        for highlight in (self.target, self.band):
            if highlight is not None:
                fill = QColor(theme.accent)
                fill.setAlpha(28)
                painter.setBrush(fill)
                painter.drawRoundedRect(highlight, 8, 8)
        if not owner.items and self.draft is None:
            painter.resetTransform()
            painter.setFont(_font(size=15))
            painter.setPen(theme.muted)
            painter.drawText(QRectF(self.viewport().rect()), Qt.AlignmentFlag.AlignCenter,
                             "Double-click to add a card, or choose a tool above.")

    def mousePressEvent(self, event):
        owner = self.owner
        owner.finish_edit()
        button, position = event.button(), event.position().toPoint()
        point = self.mapToScene(position)
        if button == Qt.MouseButton.MiddleButton or (
                button == Qt.MouseButton.LeftButton and (owner.tool == "pan" or self.space)):
            self.mode, self.last = "pan", position
            self.viewport().setCursor(Qt.CursorShape.ClosedHandCursor)
            return
        if button != Qt.MouseButton.LeftButton:
            return
        if owner.tool == "select":
            self._press_select(event, position, point)
        elif owner.tool == "card":
            owner.new_card(self._snapped(point, event))
        else:
            self._press_draw(event, point)
        self.viewport().update()

    def _over_handle(self, position):
        handle = self.owner.handle()
        return handle is not None and QLineF(QPointF(self.mapFromScene(handle)), QPointF(position)).length() <= 9

    def _press_select(self, event, position, point):
        owner = self.owner
        if self._over_handle(position):
            self.mode, self.before = "resize", deepcopy(owner.items)
            return
        index = owner.index_at(position)
        extend = event.modifiers() & (Qt.KeyboardModifier.ShiftModifier | Qt.KeyboardModifier.ControlModifier)
        if index is None:
            if not extend:
                owner.selection.clear()
            self.mode, self.origin, self.base = "band", point, set(owner.selection)
            return
        if extend:
            owner.selection ^= {index}
        elif index not in owner.selection:
            owner.selection = {index}
        self.mode, self.origin, self.before = "move", point, deepcopy(owner.items)

    def _press_draw(self, event, point):
        tool, color = self.owner.tool, self.owner.color
        self.mode = "draw"
        if tool == "pen":
            self.draft = dict(type=tool, color=color, points=[[round(point.x()), round(point.y())]])
        elif tool == "arrow":
            self.ends = [self.owner.box_at(point), None]
            end = [round(point.x()), round(point.y())]
            self.draft = dict(type=tool, color=color, points=[end, list(end)])
        else:
            self.origin = self._snapped(point, event)
            self.draft = dict(type=tool, color=color, x=round(self.origin.x()), y=round(self.origin.y()), w=0, h=0)

    def _snapped(self, point, event):
        if event.modifiers() & Qt.KeyboardModifier.AltModifier:
            return point
        return QPointF(round(point.x() / SNAP) * SNAP, round(point.y() / SNAP) * SNAP)

    def mouseMoveEvent(self, event):
        owner, position = self.owner, event.position().toPoint()
        point = self.mapToScene(position)
        if self.mode == "pan":
            delta, self.last = position - self.last, position
            self.horizontalScrollBar().setValue(self.horizontalScrollBar().value() - delta.x())
            self.verticalScrollBar().setValue(self.verticalScrollBar().value() - delta.y())
        elif self.mode == "move":
            owner.move_selection(self.before, point - self.origin,
                                 bool(event.modifiers() & Qt.KeyboardModifier.AltModifier))
        elif self.mode == "resize":
            owner.resize_item(next(iter(owner.selection)), self._snapped(point, event))
        elif self.mode == "band":
            self.band = QRectF(self.origin, point).normalized()
            owner.selection = self.base | {node.index for node in owner.nodes
                                           if self.band.intersects(node.shape().boundingRect())}
        elif self.mode == "draw":
            self._extend_draft(event, point)
        elif owner.tool == "select" and not self.space:
            if self._over_handle(position):
                cursor = Qt.CursorShape.SizeFDiagCursor
            elif owner.index_at(position) is None:
                cursor = Qt.CursorShape.ArrowCursor
            else:
                cursor = Qt.CursorShape.SizeAllCursor
            self.viewport().setCursor(cursor)
        self.viewport().update()

    def _extend_draft(self, event, point):
        draft, kind = self.draft, self.draft["type"]
        if kind == "pen":
            last = draft["points"][-1]
            if math.dist(last, (point.x(), point.y())) >= 3 and len(draft["points"]) < 20000:
                draft["points"].append([round(point.x()), round(point.y())])
        elif kind == "arrow":
            draft["points"][1] = [round(point.x()), round(point.y())]
            target = self.owner.box_at(point)
            self.ends[1] = None if target == self.ends[0] else target
            self.target = None if self.ends[1] is None else \
                self.owner.nodes[self.ends[1]].rect.adjusted(-5, -5, 5, 5)
        else:
            corner = QRectF(self.origin, self._snapped(point, event)).normalized()
            draft.update(x=round(corner.x()), y=round(corner.y()), w=round(corner.width()),
                         h=round(corner.height()))
        self._show_draft()

    def _show_draft(self):
        self._clear_preview()
        record, boxes = dict(self.draft), {}
        if record["type"] == "arrow":
            for name, index in zip(("from", "to"), self.ends):
                if index is not None:
                    record[name] = name
                    boxes[name] = self.owner.nodes[index].rect
        self.preview = _Node(self.owner.theme, -1)
        self.preview.load(record, boxes)
        self.preview.setZValue(len(self.owner.items))
        self.scene().addItem(self.preview)

    def _clear_preview(self):
        if self.preview is not None:
            self.scene().removeItem(self.preview)
        self.preview = None

    def mouseReleaseEvent(self, event):
        mode, self.mode = self.mode, None
        self.band = self.target = None
        if mode == "draw":
            draft, self.draft = self.draft, None
            self._clear_preview()
            self.owner.commit_draft(draft, self.ends)
            self.ends = [None, None]
        elif mode in ("move", "resize"):
            self.owner.remember(self.before)
        elif mode == "pan":
            self.viewport().setCursor(Qt.CursorShape.OpenHandCursor if self.owner.tool == "pan" or self.space
                                      else Qt.CursorShape.ArrowCursor)
        elif mode == "band":
            self.owner.remember(self.owner.items)  # Nothing changed; refresh the buttons.
        self.viewport().update()

    def mouseDoubleClickEvent(self, event):
        if self.owner.tool != "select" or event.button() != Qt.MouseButton.LeftButton:
            self.mousePressEvent(event)
            return
        self.mode = None
        position = event.position().toPoint()
        index = self.owner.index_at(position)
        if index is None:
            self.owner.new_card(self._snapped(self.mapToScene(position), event))
        else:
            self.owner.start_edit(index)

    def contextMenuEvent(self, event):
        self.owner.context_menu(self.owner.index_at(event.pos()), event.globalPos())

    def wheelEvent(self, event):
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier and event.angleDelta().y():
            self.owner.zoom(1.15 if event.angleDelta().y() > 0 else 1 / 1.15)
            event.accept()
        else:
            super().wheelEvent(event)

    def keyPressEvent(self, event):
        steps = {Qt.Key.Key_Left: (-1, 0), Qt.Key.Key_Right: (1, 0), Qt.Key.Key_Up: (0, -1),
                 Qt.Key.Key_Down: (0, 1)}
        if event.key() == Qt.Key.Key_Space:
            self.space = True
            self.viewport().setCursor(Qt.CursorShape.OpenHandCursor)
        elif event.key() in steps and self.owner.selection:
            size = SNAP if event.modifiers() & Qt.KeyboardModifier.ShiftModifier else 1
            self.owner.nudge(*(size * step for step in steps[event.key()]))
        else:
            super().keyPressEvent(event)

    def keyReleaseEvent(self, event):
        if event.key() == Qt.Key.Key_Space and not event.isAutoRepeat():
            self.space = False
            self.viewport().setCursor(Qt.CursorShape.ArrowCursor)
        super().keyReleaseEvent(event)


class CanvasDialog(QDialog):
    def __init__(self, parent, records, title="", pages=None):
        super().__init__(parent)
        self.setWindowTitle(f"Canvas - {title}" if title else "Canvas")
        self.setWindowFlag(Qt.WindowType.WindowMaximizeButtonHint)
        self.resize(1100, 760)
        self.theme = _Theme(self.palette())
        self.pages = pages or {}
        self.items, self.original = deepcopy(records), deepcopy(records)
        self.selection, self.nodes = set(), []
        self.undone, self.redone = [], []
        self.tool, self.color = "select", INK
        self.editing = self.textbox = None
        self.open_page = ""
        self.scene = QGraphicsScene(self)
        self.board = _Board(self)
        self.board.setFrameShape(QFrame.Shape.NoFrame)

        layout = QVBoxLayout(self)
        self._toolbar(layout)
        frame = QFrame(objectName="canvasFrame")
        inside = QVBoxLayout(frame)
        inside.setContentsMargins(1, 1, 1, 1)
        inside.addWidget(self.board)
        layout.addWidget(frame, 1)
        self._footer(layout)
        edge = self.theme.edge.name()
        self.setStyleSheet(
            f"QFrame#canvasFrame {{ border: 1px solid {edge}; border-radius: 6px; }}"
            f"QFrame#canvasBar {{ background: palette(base); border: 1px solid {edge}; border-radius: 12px; }}"
            "QFrame#canvasBar QToolButton { border: none; border-radius: 8px; padding: 6px; background: transparent; }"
            "QFrame#canvasBar QToolButton:hover { background: palette(button); }"
            "QFrame#canvasBar QToolButton:checked { background: palette(highlight); }"
            "QFrame#canvasBar QToolButton#other { font-size: 18px; min-width: 20px; }"
            f"QPushButton#cancel {{ background: transparent; border: 1px solid {edge}; border-radius: 7px;"
            " padding: 6px 18px; }"
            "QPushButton#cancel:hover { background: palette(base); }"
            "QPushButton#apply { background: palette(highlight); color: palette(highlighted-text);"
            " border: 1px solid palette(highlight); border-radius: 7px; padding: 6px 18px; font-weight: 600; }")
        self._rebuild()
        self.set_tool("select")

    def _button(self, row, icon, tip, callback, keys=(), checkable=False):
        ink = self.theme.text
        action = QAction(_icon(icon, ink, self.palette().highlightedText().color() if checkable else ink), tip, self)
        action.setShortcuts([QKeySequence(key) for key in keys])
        action.setToolTip(f"{tip} ({keys[0]})" if keys else tip)
        action.setCheckable(checkable)

        def run(checked=False):
            self.finish_edit()
            callback()

        action.triggered.connect(run)
        self.addAction(action)
        button = QToolButton()
        button.setDefaultAction(action)
        button.setIconSize(QSize(20, 20))
        button.setAccessibleName(tip)
        button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        row.addWidget(button)
        return action

    def _toolbar(self, layout):
        bar = QFrame(objectName="canvasBar")
        row = QHBoxLayout(bar)
        row.setContentsMargins(6, 4, 6, 4)
        row.setSpacing(2)

        def divider():
            line = QFrame()
            line.setFrameShape(QFrame.Shape.VLine)
            line.setFixedHeight(22)
            line.setStyleSheet(f"color: {self.theme.edge.name()}")
            row.addSpacing(4)
            row.addWidget(line)
            row.addSpacing(4)

        self.tools = {}
        for name, tip, key in (("select", "Select and move", "V"), ("pan", "Pan", "H"), ("pen", "Pen", "P"),
                               ("arrow", "Arrow", "A"), ("rect", "Rectangle", "R"),
                               ("ellipse", "Ellipse", "O"), ("card", "Card", "C")):
            self.tools[name] = self._button(row, name, tip, lambda tool=name: self.set_tool(tool), [key], True)
        self._button(row, "link", "Card that links to a page", self.link_page)
        divider()
        self.swatches = {}
        for name, color, dark in SWATCHES:
            self.swatches[color] = self._button(row, dark if self.theme.dark else color, f"{name} colour",
                                                lambda value=color: self.recolor(value), checkable=True)
        custom = QToolButton()
        custom.setText("+")
        custom.setObjectName("other")
        custom.setToolTip("Other colour")
        custom.setAccessibleName("Other colour")
        custom.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        custom.clicked.connect(lambda: self.choose_color())
        row.addWidget(custom)
        divider()
        self.undo_action = self._button(row, "undo", "Undo", self.undo, ["Ctrl+Z"])
        self.redo_action = self._button(row, "redo", "Redo", self.redo, ["Ctrl+Y", "Ctrl+Shift+Z"])
        self.duplicate_action = self._button(row, "duplicate", "Duplicate", self.duplicate, ["Ctrl+D"])
        self.delete_action = self._button(row, "delete", "Delete", self.delete, ["Del", "Backspace"])
        for keys, callback in ((["Ctrl+A"], self.select_all), (["Ctrl++", "Ctrl+="], lambda: self.zoom(1.15)),
                               (["Ctrl+-"], lambda: self.zoom(1 / 1.15)), (["Ctrl+0"], self.reset_zoom)):
            action = QAction(self)
            action.setShortcuts([QKeySequence(key) for key in keys])
            action.triggered.connect(lambda checked=False, fn=callback: fn())
            self.addAction(action)
        top = QHBoxLayout()
        top.addStretch()
        top.addWidget(bar)
        top.addStretch()
        layout.addLayout(top)

    def _footer(self, layout):
        row = QHBoxLayout()
        self.hint = QLabel()
        self.hint.setStyleSheet(f"color: {self.theme.muted.name()}")
        self.hint.setMinimumWidth(100)
        row.addWidget(self.hint, 1)
        for text, tip, callback in (("−", "Zoom out", lambda: self.zoom(1 / 1.15)),
                                    ("100%", "Reset zoom", self.reset_zoom),
                                    ("+", "Zoom in", lambda: self.zoom(1.15)), ("Fit", "Show everything", self.fit)):
            button = QToolButton()
            button.setText(text)
            button.setToolTip(tip)
            button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            button.setAutoRaise(True)
            button.clicked.connect(lambda checked=False, fn=callback: fn())
            row.addWidget(button)
            if tip == "Reset zoom":
                self.percent = button
                button.setMinimumWidth(52)
        row.addSpacing(16)
        cancel, apply = QPushButton("Cancel"), QPushButton("Apply to page")
        apply.setObjectName("apply")
        cancel.setObjectName("cancel")
        for button, callback in ((cancel, self.reject), (apply, self.accept)):
            button.setAutoDefault(False)
            button.clicked.connect(lambda checked=False, fn=callback: fn())
            row.addWidget(button)
        layout.addLayout(row)

    # State

    def records(self):
        return deepcopy(self.items)

    def _rebuild(self):
        self.scene.clear()
        self.board.preview = None
        self.nodes = _build(self.items, self.theme)
        for node in self.nodes:
            self.scene.addItem(node)
        self.selection = {i for i in self.selection if i < len(self.items)}
        self._sync()

    def _refresh(self, changed):
        """Redraw the changed items and any arrows attached to them."""
        boxes = _boxes(self.items)
        ids = {self.items[i].get("id") for i in changed} - {None}
        for index, node in enumerate(self.nodes):
            record = self.items[index]
            attached = record["type"] == "arrow" and (record.get("from") in ids or record.get("to") in ids)
            if index in changed or attached:
                node.load(record, boxes)
                if record["type"] == "arrow" and ("from" in record or "to" in record):
                    record["points"] = [[round(p.x()), round(p.y())] for p in (node.start, node.tip)]
        self.board.viewport().update()

    def _sync(self):
        for action, enabled in ((self.undo_action, self.undone), (self.redo_action, self.redone),
                                (self.delete_action, self.selection), (self.duplicate_action, self.selection)):
            action.setEnabled(bool(enabled))
        for color, action in self.swatches.items():
            action.setChecked(color == self.color)
        self.board.viewport().update()

    def remember(self, before):
        if before != self.items:
            self.undone.append(before)
            del self.undone[:-100]
            self.redone.clear()
        self._sync()

    def index_at(self, position):
        for item in self.board.items(position):
            if isinstance(item, _Node) and item.index >= 0:
                return item.index
        return None

    def box_at(self, point):
        for node in reversed(self.nodes):
            if node.record["type"] in _BOXES and node.rect.contains(point):
                return node.index
        return None

    def handle(self):
        if len(self.selection) == 1 and self.tool == "select" and not self.editing:
            node = self.nodes[next(iter(self.selection))]
            if node.record["type"] in _BOXES:
                return node.rect.bottomRight() + QPointF(4, 4)
        return None

    # Editing

    def set_tool(self, tool):
        self.finish_edit()
        self.tool = tool
        for name, action in self.tools.items():
            action.setChecked(name == tool)
        if tool != "select":
            self.selection.clear()
        cursors = {"select": Qt.CursorShape.ArrowCursor, "pan": Qt.CursorShape.OpenHandCursor}
        self.board.viewport().setCursor(cursors.get(tool, Qt.CursorShape.CrossCursor))
        self.hint.setText(HINTS[tool])
        self._sync()

    def add(self, record):
        before = self.records()
        if len(before) >= 5000:
            QMessageBox.warning(self, "Canvas", "A canvas holds at most 5000 items.")
            return
        if record["type"] in _BOXES:
            record.setdefault("id", uuid4().hex[:12])
        self.items.append(record)
        self._rebuild()
        self.remember(before)

    def commit_draft(self, draft, ends):
        if draft["type"] == "arrow":
            start, end = ends
            if start is None and end is None and math.dist(*draft["points"]) < 8:
                return
            if start is not None and end is None and self.box_at(QPointF(*draft["points"][1])) == start:
                return
            before = self.records()
            for name, index in zip(("from", "to"), ends):
                if index is not None:
                    draft[name] = self.items[index].setdefault("id", uuid4().hex[:12])
            _, first, tip, _ = _route(draft, _boxes(self.items))
            draft["points"] = [[round(first.x()), round(first.y())], [round(tip.x()), round(tip.y())]]
            self.items.append(draft)
            self._rebuild()
            self.remember(before)
        elif draft["type"] == "pen" or max(draft["w"], draft["h"]) >= 8:
            self.add(draft)

    def new_card(self, point):
        before = self.records()
        if len(before) >= 5000:
            return
        self.set_tool("select")
        self.items.append(dict(type="card", color=self.color, x=round(point.x()), y=round(point.y()), text="",
                               id=uuid4().hex[:12]))
        self._rebuild()
        self.selection = {len(self.items) - 1}
        self.start_edit(len(self.items) - 1, before, fresh=True)

    def start_edit(self, index, before=None, fresh=False):
        self.finish_edit()
        record = self.items[index]
        if record["type"] not in _BOXES:
            return
        self.editing = (index, self.records() if before is None else before, fresh)
        self.textbox = _TextBox(self, self.board.viewport())
        self.textbox.setPlainText(record.get("text", ""))
        self.textbox.document().setDocumentMargin(0)
        self.textbox.setFrameShape(QFrame.Shape.NoFrame)
        self.textbox.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.textbox.setStyleSheet("QPlainTextEdit { background: transparent; border: none; padding: 0; }")
        self.nodes[index].editing = True
        self._place_textbox()
        self.textbox.textChanged.connect(self._typing)
        self.textbox.show()
        self.textbox.selectAll()
        self.textbox.setFocus()
        self._sync()

    def _place_textbox(self):
        node = self.nodes[self.editing[0]]
        zoom = self.board.transform().m11()
        area = self.board.mapFromScene(node.rect.adjusted(PAD, PAD, -PAD, -PAD)).boundingRect()
        area.setWidth(max(area.width() + round(4 * zoom), 60))
        area.setHeight(max(area.height() + 4, round(24 * zoom)))
        self.textbox.setFont(_font("link" in node.record, max(9, round(14 * zoom))))
        self.textbox.setGeometry(area)

    def _typing(self):
        index = self.editing[0]
        if self.items[index]["type"] == "card":
            self.items[index]["text"] = self.textbox.toPlainText()[:4000]
            self._refresh({index})
            self._place_textbox()

    def finish_edit(self, cancel=False):
        if not self.editing:
            return
        (index, before, fresh), self.editing = self.editing, None
        box, self.textbox = self.textbox, None
        text = box.toPlainText().strip()[:4000]
        box.hide()
        box.deleteLater()
        record = self.items[index]
        if cancel or (fresh and not text):
            self.items = deepcopy(before)
        elif record["type"] == "card":
            if text:
                record["text"] = text
            elif "link" in record:
                record["text"] = before[index]["text"]
            else:
                del self.items[index]
        elif text:
            record["text"] = text
        else:
            record.pop("text", None)
        self._rebuild()
        self.remember(before)
        self.board.setFocus()

    def move_selection(self, before, delta, free=False):
        dx, dy = delta.x(), delta.y()
        anchor = next((before[i] for i in sorted(self.selection) if "x" in before[i]), None)
        if anchor and not free:
            dx = round((anchor["x"] + dx) / SNAP) * SNAP - anchor["x"]
            dy = round((anchor["y"] + dy) / SNAP) * SNAP - anchor["y"]
        boxes = {r.get("id") for r in before if r["type"] in _BOXES} - {None}
        for index in self.selection:
            record = deepcopy(before[index])
            if "x" in record:
                record["x"], record["y"] = round(record["x"] + dx), round(record["y"] + dy)
            else:
                # Attached arrow ends follow their boxes rather than the drag.
                held = [record.get(name) in boxes for name in ("from", "to")] if record["type"] == "arrow" else []
                record["points"] = [p if i < len(held) and held[i] else [round(p[0] + dx), round(p[1] + dy)]
                                    for i, p in enumerate(record["points"])]
            self.items[index] = record
        self._refresh(set(self.selection))

    def nudge(self, dx, dy):
        before = self.records()
        self.move_selection(before, QPointF(dx, dy), free=True)
        self.remember(before)

    def resize_item(self, index, corner):
        record = self.items[index]
        if record["type"] == "card":
            record["w"] = max(120, min(2000, round(corner.x() - record["x"])))
        else:
            rect = _rect(record)
            record.update(x=round(rect.x()), y=round(rect.y()), w=max(24, round(corner.x() - rect.x())),
                          h=max(24, round(corner.y() - rect.y())))
        self._refresh({index})

    def recolor(self, color):
        self.color = color
        before = self.records()
        for index in self.selection:
            self.items[index]["color"] = color
        self._rebuild()
        self.remember(before)

    def choose_color(self):
        self.finish_edit()
        color = QColorDialog.getColor(QColor(self.color), self, "Colour")
        if color.isValid():
            self.recolor(color.name())

    def delete(self):
        before = self.records()
        ids = {self.items[i].get("id") for i in self.selection} - {None}
        self.items = [r for i, r in enumerate(self.items) if i not in self.selection
                      and not (r["type"] == "arrow" and (r.get("from") in ids or r.get("to") in ids))]
        self.selection = set()
        self._rebuild()
        self.remember(before)

    def duplicate(self):
        before = self.records()
        chosen = [self.items[i] for i in sorted(self.selection)]
        if len(before) + len(chosen) > 5000:
            return
        ids = {r["id"]: uuid4().hex[:12] for r in chosen if "id" in r}
        start = len(self.items)
        for record in deepcopy(chosen):
            if "x" in record:
                record["x"], record["y"] = record["x"] + 2 * SNAP, record["y"] + 2 * SNAP
            else:
                record["points"] = [[x + 2 * SNAP, y + 2 * SNAP] for x, y in record["points"]]
            if "id" in record:
                record["id"] = ids[record["id"]]
            for name in ("from", "to"):
                if name in record:
                    if record[name] in ids:
                        record[name] = ids[record[name]]
                    else:
                        del record[name]
            self.items.append(record)
        self.selection = set(range(start, len(self.items)))
        self._rebuild()
        self.remember(before)

    def reorder(self, front):
        before = self.records()
        chosen = [r for i, r in enumerate(self.items) if i in self.selection]
        rest = [r for i, r in enumerate(self.items) if i not in self.selection]
        self.items = rest + chosen if front else chosen + rest
        start = len(rest) if front else 0
        self.selection = set(range(start, start + len(chosen)))
        self._rebuild()
        self.remember(before)

    def select_all(self):
        self.set_tool("select")
        self.selection = set(range(len(self.items)))
        self._sync()

    def link_page(self, index=None):
        """Turn the selected card into a page link, or add a new linked card."""
        if not self.pages:
            QMessageBox.information(self, "Canvas", "There is no other page to link to yet.")
            return
        labels = [f"{n}. {title}" for n, title in enumerate(self.pages.values(), 1)]
        label, ok = QInputDialog.getItem(self, "Link to page", "Page", labels, 0, False)
        if not ok:
            return
        key = list(self.pages)[labels.index(label)]
        if index is None and len(self.selection) == 1:
            index = next(iter(self.selection))
        if index is not None and self.items[index]["type"] == "card":
            before = self.records()
            self.items[index].update(link=f"wiki:{key}", text=self.pages[key])
            self._rebuild()
            self.remember(before)
        else:
            centre = self.board.mapToScene(self.board.viewport().rect().center())
            self.add(dict(type="card", color=self.color, link=f"wiki:{key}", text=self.pages[key],
                          x=round(centre.x() / SNAP) * SNAP - CARD_WIDTH // 2, y=round(centre.y() / SNAP) * SNAP))
        self.set_tool("select")

    def open_link(self, index):
        self.open_page = self.items[index]["link"].removeprefix("wiki:")
        self.accept()

    def context_menu(self, index, position):
        self.finish_edit()
        if index is None:
            self.selection.clear()
        elif index not in self.selection:
            self.selection = {index}
        self._sync()
        menu = QMenu(self)
        if index is not None:
            record = self.items[index]
            if record["type"] in _BOXES:
                menu.addAction("Edit text", lambda: self.start_edit(index))
            if record["type"] == "card":
                menu.addAction("Link to page…", lambda: self.link_page(index))
            if "link" in record:
                menu.addAction("Open page", lambda: self.open_link(index))
            menu.addSeparator()
            menu.addAction("Duplicate", self.duplicate)
            menu.addAction("Bring to front", lambda: self.reorder(True))
            menu.addAction("Send to back", lambda: self.reorder(False))
            menu.addAction("Delete", self.delete)
        else:
            point = self.board.mapToScene(self.board.viewport().mapFromGlobal(position))
            menu.addAction("New card here", lambda: self.new_card(point))
            menu.addAction("Select all", self.select_all)
            menu.addAction("Show everything", self.fit)
        menu.exec(position)
        menu.deleteLater()

    def undo(self):
        if self.undone:
            self.redone.append(self.records())
            self.items = self.undone.pop()
            self.selection = set()
            self._rebuild()

    def redo(self):
        if self.redone:
            self.undone.append(self.records())
            self.items = self.redone.pop()
            self.selection = set()
            self._rebuild()

    # View

    def _show_zoom(self):
        self.percent.setText(f"{self.board.transform().m11():.0%}")

    def zoom(self, factor):
        self.finish_edit()
        current = self.board.transform().m11()
        target = max(0.15, min(4, current * factor))
        self.board.scale(target / current, target / current)
        self._show_zoom()

    def reset_zoom(self):
        self.zoom(1 / self.board.transform().m11())

    def fit(self):
        self.finish_edit()
        self.board.resetTransform()
        area = _area(self.nodes) if self.nodes else QRectF(-1, -1, 2, 2)
        view = self.board.viewport()
        if area.width() > view.width() or area.height() > view.height():
            self.board.fitInView(area, Qt.AspectRatioMode.KeepAspectRatio)
        self.board.centerOn(area.center())
        self._show_zoom()

    def showEvent(self, event):
        super().showEvent(event)
        self.fit()

    def accept(self):
        self.finish_edit()
        super().accept()

    def reject(self):
        self.finish_edit()
        if self.items != self.original and QMessageBox.question(
                self, "Canvas", "Discard the changes to this drawing?",
                QMessageBox.StandardButton.Discard | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Cancel) != QMessageBox.StandardButton.Discard:
            return
        super().reject()
