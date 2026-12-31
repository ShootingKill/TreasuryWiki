"""Device-local appearance preferences; never written into a wiki."""
from PyQt6.QtCore import QSettings, QSize, Qt
from PyQt6.QtGui import QColor, QPalette
from PyQt6.QtWidgets import (
    QApplication, QColorDialog, QComboBox, QDialog, QDialogButtonBox, QFormLayout,
    QListView, QMessageBox, QProxyStyle, QPushButton, QStyle, QStyledItemDelegate,
)


PRESETS = {
    "Light": ("#eef1f6", "#ffffff", "#192637", "#235fc0"),
    "Dark": ("#232731", "#171b23", "#edf1f7", "#86b8ff"),
    "Paper": ("#ece3cf", "#fffaed", "#433622", "#8e4b25"),
}
FIELDS = ("Window", "Page", "Text", "Accent")
ROLE = QPalette.ColorRole
SOFT = """
QMainWindow, QDialog { font-family: "Segoe UI"; }
QToolBar { border: none; spacing: 3px; padding: 3px; }
QToolBar::separator { width: 6px; }
QToolBarExtension { qproperty-icon: none; qproperty-text: "»"; min-width: 14px; }
QPushButton, QToolButton, QTabBar::tab {
    border: 1px solid transparent; border-radius: 7px;
    background: palette(button); padding: 5px 8px;
}
QPushButton:hover, QToolButton:hover, QTabBar::tab:hover { border-color: palette(highlight); }
QTabBar::tab:selected {
    background: palette(highlight); color: palette(highlighted-text);
}
QLineEdit, QTreeWidget, QListWidget, QTextEdit, QPlainTextEdit, QComboBox {
    background: palette(base); border: 1px solid palette(mid);
    border-radius: 9px; padding: 5px;
}
QLineEdit:focus, QTextEdit:focus, QPlainTextEdit:focus { border-color: palette(highlight); }
QTreeWidget::item, QListWidget::item { padding: 4px; border-radius: 5px; }
QSplitter::handle { background: transparent; width: 8px; }
QTabWidget::pane { border: none; }
"""
TOGGLES = """
QToolButton:checked, QPushButton:checked {
    background-color: palette(highlight);
    color: palette(highlighted-text);
    border: 1px solid palette(highlight);
}
"""
# Fusion's own tabs barely show which one is selected on dark and paper pages.
CLASSIC_TABS = """
QTabBar::tab {
    background: palette(button); color: palette(button-text);
    border: 1px solid palette(mid); padding: 4px 10px;
}
QTabBar::tab:selected {
    background: palette(highlight); color: palette(highlighted-text); border-color: palette(highlight);
}
"""


class Style(QProxyStyle):
    """Fusion, with check boxes that stay visible on every page colour."""

    def __init__(self):
        super().__init__("Fusion")

    def drawPrimitive(self, element, option, painter, widget=None):
        super().drawPrimitive(element, option, painter, widget)
        if element in (QStyle.PrimitiveElement.PE_IndicatorCheckBox,
                       QStyle.PrimitiveElement.PE_IndicatorItemViewItemCheck):
            base, text = option.palette.base().color(), option.palette.text().color()
            channels = zip(base.getRgbF()[:3], text.getRgbF()[:3])
            painter.save()
            painter.setPen(QColor.fromRgbF(*(0.45 * bg + 0.55 * fg for bg, fg in channels)))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRect(option.rect.adjusted(0, 0, -1, -1))
            painter.restore()


def preferences():
    return QSettings("PersonalWiki", "Appearance")


def _tint(palette: QPalette, weight: float) -> QColor:
    base = palette.base().color()
    accent = palette.highlight().color()
    channels = zip(base.getRgbF()[:3], accent.getRgbF()[:3])
    return QColor.fromRgbF(*((1 - weight) * bg + weight * fg for bg, fg in channels))


def apply():
    settings = preferences()
    # Qt resolves palette(...) when it styles existing widgets.
    QApplication.setPalette(_palette(settings))
    app = QApplication.instance()
    if isinstance(app, QApplication):
        palette = app.palette()
        hover, selection = _tint(palette, 0.16).name(), _tint(palette, 0.40).name()
        navigation = f"""
        QMenu {{ background-color: palette(base); color: palette(text); }}
        QMenu::item {{ padding: 4px 28px; border: 1px solid transparent; }}
        QMenu::item:selected:enabled, QMenuBar::item:selected,
        QTreeWidget::item:hover:!selected, QListWidget::item:hover:!selected {{
            background-color: {hover};
            color: palette(text);
        }}
        QMenu::item:checked:enabled {{
            background-color: {selection};
            color: palette(text);
        }}
        QMenu::item:checked:selected:enabled, QMenuBar::item:pressed {{
            background-color: palette(highlight);
            color: palette(highlighted-text);
        }}
        QTreeWidget, QListWidget {{
            show-decoration-selected: 1;
            selection-background-color: {selection};
            selection-color: palette(text);
        }}
        QTreeWidget::item:selected, QListWidget::item:selected {{
            background-color: {selection};
            color: palette(text);
            border-radius: 0;
        }}
        QComboBox {{ combobox-popup: 0; }}
        QComboBox QAbstractItemView {{
            background-color: palette(base);
            color: palette(text);
        }}
        QComboBox QAbstractItemView::item {{ min-height: 22px; }}
        QComboBox QAbstractItemView::item:selected {{
            background-color: {selection};
            color: palette(text);
        }}
        """
        interface = SOFT if settings.value("interface") == "Soft" else CLASSIC_TABS
        app.setStyleSheet(interface + TOGGLES + navigation)


