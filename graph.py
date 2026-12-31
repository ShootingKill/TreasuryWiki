"""Whole-wiki graph of pages joined by links, hierarchy and optionally tags."""
import math

from PyQt6.QtCore import QPoint, QPointF, Qt
from PyQt6.QtGui import QPainter, QPen
from PyQt6.QtWidgets import (
    QCheckBox, QDialog, QDialogButtonBox, QGraphicsScene, QGraphicsSimpleTextItem, QGraphicsView, QHBoxLayout,
    QLabel, QVBoxLayout,
)

import vault

_STYLES = {"link": Qt.PenStyle.SolidLine, "child": Qt.PenStyle.DashLine, "tag": Qt.PenStyle.DotLine}


def build(pages, children=True, tags=False):
    """Return ("page"|"tag", key) nodes and {(index, index): kind} edges."""
    nodes = [("page", key) for key in pages]
    index = {node: i for i, node in enumerate(nodes)}
    edges = {}

    def join(first, second, kind):
        if first != second:
            edges.setdefault((min(first, second), max(first, second)), kind)

    for key, page in pages.items():
        for target in vault.LINK.findall(page["body"]):
            if target in pages:
                join(index["page", key], index["page", target], "link")
    for key, page in pages.items():
        if children and page["parent"] in pages:
            join(index["page", key], index["page", page["parent"]], "child")
        for tag in page["tags"] if tags else ():
            if ("tag", tag) not in index:
                index["tag", tag] = len(nodes)
                nodes.append(("tag", tag))
            join(index["page", key], index["tag", tag], "tag")
    return nodes, edges


def nearby(nodes, edges, current):
    """Keep only a page, its direct neighbours and the edges among them."""
    start = nodes.index(("page", current))
    keep = sorted({start} | {node for edge in edges if start in edge for node in edge})
    moved = {old: new for new, old in enumerate(keep)}
    return ([nodes[i] for i in keep],
            {(moved[i], moved[j]): kind for (i, j), kind in edges.items() if i in moved and j in moved})


def layout(count, edges):
    """Deterministic force-directed positions: all nodes repel and edges pull."""
    spacing = 120
    points = [[spacing * math.sqrt(i + 0.5) * math.cos(i * 2.39996),
               spacing * math.sqrt(i + 0.5) * math.sin(i * 2.39996)] for i in range(count)]
    # Bound the quadratic work; very large wikis keep the initial spiral.
    steps = 0 if count > 1500 else max(10, min(250, 4_000_000 // max(1, count * count)))
    for step in range(steps):
        moves = [[-x * 0.02, -y * 0.02] for x, y in points]
        for i in range(count):
            x, y = points[i]
            for j in range(i + 1, count):
                dx, dy = x - points[j][0], y - points[j][1]
                force = spacing * spacing / max(dx * dx + dy * dy, 1)
                moves[i][0] += dx * force
                moves[i][1] += dy * force
                moves[j][0] -= dx * force
                moves[j][1] -= dy * force
        for i, j in edges:
            dx, dy = points[i][0] - points[j][0], points[i][1] - points[j][1]
            force = math.hypot(dx, dy) / spacing
            moves[i][0] -= dx * force
            moves[i][1] -= dy * force
            moves[j][0] += dx * force
            moves[j][1] += dy * force
        heat = spacing * (1 - step / steps)
        for point, (dx, dy) in zip(points, moves):
            length = math.hypot(dx, dy)
            if length:
                scale = min(length, heat) / length
                point[0] += dx * scale
                point[1] += dy * scale
    return points


class _GraphView(QGraphicsView):
    def __init__(self, owner):
        super().__init__(owner.scene)
        self.owner = owner
        self.pressed = QPoint()
        self.setRenderHint(QPainter.RenderHint.Antialiasing)
        self.setDragMode(QGraphicsView.DragMode.ScrollHandDrag)
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)

    def fit(self):
        self.resetTransform()
        area = self.scene().itemsBoundingRect().adjusted(-30, -30, 30, 30)
        self.setSceneRect(area.adjusted(-1000, -1000, 1000, 1000))
        if area.width() > self.viewport().width() or area.height() > self.viewport().height():
            self.fitInView(area, Qt.AspectRatioMode.KeepAspectRatio)
        self.centerOn(area.center())

    def mousePressEvent(self, event):
        self.pressed = event.position().toPoint()
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        super().mouseReleaseEvent(event)
        point = event.position().toPoint()
        if event.button() == Qt.MouseButton.LeftButton and (point - self.pressed).manhattanLength() < 5:
            item = self.itemAt(point)
            if item and item.data(0):
                self.owner.choose(tuple(item.data(0)))

    def wheelEvent(self, event):
        if event.angleDelta().y():
            factor = 1.15 if event.angleDelta().y() > 0 else 1 / 1.15
            if 0.02 <= self.transform().m11() * factor <= 6:
                self.scale(factor, factor)
        event.accept()


class GraphDialog(QDialog):
    def __init__(self, parent, pages, current=""):
        super().__init__(parent)
        self.setWindowTitle("Graph view")
        self.resize(1000, 700)
        self.pages, self.current = pages, current
        self.chosen = None
        layout_box = QVBoxLayout(self)
        options = QHBoxLayout()
        self.hierarchy = QCheckBox("Hierarchy (dashed)")
        self.hierarchy.setChecked(True)
        self.tags = QCheckBox("Tags (dotted)")
        self.local = QCheckBox("Only this page's neighbours")
        self.local.setEnabled(current in pages)
        for box in (self.hierarchy, self.tags, self.local):
            box.toggled.connect(self.draw)
            options.addWidget(box)
        options.addStretch()
        options.addWidget(QLabel("Solid lines are page links. Click to open, drag to pan, scroll to zoom."))
        layout_box.addLayout(options)
        self.scene = QGraphicsScene(self)
        self.view = _GraphView(self)
        layout_box.addWidget(self.view, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.reject)
        layout_box.addWidget(buttons)
        self.draw()

    def draw(self):
        self.scene.clear()
        nodes, edges = build(self.pages, self.hierarchy.isChecked(), self.tags.isChecked())
        if self.local.isChecked():
            nodes, edges = nearby(nodes, edges, self.current)
        points = [QPointF(*p) for p in layout(len(nodes), edges)]
        colors = self.palette()
        for (i, j), kind in edges.items():
            line = self.scene.addLine(points[i].x(), points[i].y(), points[j].x(), points[j].y(),
                                      QPen(colors.placeholderText().color(), 1, _STYLES[kind]))
            line.setZValue(-1)
        degree = [0] * len(nodes)
        for i, j in edges:
            degree[i] += 1
            degree[j] += 1
        for node, point, links in zip(nodes, points, degree):
            kind, key = node
            radius = 7 + min(links, 12)
            fill = colors.highlight() if kind == "page" else colors.placeholderText()
            outline = QPen(colors.text().color(), 3) if key == self.current else QPen(Qt.PenStyle.NoPen)
            dot = self.scene.addEllipse(-radius, -radius, 2 * radius, 2 * radius, outline, fill)
            dot.setPos(point)
            name = self.pages[key]["title"] if kind == "page" else "#" + key
            dot.setToolTip(name)
            dot.setData(0, list(node))
            label = QGraphicsSimpleTextItem(name if len(name) <= 32 else name[:31] + "…", dot)
            label.setBrush(colors.text())
            label.setPos(-label.boundingRect().width() / 2, radius + 2)
            label.setData(0, list(node))
        self.view.fit()

    def showEvent(self, event):
        super().showEvent(event)
        self.view.fit()

    def choose(self, node):
        self.chosen = node
        self.accept()