def _palette(settings: QSettings) -> QPalette:
    mode = settings.value("mode", "System")
    if mode == "System":
        return QApplication.style().standardPalette()
    colors = (settings.value("custom") if mode == "Custom" else PRESETS[mode])
    window, page, text, accent = map(QColor, colors)
    palette = QApplication.style().standardPalette()
    for color, roles in (
        (window, (ROLE.Window, ROLE.Button, ROLE.AlternateBase)),
        (page, (ROLE.Base, ROLE.ToolTipBase)),
        (text, (ROLE.WindowText, ROLE.Text, ROLE.ButtonText, ROLE.ToolTipText)),
        (accent, (ROLE.Highlight, ROLE.Link, ROLE.Accent)),
    ):
        for role in roles:
            palette.setColor(role, color)
    palette.setColor(ROLE.HighlightedText, QColor("black" if accent.lightness() > 135 else "white"))
    hint = QColor(text)
    hint.setAlpha(155)
    palette.setColor(ROLE.PlaceholderText, hint)
    for role in (ROLE.ButtonText, ROLE.WindowText, ROLE.Text):
        palette.setColor(QPalette.ColorGroup.Disabled, role, hint)
    return palette


class _AppearanceOption(QStyledItemDelegate):
    def __init__(self, combo: QComboBox):
        super().__init__(combo)
        self.combo = combo

    def sizeHint(self, option, index):
        return super().sizeHint(option, index) + QSize(16, 8)

    def paint(self, painter, option, index):
        # Qt moves the popup selection on hover, before the choice is committed.
        current = index.row() == self.combo.currentIndex()
        active = bool(option.state & QStyle.StateFlag.State_Selected)
        palette = option.palette
        background = _tint(palette, 0.40 if current else 0.16) if current or active else palette.base().color()
        painter.save()
        painter.fillRect(option.rect, background)
        if current:
            bar = option.rect.adjusted(0, 2, 0, -2)
            bar.setWidth(4)
            painter.fillRect(bar, palette.highlight())
        painter.setPen(palette.text().color())
        painter.drawText(option.rect.adjusted(10, 0, -4, 0),
                         Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, index.data())
        painter.restore()


class Appearance(QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle("Appearance")
        form = QFormLayout(self)
        self.mode = QComboBox()
        self.mode.addItems(["System", *PRESETS, "Custom"])
        settings = preferences()
        self.interface = QComboBox()
        self.interface.addItems(["Classic", "Soft"])
        for combo in (self.interface, self.mode):
            combo.setView(QListView(combo))
            combo.setItemDelegate(_AppearanceOption(combo))
        self.interface.setCurrentText(settings.value("interface", "Classic"))
        form.addRow("Interface", self.interface)
        self.mode.setCurrentText(settings.value("mode", "System"))
        form.addRow("Colour scheme", self.mode)
        self.buttons = []
        self.custom = list(settings.value("custom", list(PRESETS["Light"])))
        for index, field in enumerate(FIELDS):
            button = QPushButton()
            button.clicked.connect(lambda checked, i=index: self.pick(i))
            self.buttons.append(button)
            form.addRow(field, button)
        self.mode.currentTextChanged.connect(self.refresh)
        self.refresh()
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.save)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)

    def refresh(self):
        mode = self.mode.currentText()
        self.colors = list(PRESETS.get(mode, self.custom))
        for button, color in zip(self.buttons, self.colors):
            button.setEnabled(mode != "System")
            button.setText("Automatic" if mode == "System" else color)
            ink = "black" if QColor(color).lightness() > 135 else "white"
            button.setStyleSheet("" if mode == "System" else f"background-color:{color};color:{ink}")

    def pick(self, index):
        color = QColorDialog.getColor(QColor(self.colors[index]), self, FIELDS[index])
        if color.isValid():
            self.custom = self.colors.copy()
            self.custom[index] = color.name()
            self.mode.setCurrentText("Custom")
            self.refresh()

    def save(self):
        mode = self.mode.currentText()
        if mode == "Custom" and self.custom[2] in self.custom[:2]:
            QMessageBox.warning(self, "Appearance", "Choose text distinct from the page and window.")
            return
        settings = preferences()
        settings.setValue("mode", mode)
        settings.setValue("interface", self.interface.currentText())
        settings.setValue("custom", self.custom)
        settings.sync()
        if settings.status() != QSettings.Status.NoError:
            QMessageBox.warning(self, "Appearance", "Could not save device preferences.")
            return
        apply()
        self.accept()
