"""Offline Markdown editor. See editor.rst for the visual editing subset."""

import re
import unicodedata
from functools import partial

from PyQt6.QtCore import (
    QEvent, QMarginsF, QObject, QPoint, QPointF, QRectF, QRegularExpression, QSignalBlocker, QSizeF, Qt, QTimer, QUrl,
    pyqtSignal,
)
from PyQt6.QtGui import (
    QAction, QColor, QContextMenuEvent, QDesktopServices, QImage, QPageLayout, QPageSize, QPainter, QPalette,
    QPdfWriter, QPen,
    QPixmap, QTextBlockFormat, QTextCharFormat, QTextCursor, QTextDocument, QTextDocumentFragment, QTextFormat,
    QTextFrameFormat, QTextImageFormat, QTextLength, QTextListFormat, QTextObjectInterface, QTextTableFormat,
)
from PyQt6.QtWidgets import (
    QApplication, QColorDialog, QDialog, QFontComboBox, QGraphicsScene, QGraphicsView, QGridLayout, QHBoxLayout,
    QInputDialog, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMenu, QMessageBox, QPushButton, QSpinBox,
    QStackedWidget, QTabBar, QTextEdit, QToolBar, QToolButton, QToolTip, QVBoxLayout, QWidget,
)

import board
import canvas
import citations
import spelling


_ID = r"([0-9a-fA-F]{32})"
_FEATURE = QTextDocument.MarkdownFeature
_PROP = QTextFormat.Property
_IMAGE = QTextFormat.ObjectTypes.UserObject.value
_CANVAS = "canvas:page"
_DRAWING = QTextFormat.Property.UserProperty.value + 1  # A canvas picture keeps its source block here.
_MAXWIDTH = _DRAWING + 1  # Keeps pictures inside an infobox.
_WIDTH = _DRAWING + 2  # The width a picture was dragged to.
_CAP = _DRAWING + 3  # The room a picture's table column or infobox has for it.
_BOXWIDTH, _LABEL = _DRAWING + 4, _DRAWING + 5  # Dragged infobox and label column widths.
_BOX_WIDTH, _BOX_IMAGE, _BOX_VALUE = 220, 176, 80  # An infobox and the default pictures inside it.
_WIDEST = {True: 400, False: 260}  # Largest dragged picture across an infobox, or beside a label.
# Neutral see-through greys suit light and dark pages alike.
_GRID, _SHADE = QColor(128, 128, 128, 100), QColor(128, 128, 128, 38)
_TABLE = "| Column A | Column B |\n| --- | --- |\n| Value | Value |"
_ALIGN = {"Left": Qt.AlignmentFlag.AlignLeft, "Center": Qt.AlignmentFlag.AlignHCenter,
          "Right": Qt.AlignmentFlag.AlignRight}
_VERTICAL = QTextCharFormat.VerticalAlignment
_SCRIPT = {"Superscript": _VERTICAL.AlignSuperScript, "Subscript": _VERTICAL.AlignSubScript}
_STYLE = re.compile(r"<!--wiki:(?!align=|indent=|infobox=)([a-zA-Z0-9=;]{1,1024})-->(.*?)<!--/wiki-->")
_INFOBOX = re.compile(r"<!--wiki:infobox=(Left|Right)((?:;(?:width|label)=\d{1,4})*)-->\r?\n"
                      r"(.*?)^<!--/wiki-->[ \t\r]*$", re.DOTALL | re.MULTILINE)
_COLUMNS = re.compile(r"<!--wiki:columns=(\d{1,4}(?:,\d{1,4}){0,63})-->")
_SENTINEL = re.compile("\ue000(\\d+)\ue000")
_SIDE = {"Left": QTextFrameFormat.Position.FloatLeft, "Right": QTextFrameFormat.Position.FloatRight}
_FACT = re.compile(r"(?:<!--wiki:[a-zA-Z0-9=;]+-->)?!\[(.*)\]\((asset:[0-9a-fA-F]{32})\)(?:<!--/wiki-->)?")
_TOKEN = r"<!--.*?-->|\]\([^)]*\)|://|(?<=\d):(?=\d)"  # Colons inside these do not separate a fact.
# The quote, indent, list and heading markers that can start a Markdown line.
_LINE = re.compile(r"(?P<quote>(?:[ \t]*>[ \t]?)*)(?P<indent>[ \t]*)"
                   r"(?P<list>(?:(?:[-*+]|\d{1,9}[.)])[ \t]+)?)(?P<heading>(?:#{1,6}[ \t]+)?)")
_ASSET = re.compile(r"!\[((?:\\.|(?!!\[|\]\()[^\\\n])*?)\]\((asset:[0-9a-fA-F]{32})\)")
# Parts of a line the spell checker skips: comments, picture and link addresses, code, markers and addresses.
_NOT_PROSE = re.compile(r"<!--.*?-->|!\[[^\]\n]*\](?=\()|\]\([^)\n]*\)|`[^`\n]*`|\{\{cite:[^}\n]*\}\}|\{\{ref:"
                        r"|https?://\S+|\S+@\S+\.\w+|\S+\.(?:png|jpe?g|pdf|docx|txt|md|com|org|net)\b")


def _quote_format(level):
    fmt = QTextBlockFormat()
    fmt.setProperty(_PROP.BlockQuoteLevel, level)
    fmt.setLeftMargin(24 * level)
    fmt.setRightMargin(12 if level else 0)
    fmt.setTopMargin(14 if level else 6)
    fmt.setBottomMargin(14 if level else 6)
    return fmt


def _style_format(properties):
    fmt = QTextCharFormat()
    for pair in properties.split(";"):
        key, _, value = pair.partition("=")
        if key == "font" and re.fullmatch(r"(?:[0-9a-f]{2}){1,256}", value):
            try:
                family = bytes.fromhex(value).decode()
            except UnicodeDecodeError:
                return None
            if not family.isprintable():
                return None
            fmt.setFontFamilies([family])
        elif key == "pt" and value.isdecimal() and 6 <= int(value) <= 144:
            fmt.setFontPointSize(int(value))
        elif key == "width" and value.isdecimal() and 16 <= int(value) <= 1600:
            fmt.setProperty(_WIDTH, int(value))
        elif key in ("ink", "mark") and re.fullmatch("[0-9a-f]{6}", value):
            setter = fmt.setForeground if key == "ink" else fmt.setBackground
            setter(QColor("#" + value))
        elif pair == "underline":
            fmt.setFontUnderline(True)
        elif pair in _SCRIPT:
            fmt.setVerticalAlignment(_SCRIPT[pair])
        else:
            return None
    return fmt


def _styled(text, fmt):
    props = []
    if fmt.fontFamilies() and not fmt.fontFixedPitch():
        props.append("font=" + fmt.fontFamilies()[0].encode().hex())
    if fmt.fontPointSize():
        props.append(f"pt={int(fmt.fontPointSize())}")
    if fmt.foreground().style() != Qt.BrushStyle.NoBrush and not fmt.anchorHref():
        props.append("ink=" + fmt.foreground().color().name()[1:])
    if fmt.background().style() != Qt.BrushStyle.NoBrush:
        props.append("mark=" + fmt.background().color().name()[1:])
    if fmt.fontUnderline():
        props.append("underline")
    for name, alignment in _SCRIPT.items():
        if fmt.verticalAlignment() == alignment:
            props.append(name)
    if fmt.objectType() == _IMAGE and fmt.intProperty(_WIDTH):
        props.append(f"width={fmt.intProperty(_WIDTH)}")
    return f"<!--wiki:{';'.join(props)}-->{text}<!--/wiki-->" if props else text


def _restore_styles(block):
    text = block.text()
    if "<!--wiki:" not in text or block.blockFormat().hasProperty(_PROP.BlockCodeFence):
        return
    cursor = QTextCursor(block)
    start = block.position()
    # Qt positions count UTF-16 code units, including both halves of emoji.
    offsets = [start]
    for char in text:
        offsets.append(offsets[-1] + (2 if ord(char) > 65535 else 1))
    keep = QTextCursor.MoveMode.KeepAnchor
    for match in reversed(list(_STYLE.finditer(text))):
        fmt = _style_format(match[1])
        if fmt is None:
            continue
        cursor.setPosition(offsets[match.end(2)])
        cursor.setPosition(offsets[match.end()], keep)
        cursor.removeSelectedText()
        cursor.setPosition(offsets[match.start(2)], keep)
        cursor.mergeCharFormat(fmt)
        cursor.setPosition(offsets[match.start(2)])
        cursor.setPosition(offsets[match.start()], keep)
        cursor.removeSelectedText()
    prefix = re.match(r"(?:<!--wiki:indent=([1-8])-->)?(?:<!--wiki:align=(Center|Right)-->)?", text)
    if prefix and prefix.end():
        cursor.setPosition(start)
        cursor.setPosition(start + prefix.end(), keep)
        cursor.removeSelectedText()
        fmt = cursor.blockFormat()
        if prefix[1]:
            fmt.setIndent(int(prefix[1]))
        if prefix[2]:
            fmt.setAlignment(_ALIGN[prefix[2]])
        cursor.setBlockFormat(fmt)


class _Images(QObject, QTextObjectInterface):
    """Paint memory images without invoking Qt's file-backed image handler."""

    palette = max_width = None  # Set when printing to paper.

    def reset(self, images):
        self.data = images
        self.cache = {}

    def image(self, fmt):
        drawing = fmt.stringProperty(_DRAWING)
        name = fmt.stringProperty(_PROP.ImageName)
        if drawing:
            palette = self.palette or QApplication.palette()  # A change of colour scheme redraws the picture.
            name = (drawing, palette.base().color().name(), palette.highlight().color().name())
        if name not in self.cache:
            match = None if drawing else re.fullmatch("asset:" + _ID, name)
            raw = self.data.get(match[1], b"") if match else b""
            image = board.render(canvas.load(drawing), palette) if drawing else QImage()
            if raw.startswith(b"\x89PNG\r\n\x1a\n"):
                image.loadFromData(raw, "PNG")
            elif raw.startswith(b"\xff\xd8\xff"):
                image.loadFromData(raw, "JPEG")
            self.cache[name] = image
        return self.cache[name]

    def intrinsicSize(self, doc, pos, fmt):
        image = self.image(fmt)
        scale = doc.property("pageScale") or 1.0
        if image.isNull():
            return QSizeF(140, 24) * scale
        size = QSizeF(image.size()) / image.devicePixelRatio()
        width = fmt.intProperty(_WIDTH)
        if width:
            size *= width / size.width()
        limit = min(size.width() if width else fmt.intProperty(_MAXWIDTH) or 640,
                    fmt.intProperty(_CAP) or 100000, self.max_width or 100000)
        if size.width() > limit:
            size.scale(limit, size.height(), Qt.AspectRatioMode.KeepAspectRatio)
        return size * scale

    def drawObject(self, painter, rect, doc, pos, fmt):
        image = self.image(fmt)
        if image.isNull():
            painter.drawText(rect, "[Image unavailable]")
        else:
            painter.drawImage(rect, image)


class _Document(QTextDocument):
    def loadResource(self, kind, url):
        return b""


def _runs(block):
    it = block.begin()
    while not it.atEnd():
        yield it.fragment()
        it += 1


def _web_url(address: str) -> QUrl | None:
    url = QUrl(address, QUrl.ParsingMode.StrictMode)
    if (url.isValid() and url.scheme() in ("http", "https") and url.host()
            and "@" not in url.authority() and "\\" not in address):
        return url
    return None


def _alt_text(alt):
    # Qt splits one image into several when its label contains Markdown syntax.
    return re.sub(r"[\\\[\]*`&]|(?<![^\W_])_|_(?![^\W_])", "", re.sub(r"\\(.)", r"\1", alt))


def split_fact(line):
    """(key, value) for "Key: Value", or (sentence,) for text across the whole infobox."""
    key, colon, value = re.match(rf"((?:{_TOKEN}|[^:])*)(:?)(.*)", line).groups()
    if not colon:
        return (key.strip(),)
    if not key.strip():
        return (value.strip(),)
    return key.strip(), value.strip()


def _sentence_line(text):
    # A leading colon stops a sentence that contains one from becoming a key and value.
    return f": {text}" if text.startswith(":") or len(split_fact(text)) == 2 else text


def infobox_markdown(side, image, rows):
    """Build the custom block inserted for Edit > Insert > Infobox; rows are (sentence,) or (key, value)."""
    lines = [f"<!--wiki:infobox={side}-->"]
    if image:
        name, key = image
        lines.append(f"![{_alt_text(name)}](asset:{key})")
    for row in rows:
        parts = [part.strip() for part in row]
        lines.append(": ".join(parts) if len(parts) == 2 else _sentence_line(parts[0]))
    lines.append("<!--/wiki-->")
    return "\n".join(lines)


def _extract_infoboxes(text):
    # Pull floated infoboxes out before Qt's Markdown parser sees them; they use
    # a layout (floating frame, merged image row) that pipe-table syntax can't express.
    boxes = []

    def replace(match):
        sizes = dict(pair.split("=") for pair in match[2].split(";") if pair)
        boxes.append((match[1], match[3], {key: int(value) for key, value in sizes.items()}))
        return f"\ue000{len(boxes) - 1}\ue000"

    return _INFOBOX.sub(replace, text), boxes


def _box_rows(body):
    # A one-item row is a full-width image or sentence; a two-item row is a key and value.
    rows = []
    for line in body.split("\n"):
        line = re.sub(r"<!--wiki:(?:align|indent)=\w+-->", "", line).strip()
        row = (line,) if _FACT.fullmatch(line) else split_fact(line)
        if any(row):
            rows.append(row)
    return rows


def _insert_markdown(cursor, text, width, bold=False):
    # The prefix stops values such as "1. a" or "# b" becoming lists or headings.
    doc = _parse("x " + text)
    skip = 2
    for run in _runs(doc.begin()):
        piece = run.text()[skip:]
        skip = max(0, skip - len(run.text()))
        if piece:
            fmt = run.charFormat()
            if bold:
                fmt.setFontWeight(700)
            if fmt.objectType() == _IMAGE:
                fmt.setProperty(_MAXWIDTH, width)
            cursor.insertText(piece, fmt)


def _picture_runs(first, last):
    block = first
    while block.isValid() and block.position() <= last.position():
        yield from (run for run in _runs(block) if run.charFormat().objectType() == _IMAGE)
        block = block.next()


def _is_box(table):
    return table.format().position() != QTextFrameFormat.Position.InFlow


def _cells(table):
    """(cell, column, whether it spans the table) for each distinct cell."""
    for row in range(table.rows()):
        for column in range(table.columns()):
            cell = table.cellAt(row, column)
            if cell.column() == column:
                yield cell, column, cell.columnSpan() > 1


def _pictures_in(cell):
    """(position, length, format) of a cell's pictures, collected before any format changes."""
    runs = _picture_runs(cell.firstCursorPosition().block(), cell.lastCursorPosition().block())
    return [(run.position(), run.length(), run.charFormat()) for run in runs]


def _set_picture(doc, picture, properties):
    position, length, fmt = picture
    if all(fmt.intProperty(key) == value for key, value in properties.items()):
        return
    for key, value in properties.items():
        fmt.setProperty(key, value) if value else fmt.clearProperty(key)
    cursor = QTextCursor(doc)
    cursor.setPosition(position)
    cursor.setPosition(position + length, QTextCursor.MoveMode.KeepAnchor)
    cursor.setCharFormat(fmt)


def _cell_margin(table):
    return round(2 * table.format().cellPadding()) + 1


def _column_widths(table):
    """Dragged column widths of an ordinary table; 0 leaves a column to fit its content."""
    widths = [int(length.rawValue()) if length.type() == QTextLength.Type.FixedLength else 0
              for length in table.format().columnWidthConstraints()]
    return (widths + [0] * table.columns())[:table.columns()]


def _constraints(widths):
    return [QTextLength(QTextLength.Type.FixedLength, width) if width else QTextLength() for width in widths]


def _fit_table(table):
    """Shrink pictures to the dragged columns of an ordinary table."""
    widths = _column_widths(table)
    for cell, column, _ in _cells(table):
        room = max(16, widths[column] - _cell_margin(table)) if widths[column] else 0
        for picture in _pictures_in(cell):
            _set_picture(table.document(), picture, {_CAP: room})


def _box_margin(table, spanning):
    """The infobox width that is not available to a picture."""
    if spanning:
        return _BOX_WIDTH - _BOX_IMAGE
    label = table.format().intProperty(_LABEL)
    return label + _BOX_WIDTH - _BOX_IMAGE if label else _BOX_WIDTH - _BOX_VALUE


def _fit_infobox(table):
    """Size an infobox and its pictures; it widens to hold pictures dragged larger."""
    fmt = table.format()
    chosen, label = fmt.intProperty(_BOXWIDTH), fmt.intProperty(_LABEL)
    pictures = [(picture, _box_margin(table, spanning), spanning)
                for cell, _, spanning in _cells(table) for picture in _pictures_in(cell)]
    width = chosen or _BOX_WIDTH
    for (_, _, picture), margin, spanning in pictures:
        if dragged := picture.intProperty(_WIDTH):
            width = max(width, min(dragged, max(_WIDEST[spanning], chosen - margin)) + margin)
    fmt.setWidth(QTextLength(QTextLength.Type.FixedLength, width))
    fmt.setColumnWidthConstraints(_constraints([min(label, width - 64), 0] if label else []))
    if fmt != table.format():
        table.setFormat(fmt)
    for picture, margin, spanning in pictures:
        room = max(48, width - margin)
        # A picture across the box follows its width; one beside a label keeps its small default.
        _set_picture(table.document(), picture, {_CAP: room, _MAXWIDTH: room} if spanning else {_CAP: room})


def _insert_box(cursor, side, rows, width=0, label=0):
    fmt = QTextTableFormat()
    fmt.setPosition(_SIDE[side])
    fmt.setWidth(QTextLength(QTextLength.Type.FixedLength, _BOX_WIDTH))
    if width:
        fmt.setProperty(_BOXWIDTH, max(160, min(width, 600)))
    if label:
        fmt.setProperty(_LABEL, max(40, min(label, 536)))
    fmt.setBorder(1)
    fmt.setBorderStyle(QTextFrameFormat.BorderStyle.BorderStyle_Solid)
    fmt.setBorderBrush(_GRID)
    fmt.setCellPadding(6)
    fmt.setCellSpacing(0)
    fmt.setMargin(10)
    table = cursor.insertTable(len(rows), 2, fmt)
    for row, content in enumerate(rows):
        if len(content) == 1:
            table.mergeCells(row, 0, 1, 2)
        for col, text in enumerate(content):
            _insert_markdown(table.cellAt(row, col).firstCursorPosition(), text,
                             width=_BOX_IMAGE if len(content) == 1 else _BOX_VALUE,
                             bold=len(content) == 2 and col == 0)
    _fit_infobox(table)
    return table


def _box_markdown(table):
    side = "Left" if table.format().position() == QTextFrameFormat.Position.FloatLeft else "Right"
    sizes = (("width", table.format().intProperty(_BOXWIDTH)), ("label", table.format().intProperty(_LABEL)))
    sizes = "".join(f";{name}={value}" for name, value in sizes if value)
    parts = [f"<!--wiki:infobox={side}{sizes}-->"]
    for row in range(table.rows()):
        cell = table.cellAt(row, 0)
        if cell.columnSpan() > 1:
            text = _cell(cell)
            parts.append(text if _FACT.fullmatch(text) else _sentence_line(text))
            continue
        key = re.sub(rf"({_TOKEN})|:", lambda m: m[1] or "&#58;", _cell(cell, header=True))
        parts.append(f"{key}: {_cell(table.cellAt(row, 1))}")
    parts.append("<!--/wiki-->")
    return "\n".join(parts)


def _insert_infoboxes(doc, boxes):
    hits = []
    block = doc.begin()
    while block.isValid():
        match = _SENTINEL.fullmatch(block.text())
        if match:
            hits.append((block.position(), block.position() + len(block.text()), int(match[1])))
        block = block.next()
    for start, end, index in reversed(hits):
        side, body, sizes = boxes[index]
        rows = _box_rows(body)
        cursor = QTextCursor(doc)
        cursor.setPosition(start)
        cursor.setPosition(end, QTextCursor.MoveMode.KeepAnchor)
        cursor.removeSelectedText()
        if not rows:
            continue
        _insert_box(cursor, side, rows, **sizes)


def _restore_columns(doc):
    for table in doc.rootFrame().childFrames():
        cursor = table.cellAt(0, 0).firstCursorPosition()
        match = _COLUMNS.match(cursor.block().text())
        if not match:
            continue
        cursor.setPosition(cursor.position() + match.end(), QTextCursor.MoveMode.KeepAnchor)
        cursor.removeSelectedText()
        fmt = table.format()
        widths = [max(24, min(int(width), 1200)) if int(width) else 0 for width in match[1].split(",")]
        fmt.setColumnWidthConstraints(_constraints((widths + [0] * table.columns())[:table.columns()]))
        table.setFormat(fmt)
        _fit_table(table)


def _parse(text):
    # Never lay out an untrusted native image, even in an insertion fragment.
    doc = _Document()
    doc.setLayoutEnabled(False)
    text, boxes = _extract_infoboxes(text)
    text = _ASSET.sub(lambda m: f"![{_alt_text(m[1])}]({m[2]})", text)
    try:
        drawing = canvas.BLOCK.search(text) if canvas.load(text) is not None else None
    except ValueError:
        drawing = None  # Show a damaged canvas block as written.
    if drawing:
        text = f"{text[:drawing.start()]}\n\n![Canvas]({_CANVAS})\n\n{text[drawing.end():]}"
    doc.setMarkdown(text, _FEATURE.MarkdownDialectGitHub | _FEATURE.MarkdownNoHTML)
    block = doc.begin()
    replacements = []
    while block.isValid():
        level = block.blockFormat().intProperty(_PROP.BlockQuoteLevel)
        if level:
            QTextCursor(block).mergeBlockFormat(_quote_format(level))
        for run in _runs(block):
            fmt = run.charFormat()
            if fmt.isImageFormat():
                fmt.setObjectType(_IMAGE)
                if drawing and fmt.toImageFormat().name() == _CANVAS:
                    fmt.setProperty(_DRAWING, drawing[0].rstrip())
                    fmt.setProperty(_MAXWIDTH, 860)
                replacements.append((run.position(), run.length(), fmt))
            elif fmt.anchorHref().lower().startswith(("http://", "https://")):
                # Qt's GitHub dialect also creates anchors for bare addresses.
                href = fmt.anchorHref()
                if href in (run.text(), "http://" + run.text()) and f"[{run.text()}]({href})" not in text:
                    fmt.setAnchor(False)
                    fmt.clearProperty(_PROP.AnchorHref)
                    fmt.clearForeground()
                    replacements.append((run.position(), run.length(), fmt))
        block = block.next()
    cursor = QTextCursor(doc)
    for pos, length, fmt in replacements:
        cursor.setPosition(pos)
        cursor.setPosition(pos + length, QTextCursor.MoveMode.KeepAnchor)
        cursor.setCharFormat(fmt)
    for table in doc.rootFrame().childFrames():
        fmt = table.format()
        fmt.setBorderStyle(QTextFrameFormat.BorderStyle.BorderStyle_Solid)
        fmt.setBorderBrush(_GRID)
        table.setFormat(fmt)
        # Qt's parser adds an empty line to the first cell of a table that follows a quote.
        cell = table.cellAt(0, 0)
        cursor = cell.firstCursorPosition()
        if not cursor.block().text() and cursor.block() != cell.lastCursorPosition().block():
            cursor.deleteChar()
            bold = QTextCharFormat()
            bold.setFontWeight(700)  # The parser also misses the header's bold.
            cursor.setPosition(cell.lastCursorPosition().position(), QTextCursor.MoveMode.KeepAnchor)
            cursor.mergeCharFormat(bold)
    if "<!--wiki:columns=" in text:
        _restore_columns(doc)
    if "<!--wiki:" in text:
        block = doc.begin()
        while block.isValid():
            _restore_styles(block)
            block = block.next()
    if boxes:
        _insert_infoboxes(doc, boxes)
    doc.clearUndoRedoStacks()
    doc.setModified(False)
    return doc


def _escape(text):
    return re.sub(r"([\\`*_\[\]|])", r"\\\1", text)


def _inline(block, header=False):
    parts = []
    if block.blockFormat().indent():
        parts.append(f"<!--wiki:indent={block.blockFormat().indent()}-->")
    for name in ("Center", "Right"):
        if block.blockFormat().alignment() & _ALIGN[name]:
            parts.append(f"<!--wiki:align={name}-->")
    for run in _runs(block):
        fmt = run.charFormat()
        raw = run.text()
        if fmt.objectType() == _IMAGE and fmt.stringProperty(_DRAWING):
            parts.append(f"\n{fmt.stringProperty(_DRAWING)}\n")
            continue
        if fmt.objectType() == _IMAGE:
            alt = _alt_text(fmt.stringProperty(_PROP.ImageAltText))
            text = f"![{alt}]({fmt.stringProperty(_PROP.ImageName)})" * len(raw)
        elif fmt.fontFixedPitch():
            ticks = "`" * (1 + max(map(len, re.findall("`+", raw)), default=0))
            pad = " " if "`" in raw else ""
            text = ticks + pad + raw + pad + ticks
        else:
            text = _escape(raw)
            bold = fmt.fontWeight() >= 700 and not header
            marker = "**" * bold + "*" * fmt.fontItalic()
            if marker and text.strip():
                text = re.sub(r"^(\s*)(.*?)(\s*)$", rf"\1{marker}\2{marker}\3", text)
            if fmt.fontStrikeOut():
                text = f"~~{text}~~"
        if fmt.anchorHref():
            text = f"[{text}]({fmt.anchorHref()})"
        parts.append(_styled(text, fmt))
    return "".join(parts).strip("\n")


def _cell(cell, header=False):
    first = cell.firstCursorPosition().block()
    last = cell.lastCursorPosition().block()
    values = [_inline(first, header)]
    while first != last:
        first = first.next()
        values.append(_inline(first, header))
    return " ".join(values)


def _markdown(doc):
    # Qt's writer can omit emphasis with the offscreen font backend.
    lines = []
    previous_list = None
    block = doc.begin()
    while block.isValid():
        table = QTextCursor(block).currentTable()
        fmt = block.blockFormat()
        listing = block.textList()
        rule = fmt.hasProperty(_PROP.BlockTrailingHorizontalRulerWidth)
        if not (table or listing or rule or block.text() or fmt.headingLevel()
                or fmt.hasProperty(_PROP.BlockCodeFence) or fmt.intProperty(_PROP.BlockQuoteLevel)):
            # Qt pads tables with empty paragraphs, which Markdown would ignore anyway.
            block = block.next()
            continue
        nested = listing and previous_list and max(listing.format().indent(), previous_list.format().indent()) > 1
        if lines and (not listing or listing != previous_list and not nested):
            lines.append("")
        previous_list = listing
        if rule:
            lines.append("---")
            block = block.next()
            continue
        if table and table.format().position() != QTextFrameFormat.Position.InFlow:
            lines.append(_box_markdown(table))
            block = table.lastCursorPosition().block().next()
            continue
        if table:
            widths = _column_widths(table)
            for row in range(table.rows()):
                cells = [_cell(table.cellAt(row, col), row == 0) for col in range(table.columns())]
                if row == 0 and any(widths):
                    cells[0] = f"<!--wiki:columns={','.join(map(str, widths))}-->{cells[0]}"
                lines.append("| " + " | ".join(cells) + " |")
                if row == 0:
                    lines.append("|" + " --- |" * table.columns())
            block = table.lastCursorPosition().block().next()
            continue
        if fmt.hasProperty(_PROP.BlockCodeFence):
            fence = fmt.stringProperty(_PROP.BlockCodeFence) * 3
            lines.append(fence + fmt.stringProperty(_PROP.BlockCodeLanguage))
            while block.isValid() and block.blockFormat().hasProperty(_PROP.BlockCodeFence):
                lines.append(block.text())
                block = block.next()
            lines.append(fence)
            continue
        level = fmt.headingLevel()
        prefix = "> " * fmt.intProperty(_PROP.BlockQuoteLevel)
        if listing:
            ordered = listing.format().style() == QTextListFormat.Style.ListDecimal
            prefix += "    " * max(0, listing.format().indent() - 1)
            prefix += f"{listing.itemNumber(block) + 1}. " if ordered else "- "
            prefix += {QTextBlockFormat.MarkerType.Checked: "[x] ",
                       QTextBlockFormat.MarkerType.Unchecked: "[ ] "}.get(fmt.marker(), "")
        if level:
            prefix += "#" * level + " "
        lines.append(prefix + _inline(block, bool(level)))
        block = block.next()
    return "\n".join(lines).strip("\n")


class _Edit(QTextEdit):
    follow = pyqtSignal(str)
    extendMenu = pyqtSignal(QMenu)
    zoomRequested = pyqtSignal(int)
    imagesPasted = pyqtSignal(list)

    def __init__(self, source=False):
        super().__init__()
        self.markdown_source = source
        self.pages = {}  # Page IDs and titles offered after typing [[.
        self.setAcceptRichText(False)
        self.setAcceptDrops(False)
        self.suggestions = QListWidget(self)
        self.suggestions.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.suggestions.itemClicked.connect(self._complete)
        self.suggestions.hide()
        self.page_scale = 1.0
        # Qt borrows this device for layout metrics; it must outlive the layout.
        self._metrics = QImage(1, 1, QImage.Format.Format_RGB32)
        self._wheel_delta = 0
        self.spelling_on = True
        self._marks = []  # (cursor, word) for each underlined word.
        self._typed_at = -1
        self._checking = QTimer(self)
        self._checking.setSingleShot(True)
        self._checking.setInterval(300)
        self._checking.timeout.connect(self.check_spelling)
        self.textChanged.connect(self._typed)
        self.cursorPositionChanged.connect(self._checking.start)
        self.verticalScrollBar().valueChanged.connect(lambda: self._checking.start())

    def _typed(self):
        self._typed_at = self.textCursor().position()
        self._checking.start()

    def showEvent(self, event):
        self._checking.start()
        super().showEvent(event)

    def check_spelling(self):
        """Wavy underlines that never touch the text itself."""
        self._checking.stop()
        self._marks = []
        if self.spelling_on and not self.isReadOnly() and spelling.speller().checker:
            self._marks = list(self._misspellings(spelling.speller()))
        selections = []
        for cursor, _ in self._marks:
            selection = QTextEdit.ExtraSelection()
            selection.cursor = cursor
            fmt = QTextCharFormat()
            fmt.setUnderlineStyle(QTextCharFormat.UnderlineStyle.WaveUnderline)
            fmt.setUnderlineColor(QColor("#e5484d"))
            selection.format = fmt
            selections.append(selection)
        self.setExtraSelections(selections)

    def _misspellings(self, speller):
        doc, caret = self.document(), self.textCursor()
        first, last = 0, doc.blockCount() - 1
        if doc.blockCount() > 2000:  # Very long pages are checked around what is showing.
            first = max(0, self.cursorForPosition(QPoint(0, 0)).blockNumber() - 100)
            last = self.cursorForPosition(QPoint(0, self.viewport().height())).blockNumber() + 100
        fenced, block = False, doc.begin()
        while block.isValid() and block.blockNumber() <= last:
            text = block.text()
            if self.markdown_source and text.lstrip().startswith("```"):
                fenced = not fenced
            elif (block.blockNumber() >= first and not fenced
                  and not block.blockFormat().hasProperty(_PROP.BlockCodeFence)):
                if not self.markdown_source:
                    text = "".join(" " * len(run.text()) if run.charFormat().fontFixedPitch() else run.text()
                                   for run in _runs(block))
                text = _NOT_PROSE.sub(lambda match: " " * len(match[0]), text)
                for match in spelling.WORD.finditer(text):
                    if not speller.misspelled(match[0]):
                        continue
                    # Qt positions count UTF-16 units; the word itself is plain ASCII or an apostrophe.
                    start = block.position() + len(block.text()[:match.start()].encode("utf-16-le")) // 2
                    end = start + len(match[0])
                    if end == self._typed_at == caret.position() and not caret.hasSelection():
                        continue  # Still being typed.
                    cursor = QTextCursor(doc)
                    cursor.setPosition(start)
                    cursor.setPosition(end, QTextCursor.MoveMode.KeepAnchor)
                    yield cursor, match[0]
            block = block.next()

    def _spelling_menu(self, menu, position):
        found = next(((cursor, word) for cursor, word in self._marks
                      if cursor.selectionStart() <= position <= cursor.selectionEnd()), None)
        if not found or not menu.actions():
            return
        cursor, word = found
        first = menu.actions()[0]
        speller = spelling.speller()

        def add(label, action=None):
            item = QAction(label, menu)
            item.setEnabled(bool(action))
            if action:
                item.triggered.connect(lambda checked=False: action())
            menu.insertAction(first, item)

        suggestions = speller.suggest(word)
        for suggestion in suggestions:
            add(suggestion, partial(cursor.insertText, suggestion))
        if not suggestions:
            add("No suggestions")
        add(f"Add “{word}” to dictionary", lambda: (speller.add(word), self.check_spelling()))
        add(f"Ignore “{word}”", lambda: (speller.ignore(word), self.check_spelling()))
        menu.insertSeparator(first)

    def wheelEvent(self, event):
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier and event.angleDelta().y():
            self._wheel_delta += event.angleDelta().y()
            steps = int(self._wheel_delta / 120)
            if steps:
                self._wheel_delta -= steps * 120
                self.zoomRequested.emit(steps)
            event.accept()
        else:
            self._wheel_delta = 0
            super().wheelEvent(event)

    def paintEvent(self, event):
        # Draw behind the text so selections, explicit highlights and images stay intact.
        painter = QPainter(self.viewport())
        accent = self.palette().highlight().color()
        shade = QColor(accent)
        shade.setAlpha(32)
        boxes = self._shade_tables(painter)
        layout = self.document().documentLayout()
        block = self.cursorForPosition(QPoint(0, 0)).block()
        scroll = self.verticalScrollBar().value()
        while block.isValid():
            rect = layout.blockBoundingRect(block).translated(0, -scroll).toRect()
            if rect.top() > self.viewport().height():
                break
            fmt = block.blockFormat()
            if block.isVisible() and fmt.intProperty(_PROP.BlockQuoteLevel):
                rect.setLeft(int(fmt.leftMargin() + fmt.indent() * self.document().indentWidth()) - 16)
                rect.setRight(self.viewport().width() - 6)
                rect.adjust(0, -4, 0, 4)
                for box, on_right in boxes:  # Keep the shading out from behind an infobox.
                    if rect.top() < box.bottom() and rect.bottom() > box.top():
                        if on_right:
                            rect.setRight(min(rect.right(), int(box.left()) - 12))
                        else:
                            rect.setLeft(max(rect.left(), int(box.right()) + 3))
                painter.fillRect(rect, shade)
                rect.setWidth(4)
                painter.fillRect(rect, accent)
            block = block.next()
        painter.end()
        super().paintEvent(event)

    def table_lines(self, table):
        """Viewport x of each column line (None if no row shows it), and the table's top and bottom."""
        layout = self.document().documentLayout()
        scroll = QPointF(self.horizontalScrollBar().value(), self.verticalScrollBar().value())
        pad = table.format().cellPadding() * self.page_scale
        left = pad + self.page_scale  # From a cell's text to the line before it.

        def rect(cursor):
            return layout.blockBoundingRect(cursor.block()).translated(-scroll)

        first = rect(table.cellAt(0, 0).firstCursorPosition())
        last = rect(table.cellAt(0, table.columns() - 1).firstCursorPosition())
        xs = [first.left() - left, *[None] * (table.columns() - 1), last.right() + pad]
        bottom = first.bottom()
        for cell, column, _ in _cells(table):
            if column and xs[column] is None:
                xs[column] = rect(cell.firstCursorPosition()).left() - left
            bottom = max(bottom, rect(cell.lastCursorPosition()).bottom())
        return xs, first.top() - pad, bottom + pad

    def _shade_tables(self, painter):
        """Tint header rows and infobox labels; return each infobox's area and whether it floats right."""
        layout = self.document().documentLayout()
        scroll = QPointF(self.horizontalScrollBar().value(), self.verticalScrollBar().value())
        visible = QRectF(self.viewport().rect()).translated(scroll)
        boxes = []
        def rect(row, column):
            return layout.blockBoundingRect(table.cellAt(row, column).firstCursorPosition().block())

        for table in self.document().rootFrame().childFrames():
            if (not table.firstCursorPosition().block().isVisible()  # Folded away.
                    or not layout.frameBoundingRect(table).adjusted(-32, -32, 32, 32).intersects(visible)):
                continue
            pad = table.format().cellPadding() * self.page_scale

            def top_of(row):
                return min(rect(row, column).top() for column in range(table.columns())) - scroll.y() - pad

            if not _is_box(table):
                # Only the header row is measured, so long tables stay quick to scroll.
                left = rect(0, 0).left() - scroll.x() - pad - self.page_scale
                right = rect(0, table.columns() - 1).right() - scroll.x() + pad
                last = (top_of(1) - self.page_scale if table.rows() > 1
                        else rect(0, 0).bottom() - scroll.y() + pad)
                painter.fillRect(QRectF(left, top_of(0), right - left, last - top_of(0)), _SHADE)
                continue
            xs, top, bottom = self.table_lines(table)
            on_right = table.format().position() == QTextFrameFormat.Position.FloatRight
            boxes.append((QRectF(xs[0], top, xs[-1] - xs[0], bottom - top), on_right))
            for row in range(table.rows()):
                if table.cellAt(row, 0).columnSpan() > 1:
                    continue
                # Down to the next row's line, so the tint fills the cell exactly.
                first = top_of(row)
                last = top_of(row + 1) - self.page_scale if row + 1 < table.rows() else bottom
                painter.fillRect(QRectF(xs[0], first, xs[1] - xs[0], last - first), _SHADE)
        return boxes

    def set_zoom(self, steps):
        self.page_scale = 1 + steps / 10
        with QSignalBlocker(self):
            self._scale_document(self.document())

    def _scale_document(self, doc):
        # Scale point sizes and spacing without changing text formats or undo history.
        doc.setProperty("pageScale", self.page_scale)
        self._metrics.setDotsPerMeterX(round(self.logicalDpiX() * self.page_scale / 0.0254))
        self._metrics.setDotsPerMeterY(round(self.logicalDpiY() * self.page_scale / 0.0254))
        doc.documentLayout().setPaintDevice(self._metrics if self.page_scale != 1 else None)
        doc.markContentsDirty(0, doc.characterCount())

    def render(self, text, images):
        self.images = images
        doc = _parse(text)
        doc.setParent(self)
        doc.setDefaultFont(self.font())
        doc.documentLayout().registerHandler(_IMAGE, images)
        if not self.markdown_source:
            # A little air between lines. Extra distance, unlike a percentage, leaves picture lines alone.
            spacing = QTextBlockFormat()
            spacing.setLineHeight(4, QTextBlockFormat.LineHeightTypes.LineDistanceHeight.value)
            cursor = QTextCursor(doc)
            cursor.select(QTextCursor.SelectionType.Document)
            cursor.mergeBlockFormat(spacing)
            doc.clearUndoRedoStacks()
            doc.setModified(False)
        self._scale_document(doc)
        doc.setLayoutEnabled(True)
        self.blockSignals(True)
        self.setDocument(doc)
        self.blockSignals(False)
        self._marks, self._typed_at = [], -1
        self._checking.start()

    def _typed_link(self):
        cursor = self.textCursor()
        if cursor.hasSelection() or cursor.charFormat().fontFixedPitch():
            return None
        cursor.setPosition(cursor.block().position(), QTextCursor.MoveMode.KeepAnchor)
        return re.search(r"\[\[([^\[\]]{0,80})$", cursor.selectedText())

    def _suggest(self):
        match = None if self.isReadOnly() or not self.pages else self._typed_link()
        query = match[1].casefold() if match else ""
        hits = sorted((not title.casefold().startswith(query), title.casefold(), key, title)
                      for key, title in self.pages.items() if query in title.casefold()) if match else []
        self.suggestions.clear()
        for *_, key, title in hits[:12]:
            item = QListWidgetItem(title, self.suggestions)
            item.setData(Qt.ItemDataRole.UserRole, key)
        if not hits:
            self.suggestions.hide()
            return
        self.suggestions.setCurrentRow(0)
        height = self.suggestions.sizeHintForRow(0) * min(len(hits), 8) + 16
        below = self.viewport().mapTo(self, self.cursorRect().bottomLeft())
        x = max(0, min(below.x(), self.width() - 300))
        y = below.y() + 4
        if y + height > self.height():
            y = max(0, below.y() - self.cursorRect().height() - height - 4)
        self.suggestions.setGeometry(x, y, 300, height)
        self.suggestions.show()
        self.suggestions.raise_()

    def _complete(self):
        item, match = self.suggestions.currentItem(), self._typed_link()
        self.suggestions.hide()
        if not item or not match:
            return
        key, title = item.data(Qt.ItemDataRole.UserRole), item.text()
        cursor = self.textCursor()
        cursor.beginEditBlock()
        # Qt counts UTF-16 units, so emoji in the typed text take two.
        cursor.setPosition(cursor.position() - len(match[0].encode("utf-16-le")) // 2,
                           QTextCursor.MoveMode.KeepAnchor)
        if self.markdown_source:
            label = re.sub(r"([\\\[\]])", r"\\\1", title)
            cursor.insertText(f"[{label}](wiki:{key})")
        else:
            plain = QTextCharFormat(cursor.charFormat())
            link = QTextCharFormat(plain)
            link.setAnchor(True)
            link.setAnchorHref(f"wiki:{key}")
            link.setForeground(self.palette().link())
            cursor.insertText(title, link)
            cursor.setCharFormat(plain)
        cursor.endEditBlock()
        self.setTextCursor(cursor)
        if not self.markdown_source:
            self.setCurrentCharFormat(plain)

    def keyPressEvent(self, event):
        if self.suggestions.isVisible():
            key, row = event.key(), self.suggestions.currentRow()
            if key in (Qt.Key.Key_Up, Qt.Key.Key_Down):
                step = 1 if key == Qt.Key.Key_Down else -1
                self.suggestions.setCurrentRow((row + step) % self.suggestions.count())
                return
            if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Tab):
                self._complete()
                return
            if key == Qt.Key.Key_Escape:
                self.suggestions.hide()
                return
        super().keyPressEvent(event)
        if event.text() or self.suggestions.isVisible():
            self._suggest()

    def mousePressEvent(self, event):
        self.suggestions.hide()
        super().mousePressEvent(event)

    def focusOutEvent(self, event):
        if not self.suggestions.underMouse():
            self.suggestions.hide()
        super().focusOutEvent(event)

    def canInsertFromMimeData(self, source):
        return bool(self._pictures(source)) or super().canInsertFromMimeData(source)

    def _pictures(self, source):
        """Image files or a copied bitmap on the clipboard."""
        if self.isReadOnly():
            return []
        if source.hasUrls():
            paths = [url.toLocalFile() for url in source.urls() if url.isLocalFile()]
            images = [p for p in paths if p.lower().endswith((".png", ".jpg", ".jpeg"))]
            return images if len(images) == len(source.urls()) else []
        if source.hasImage() and not source.hasText():
            return [QImage(source.imageData())]
        return []

    def insertFromMimeData(self, source):
        if pictures := self._pictures(source):
            self.imagesPasted.emit(pictures)
        elif source.hasFormat("text/plain") and not self.isReadOnly():
            self.insertPlainText(source.text())

    def contextMenuEvent(self, event):
        if event.reason() == QContextMenuEvent.Reason.Mouse:
            hit = self.cursorForPosition(event.pos())
            cursor = self.textCursor()
            if not cursor.selectionStart() <= hit.position() <= cursor.selectionEnd():
                self.setTextCursor(hit)
        menu = self.createStandardContextMenu()
        self.extendMenu.emit(menu)
        if event.reason() == QContextMenuEvent.Reason.Mouse:
            self._spelling_menu(menu, self.cursorForPosition(event.pos()).position())
        else:
            self._spelling_menu(menu, self.textCursor().position())
        menu.exec(event.globalPos())
        menu.deleteLater()

    def mouseReleaseEvent(self, event):
        href = self.anchorAt(event.position().toPoint())
        super().mouseReleaseEvent(event)
        if not href or event.button() != Qt.MouseButton.LeftButton or self.textCursor().hasSelection():
            return
        match = re.fullmatch("wiki:" + _ID, href)
        if match:
            self.follow.emit(match[1])
            return
        url = _web_url(href)
        if url is None:
            return
        box = QMessageBox(self)
        box.setWindowTitle("Open web link")
        box.setTextFormat(Qt.TextFormat.PlainText)
        box.setText("Open this address in your default browser?\n\n" + bytes(url.toEncoded()).decode("ascii"))
        box.setStandardButtons(QMessageBox.StandardButton.Open | QMessageBox.StandardButton.Cancel)
        box.setDefaultButton(QMessageBox.StandardButton.Cancel)
        if box.exec() == QMessageBox.StandardButton.Open and not QDesktopServices.openUrl(url):
            QMessageBox.warning(self, "Web link", "Could not open the default browser.")


class _Visual(_Edit):
    """The Visual editor, where pictures, tables and infoboxes are resized by dragging."""

    images = None
    _HANDLE = 14

    def __init__(self):
        super().__init__()
        self._hover = None  # Document position of the picture under the mouse.
        self._drag = None  # (mouse start, rectangle start, new width) while resizing a picture.
        self._table = None  # (first position, grip, column) of the table under the mouse.
        self._table_drag = None  # (mouse start x, distance moved) while resizing a table.
        self._menu_picture = self._menu_table = None
        self.viewport().setMouseTracking(True)
        self.textChanged.connect(self._forget_hover)
        self.extendMenu.connect(self._size_menu)

    def render(self, text, images):
        self._forget_hover()
        super().render(text, images)
        self.document().contentsChange.connect(self._changed)

    def _forget_hover(self):
        self._hover = self._drag = self._table = self._table_drag = None
        self.viewport().update()

    def _format_at(self, position):
        cursor = QTextCursor(self.document())
        cursor.setPosition(position + 1)
        return cursor.charFormat()

    def picture_rect(self, position):
        """Where the picture at this document position is drawn, in viewport coordinates."""
        doc = self.document()
        block = doc.findBlock(position)
        line = block.layout().lineForTextPosition(position - block.position())
        if not line.isValid():
            return QRectF()
        size = self.images.intrinsicSize(doc, position, self._format_at(position))
        corner = doc.documentLayout().blockBoundingRect(block).topLeft()
        x = line.cursorToX(position - block.position())[0]
        rect = QRectF(corner + QPointF(x, line.y() + line.ascent() - size.height()), size)
        return rect.translated(-self.horizontalScrollBar().value(), -self.verticalScrollBar().value())

    def _picture_at(self, point):
        if self.isReadOnly():
            return None
        doc = self.document()
        hit = doc.documentLayout().hitTest(point + QPointF(self.horizontalScrollBar().value(),
                                                           self.verticalScrollBar().value()),
                                           Qt.HitTestAccuracy.ExactHit)
        for position in (hit, hit - 1):  # The right half of a picture hits the position after it.
            if position >= 0 and doc.characterAt(position) == "\ufffc":
                fmt = self._format_at(position)
                if (fmt.objectType() == _IMAGE and not fmt.stringProperty(_DRAWING)
                        and not self.images.image(fmt).isNull() and self.picture_rect(position).contains(point)):
                    return position
        return None

    def _handle(self, rect):
        return QRectF(rect.right() - self._HANDLE, rect.bottom() - self._HANDLE, self._HANDLE, self._HANDLE)

    def _widest(self, position):
        cursor = QTextCursor(self.document())
        cursor.setPosition(position)
        table = cursor.currentTable()
        if table and _is_box(table):
            spanning = table.cellAt(cursor).columnSpan() > 1
            return max(_WIDEST[spanning], table.format().intProperty(_BOXWIDTH) - _box_margin(table, spanning))
        return max(64, min(1600, int((self.viewport().width() - 24) / self.page_scale)))

    def set_picture_width(self, position, width):
        """Resize as one undo step; a width of 0 restores the default size."""
        cursor = QTextCursor(self.document())
        cursor.setPosition(position)
        cursor.setPosition(position + 1, QTextCursor.MoveMode.KeepAnchor)
        fmt = cursor.charFormat()
        if width:
            fmt.setProperty(_WIDTH, width)
        else:
            fmt.clearProperty(_WIDTH)
        cursor.beginEditBlock()
        cursor.setCharFormat(fmt)
        table = cursor.currentTable()
        if table and _is_box(table):
            _fit_infobox(table)
        elif table:
            widths, column = _column_widths(table), table.cellAt(cursor).column()
            if widths[column]:  # A dragged column widens with its picture.
                widths[column] = max(widths[column], width + _cell_margin(table))
                fmt = table.format()
                fmt.setColumnWidthConstraints(_constraints(widths))
                table.setFormat(fmt)
            _fit_table(table)
        cursor.endEditBlock()

    def set_column_widths(self, table, widths):
        """Resize table columns as one undo step; no widths fits them to their content again."""
        cursor = table.firstCursorPosition()
        cursor.beginEditBlock()
        fmt = table.format()
        if widths:
            fmt.setColumnWidthConstraints(_constraints(widths))
        else:
            fmt.clearColumnWidthConstraints()
        table.setFormat(fmt)
        for cell, column, _ in _cells(table):
            room = widths[column] - _cell_margin(table) if widths and widths[column] else 0
            for picture in _pictures_in(cell):
                if room > 0 and picture[2].intProperty(_WIDTH) > room:  # A dragged picture shrinks too.
                    _set_picture(self.document(), picture, {_WIDTH: room})
        _fit_table(table)
        cursor.endEditBlock()

    def set_box_sizes(self, table, width, label):
        """Resize an infobox and its label column as one undo step; 0 restores a default."""
        cursor = table.firstCursorPosition()
        cursor.beginEditBlock()
        fmt = table.format()
        for key, value in ((_BOXWIDTH, width), (_LABEL, label)):
            fmt.setProperty(key, value) if value else fmt.clearProperty(key)
        table.setFormat(fmt)
        if width or label:  # Dragged pictures shrink with the box.
            for cell, _, spanning in _cells(table):
                room = max(48, (width or _BOX_WIDTH) - _box_margin(table, spanning))
                for picture in _pictures_in(cell):
                    if picture[2].intProperty(_WIDTH) > room:
                        _set_picture(self.document(), picture, {_WIDTH: room})
        _fit_infobox(table)
        cursor.endEditBlock()

    def _corner(self, table, xs, bottom):
        x = xs[0] if table.format().position() == QTextFrameFormat.Position.FloatRight else xs[-1]
        return QRectF(x - self._HANDLE / 2, bottom - self._HANDLE / 2, self._HANDLE, self._HANDLE)

    def _table_at(self, point):
        """(first position, grip, column) of the table under the mouse; grip is None away from its lines."""
        if self.isReadOnly():
            return None
        layout = self.document().documentLayout()
        scrolled = point + QPointF(self.horizontalScrollBar().value(), self.verticalScrollBar().value())
        for table in self.document().rootFrame().childFrames():
            # Skip measuring tables that are nowhere near; Qt's frame box sits slightly off the drawn lines.
            if not layout.frameBoundingRect(table).adjusted(-32, -32, 32, 32).contains(scrolled):
                continue
            xs, top, bottom = self.table_lines(table)
            box = _is_box(table)
            corner = self._corner(table, xs, bottom).contains(point)
            if not corner and not (xs[0] - 5 <= point.x() <= xs[-1] + 5 and top <= point.y() <= bottom + 5):
                continue
            first = table.firstPosition()
            if corner:
                return first, "box" if box else "all", 0
            if box:
                edge = xs[0] if table.format().position() == QTextFrameFormat.Position.FloatRight else xs[-1]
                if abs(point.x() - edge) <= 5:
                    return first, "box", 0
                cell = table.cellAt(self.cursorForPosition(point.toPoint()))
                if xs[1] is not None and abs(point.x() - xs[1]) <= 4 and cell.isValid() and cell.columnSpan() == 1:
                    return first, "label", 0
            else:
                for column in range(table.columns()):
                    if abs(point.x() - xs[column + 1]) <= 4:
                        return first, "column", column
            return first, None, 0
        return None

    def _table_by(self, position):
        cursor = QTextCursor(self.document())
        cursor.setPosition(position)
        return cursor.currentTable()

    def _dragged_size(self, table, moved):
        """The new width or column widths after the grip moved this many unscaled pixels."""
        _, grip, column = self._table
        xs = self.table_lines(table)[0]
        width = int(table.format().width().rawValue())
        if grip == "box":
            if table.format().position() == QTextFrameFormat.Position.FloatRight:
                moved = -moved
            return max(160, min(round(width + moved), 600))
        if grip == "label":
            return max(40, min(round((xs[1] - xs[0]) / self.page_scale + moved), width - 64))
        measured = [(right - left) / self.page_scale for left, right in zip(xs, xs[1:])]
        if grip == "column":
            widths = _column_widths(table)
            widths[column] = max(24, min(round(measured[column] + moved), 1200))
            return widths
        total = sum(measured)
        factor = max(24 * len(measured), total + moved) / total
        return [max(24, min(round(size * factor), 1200)) for size in measured]

    def _drop_table(self, moved):
        table = self._table_by(self._table[0])
        grip, size = self._table[1], self._dragged_size(table, moved)
        fmt = table.format()
        if grip == "box":
            self.set_box_sizes(table, size, fmt.intProperty(_LABEL))
        elif grip == "label":
            width = int(fmt.width().rawValue())  # Keep a box that a picture had widened.
            self.set_box_sizes(table, width if width != _BOX_WIDTH else fmt.intProperty(_BOXWIDTH), size)
        else:
            self.set_column_widths(table, size)

    def _changed(self, position, removed, added):
        doc = self.document()
        # Pictures, or the frame marks that a resized table reports.
        if any(doc.characterAt(i) in ("\ufffc", "\ufdd0") for i in range(position, position + added)):
            QTimer.singleShot(0, self._relayout)

    def _relayout(self):
        # Qt's partial relayout can leave text overlapping when a float or wrapped picture changes size.
        self.document().markContentsDirty(0, self.document().characterCount())
        self.viewport().update()

    def mousePressEvent(self, event):
        left = event.button() == Qt.MouseButton.LeftButton
        position = self._picture_at(event.position())
        if left and position is not None and self._handle(self.picture_rect(position)).contains(event.position()):
            rect = self.picture_rect(position)
            self._hover, self._drag = position, (event.position(), rect, rect.width())
            return
        table = self._table_at(event.position())
        if left and table and table[1]:
            self._table, self._table_drag = table, (event.position().x(), 0)
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self._drag:
            start, rect, _ = self._drag
            moved = event.position() - start
            # Follow the mouse along the diagonal, so the proportions stay the same.
            width = rect.width() * (1 + (moved.x() * rect.width() + moved.y() * rect.height())
                                    / (rect.width() ** 2 + rect.height() ** 2))
            width = max(32 * self.page_scale, min(width, self._widest(self._hover) * self.page_scale))
            self._drag = start, rect, width
            self.viewport().update()
            return
        if self._table_drag:
            start = self._table_drag[0]
            self._table_drag = start, event.position().x() - start
            self.viewport().update()
            return
        super().mouseMoveEvent(event)
        if event.buttons():
            return
        position = self._picture_at(event.position())
        on_handle = position is not None and self._handle(self.picture_rect(position)).contains(event.position())
        table = None if on_handle else self._table_at(event.position())
        if (position, table) != (self._hover, self._table):
            self._hover, self._table = position, table
            self.viewport().update()
        self.viewport().setCursor(Qt.CursorShape.SizeFDiagCursor if on_handle
                                  else Qt.CursorShape.SizeHorCursor if table and table[1]
                                  else Qt.CursorShape.IBeamCursor)

    def mouseReleaseEvent(self, event):
        if not (self._drag or self._table_drag):
            super().mouseReleaseEvent(event)
            return
        if event.button() != Qt.MouseButton.LeftButton:
            return
        if self._table_drag:
            moved = self._table_drag[1]
            self._table_drag = None
            if abs(moved) >= 1:
                self._drop_table(moved / self.page_scale)
        else:
            _, rect, width = self._drag
            self._drag = None
            if abs(width - rect.width()) >= 1:
                self.set_picture_width(self._hover, round(width / self.page_scale))
        self.viewport().update()

    def keyPressEvent(self, event):
        if (self._drag or self._table_drag) and event.key() == Qt.Key.Key_Escape:
            self._forget_hover()
            return
        super().keyPressEvent(event)

    def leaveEvent(self, event):
        if not (self._drag or self._table_drag):
            self._forget_hover()
        super().leaveEvent(event)

    def contextMenuEvent(self, event):
        self._menu_picture = self._picture_at(QPointF(event.pos()))
        table = self._table_at(QPointF(event.pos()))
        self._menu_table = table[0] if table else None
        super().contextMenuEvent(event)

    def _size_menu(self, menu):
        resets = []
        position = self._menu_picture
        if position is not None and self._format_at(position).intProperty(_WIDTH):
            resets.append(("Reset image size", partial(self.set_picture_width, position, 0)))
        if self._menu_table is not None:
            table = self._table_by(self._menu_table)
            fmt = table.format()
            if _is_box(table):
                if fmt.intProperty(_BOXWIDTH) or fmt.intProperty(_LABEL):
                    resets.append(("Reset infobox size", partial(self.set_box_sizes, table, 0, 0)))
            elif any(_column_widths(table)):
                resets.append(("Reset table size", partial(self.set_column_widths, table, [])))
        if resets:
            menu.addSeparator()
        for label, reset in resets:
            menu.addAction(label).triggered.connect(lambda checked=False, fn=reset: fn())

    def _paint_size(self, painter, size, corner):
        label = f"{size} px"
        box = QRectF(painter.fontMetrics().boundingRect(label)).adjusted(-6, -3, 6, 3)
        box.moveTopLeft(corner + QPointF(4, 4))
        painter.fillRect(box, self.palette().highlight().color())
        painter.setPen(self.palette().highlightedText().color())
        painter.drawText(box, Qt.AlignmentFlag.AlignCenter, label)

    def _paint_table(self, painter):
        """Show the line under the mouse and the corner square, or where a dragged line will go."""
        table = self._table_by(self._table[0])
        if table is None:
            return
        _, grip, column = self._table
        xs, top, bottom = self.table_lines(table)
        mirrored = table.format().position() == QTextFrameFormat.Position.FloatRight
        dragging = self._table_drag is not None
        painter.setPen(QPen(self.palette().highlight().color(), 2,
                            Qt.PenStyle.DashLine if dragging else Qt.PenStyle.SolidLine))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        left, right, size = xs[0], xs[-1], None
        if dragging:
            size = self._dragged_size(table, self._table_drag[1] / self.page_scale)
            if grip == "box":
                width = right - left + (size - table.format().width().rawValue()) * self.page_scale
                left, right = (right - width, right) if mirrored else (left, left + width)
            elif grip == "all":
                size, right = sum(size), left + sum(size) * self.page_scale
        if grip in ("box", "all") and dragging:
            painter.drawRect(QRectF(left, top, right - left, bottom - top))
            self._paint_size(painter, size, QPointF(left, top))
        elif grip:
            if grip == "label":
                x = left + size * self.page_scale if dragging else xs[1]
            elif grip == "column":
                size = size[column] if dragging else None
                x = xs[column] + size * self.page_scale if dragging else xs[column + 1]
            else:
                x = left if mirrored and grip == "box" else right
            painter.drawLine(QPointF(x, top), QPointF(x, bottom))
            if dragging:
                self._paint_size(painter, size, QPointF(x, top))
        if not dragging:
            painter.setPen(QPen(self.palette().highlightedText().color(), 1))
            painter.setBrush(self.palette().highlight().color())
            painter.drawRect(self._corner(table, xs, bottom))

    def paintEvent(self, event):
        super().paintEvent(event)
        if self.isReadOnly() or (self._hover is None and self._table is None):
            return
        painter = QPainter(self.viewport())
        if self._table is not None:
            self._paint_table(painter)
        if self._hover is None:
            painter.end()
            return
        rect = self.picture_rect(self._hover)
        accent = self.palette().highlight().color()
        if self._drag:
            rect.setSize(rect.size() * (self._drag[2] / rect.width()))
            painter.setOpacity(0.6)
            painter.drawImage(rect, self.images.image(self._format_at(self._hover)))
            painter.setOpacity(1)
        painter.setPen(QPen(accent, 2, Qt.PenStyle.DashLine if self._drag else Qt.PenStyle.SolidLine))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRect(rect)
        painter.setPen(QPen(self.palette().highlightedText().color(), 1))
        painter.setBrush(accent)
        painter.drawRect(self._handle(rect))
        if self._drag:
            self._paint_size(painter, round(rect.width() / self.page_scale), rect.topLeft())
        painter.end()


class _ImagePreview(QDialog):
    def __init__(self, parent, image):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setWindowTitle("Image preview")
        self.resize(900, 650)
        layout = QVBoxLayout(self)
        self.view = QGraphicsView()
        scene = QGraphicsScene(self.view)
        scene.addPixmap(QPixmap.fromImage(image))
        self.view.setScene(scene)
        self.view.setDragMode(QGraphicsView.DragMode.ScrollHandDrag)
        self.view.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        layout.addWidget(self.view)
        controls = QHBoxLayout()
        layout.addLayout(controls)
        for label, callback in (("-", lambda: self.view.scale(0.8, 0.8)),
                                ("+", lambda: self.view.scale(1.25, 1.25)),
                                ("100%", self.view.resetTransform), ("Fit", self.fit),
                                ("Close", self.close)):
            button = QPushButton(label)
            button.clicked.connect(callback)
            controls.addWidget(button)

    def fit(self):
        self.view.fitInView(self.view.sceneRect(), Qt.AspectRatioMode.KeepAspectRatio)


_FOLD_GUTTER = 22
_FOLDED, _EXPANDED = "▸", "▾"


def _footnotes(doc, records=None):
    """Number each {{ref: ...}} and {{cite: ...}} and list them under References; return click targets."""
    pattern = QRegularExpression(r"\{\{(?:ref|cite):\s*(.+?)\s*\}\}")
    marks = []
    found = doc.find(pattern)
    while not found.isNull():
        if not (found.blockFormat().hasProperty(_PROP.BlockCodeFence) or found.charFormat().fontFixedPitch()):
            marks.append(found)
        found = doc.find(pattern, found)
    if not marks:
        return {}
    # A library record cited again keeps its number and is listed once.
    numbers, notes, cited = [], [], {}
    for mark in marks:
        text = mark.selectedText()
        opening = re.match(r"\{\{(ref|cite):\s*", text)
        if opening[1] == "cite":
            key = text[len(opening[0]):].removesuffix("}}").strip()
            rid = citations.find(records or {}, key)
            if (rid or key) not in cited:
                notes.append((mark, records[rid] if rid else f"Missing library record: {key}"))
                cited[rid or key] = len(notes)
            numbers.append(cited[rid or key])
            continue
        inner = QTextCursor(doc)
        inner.setPosition(mark.selectionStart() + len(opening[0]))
        inner.setPosition(mark.selectionEnd() - len(re.search(r"\s*\}\}$", text)[0]),
                          QTextCursor.MoveMode.KeepAnchor)
        notes.append((mark, inner.selection()))
        numbers.append(len(notes))

    def link(href):
        fmt = QTextCharFormat()
        fmt.setAnchor(True)
        fmt.setAnchorHref(href)
        fmt.setForeground(QApplication.palette().link())
        return fmt

    for number, mark in zip(numbers, marks):
        fmt = link(f"cite:{number}")
        fmt.setVerticalAlignment(_VERTICAL.AlignSuperScript)
        mark.insertText(f"[{number}]", fmt)

    levels, block = [], doc.begin()
    while block.isValid():
        levels.append(block.blockFormat().headingLevel())
        block = block.next()
    paragraph, heading = QTextBlockFormat(), QTextCharFormat()
    paragraph.setHeadingLevel(min(filter(None, levels), default=2))
    paragraph.setTopMargin(18)
    heading.setFontWeight(700)
    heading.setProperty(_PROP.FontSizeAdjustment, 2)
    end = QTextCursor(doc)
    end.movePosition(QTextCursor.MoveOperation.End)
    end.insertBlock(paragraph, heading)
    end.insertText("References", heading)
    targets = {}
    for number, (mark, note) in enumerate(notes, 1):
        end.insertBlock(QTextBlockFormat(), QTextCharFormat())
        targets[f"cite:{number}"] = end.position()
        targets[f"back:{number}"] = mark.position() - 1
        end.insertText(f"{number}. ", QTextCharFormat())
        end.insertText("↑", link(f"back:{number}"))
        end.insertText(" ", QTextCharFormat())
        if isinstance(note, str):
            end.insertText(note, QTextCharFormat())
        elif isinstance(note, dict):
            for text, italic, address in citations.reference(note):
                fmt = link(address) if address else QTextCharFormat()
                fmt.setFontItalic(italic)
                end.insertText(text, fmt)
        else:
            end.insertFragment(note)
    return targets


class Viewer(_Edit):
    preview = None  # Returns the tooltip for a linked page.
    records = None  # The research library, for {{cite: ...}} markers.

    def __init__(self):
        super().__init__()
        self.setReadOnly(True)
        self.setFrameShape(QTextEdit.Shape.NoFrame)
        self.setPlaceholderText("This page is empty. Choose Edit to start writing.")
        self.citations = {}

    def viewportEvent(self, event):
        if event.type() == QEvent.Type.ToolTip:
            match = re.fullmatch("wiki:" + _ID, self.anchorAt(event.pos()))
            text = self.preview(match[1]) if match and self.preview else ""
            if text:
                QToolTip.showText(event.globalPos(), text, self)
            else:
                QToolTip.hideText()
            return True
        return super().viewportEvent(event)

    def render(self, text, images):
        # Reserve a left gutter on each heading for its fold triangle; folds reset on reload.
        super().render(text, images)
        doc = self.document()
        self._collapsed = {}  # Original formats of the tables hidden by folds.
        self.citations = _footnotes(doc, self.records)
        cursor = QTextCursor(doc)
        block = doc.begin()
        while block.isValid():
            if block.blockFormat().headingLevel():
                fmt = block.blockFormat()
                fmt.setLeftMargin(fmt.leftMargin() + _FOLD_GUTTER)
                cursor.setPosition(block.position())
                cursor.setBlockFormat(fmt)
            block = block.next()
        doc.clearUndoRedoStacks()
        doc.setModified(False)

    def paintEvent(self, event):
        super().paintEvent(event)
        painter = QPainter(self.viewport())
        layout = self.document().documentLayout()
        scroll = self.verticalScrollBar().value()
        block = self.document().begin()
        while block.isValid():
            if block.isVisible() and block.blockFormat().headingLevel():
                rect = layout.blockBoundingRect(block).translated(0, -scroll)
                if rect.bottom() >= 0 and rect.top() <= self.viewport().height():
                    # Beside the heading text, which a left-hand infobox or centring moves right.
                    line = block.layout().lineAt(0)
                    text = rect.left() + line.naturalTextRect().left()
                    gutter = QRectF(text - _FOLD_GUTTER, rect.top() + line.y(), _FOLD_GUTTER - 5, line.height())
                    painter.drawText(gutter, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                                     _FOLDED if block.userState() == 1 else _EXPANDED)
            block = block.next()
        painter.end()

    def _toggle_fold(self, heading):
        heading.setUserState(-1 if heading.userState() == 1 else 1)
        self._apply_folds()

    def _apply_folds(self):
        # Recompute every block's visibility from each heading's own fold flag, so a
        # subsection's fold state survives collapsing or expanding an ancestor heading.
        stack = []
        block = self.document().begin()
        while block.isValid():
            level = block.blockFormat().headingLevel()
            hidden = any(folded for parent_level, folded in stack if parent_level < level) if level \
                else any(folded for _, folded in stack)
            block.setVisible(not hidden)
            if level:
                stack = [s for s in stack if s[0] < level]
                stack.append((level, block.userState() == 1))
            block = block.next()
        doc = self.document()
        # Qt draws a table's grid even when its text is hidden, so collapse the frame too.
        for index, table in enumerate(doc.rootFrame().childFrames()):
            hidden = not table.firstCursorPosition().block().isVisible()
            if hidden and index not in self._collapsed:
                self._collapsed[index] = table.format()
                flat = table.format()
                for setter in (flat.setBorder, flat.setCellPadding, flat.setCellSpacing, flat.setPadding,
                               flat.setMargin):
                    setter(0)
                table.setFormat(flat)
            elif not hidden and index in self._collapsed:
                table.setFormat(self._collapsed.pop(index))
        doc.markContentsDirty(0, doc.characterCount())
        self.viewport().update()

    def reveal(self, position):
        # Unfold any ancestor heading whose collapsed section hides this position.
        stack = []
        block = self.document().begin()
        while block.isValid() and block.position() <= position:
            level = block.blockFormat().headingLevel()
            if level:
                stack = [h for h in stack if h.blockFormat().headingLevel() < level]
                stack.append(block)
            block = block.next()
        for heading in stack:
            heading.setUserState(-1)
        self._apply_folds()

    def jump(self, position):
        self.reveal(position)
        cursor = QTextCursor(self.document())
        cursor.setPosition(position)
        self.setTextCursor(cursor)
        self.ensureCursorVisible()

    def _heading_at(self, position):
        """The heading whose line is under this viewport position, or None."""
        heading = self.cursorForPosition(position.toPoint()).block()
        y = position.y() + self.verticalScrollBar().value()
        rect = self.document().documentLayout().blockBoundingRect(heading)
        if heading.blockFormat().headingLevel() and rect.top() <= y <= rect.bottom():
            return heading
        return None

    def mouseDoubleClickEvent(self, event):
        # Two quick clicks fold and unfold, rather than selecting a word of the heading.
        if self._heading_at(event.position()) is None or self.anchorAt(event.position().toPoint()):
            super().mouseDoubleClickEvent(event)

    def mouseReleaseEvent(self, event):
        super().mouseReleaseEvent(event)
        if event.button() != Qt.MouseButton.LeftButton or self.textCursor().hasSelection():
            return
        href = self.anchorAt(event.position().toPoint())
        if href:
            if href in self.citations:
                self.jump(self.citations[href])
            return
        heading = self._heading_at(event.position())
        if heading is not None:
            self._toggle_fold(heading)
            return
        point = event.position() + QPointF(self.horizontalScrollBar().value(), self.verticalScrollBar().value())
        doc = self.document()
        pos = doc.documentLayout().hitTest(point, Qt.HitTestAccuracy.ExactHit)
        if pos < 0 or doc.characterAt(pos) != "\ufffc":
            return
        cursor = QTextCursor(doc)
        cursor.setPosition(pos + 1)
        fmt = cursor.charFormat()
        if fmt.objectType() == _IMAGE:
            if drawing := fmt.stringProperty(_DRAWING):
                # A card that links to a page opens it; elsewhere the picture is enlarged.
                cursor.setPosition(pos)
                corner = QPointF(self.cursorRect(cursor).topLeft())
                size = self.images.intrinsicSize(doc, pos, fmt)
                offset = event.position() - corner
                key = board.link_at(canvas.load(drawing), offset.x() / size.width(), offset.y() / size.height())
                if key:
                    self.follow.emit(key)
                    return
            image = self.images.image(fmt)
            if not image.isNull():
                preview = _ImagePreview(self, image)
                preview.open()
                preview.fit()


def plain_text(markdown):
    """Readable text of a page, without markup, for previews and mentions."""
    text = re.sub(r"\{\{(?:ref|cite):.*?\}\}", "", canvas.searchable(markdown))
    doc = _parse(text)  # Keep a reference while reading from it.
    return re.sub(r"[\ufffc\ufdd0\ufdd1\s]+", " ", doc.toPlainText()).strip()


def export_pdf(path, title, text, images, records=None):
    writer = QPdfWriter(str(path))
    writer.setPageSize(QPageSize(QPageSize.PageSizeId.A4))
    writer.setPageMargins(QMarginsF(15, 15, 15, 15), QPageLayout.Unit.Millimeter)
    writer.setResolution(96)
    writer.setTitle(title)
    paper = QPalette()  # Pictures are drawn for white paper, whatever the screen's colour scheme.
    for role, color in ((QPalette.ColorRole.Base, "white"), (QPalette.ColorRole.Text, "black"),
                        (QPalette.ColorRole.Highlight, "#235fc0")):
        paper.setColor(role, QColor(color))
    store = _Images()
    store.reset(images)
    store.palette, store.max_width = paper, writer.width() - 8
    doc = _parse(f"# {_escape(title)}\n\n{text}")
    doc.documentLayout().registerHandler(_IMAGE, store)
    for table in doc.rootFrame().childFrames():
        widths = _column_widths(table)
        if not _is_box(table) and sum(widths) > store.max_width:  # Keep dragged columns on the paper.
            fmt = table.format()
            fmt.setColumnWidthConstraints(_constraints([width * store.max_width // sum(widths)
                                                        for width in widths]))
            table.setFormat(fmt)
            _fit_table(table)
    _footnotes(doc, records)
    doc.setLayoutEnabled(True)
    doc.setPageSize(QSizeF(writer.width(), writer.height()))
    doc.print(writer)


class Editor(QWidget):
    VISUAL, MARKDOWN, PREVIEW = range(3)
    changed = pyqtSignal()
    follow = pyqtSignal(str)
    pickLink = pyqtSignal()
    pickImage = pyqtSignal()
    pickInfobox = pyqtSignal()
    pickCitation = pyqtSignal()
    imagesPasted = pyqtSignal(list)

    def __init__(self):
        super().__init__()
        self.tabs = QTabBar()
        for title in ("Visual", "Markdown", "Preview"):
            self.tabs.addTab(title)
        self.tabs.setExpanding(False)  # A small switch, not two wide tabs.
        self.tabs.setDrawBase(False)
        self.toolbar = QToolBar()
        self.stack = QStackedWidget()
        self.raw, self.visual = _Edit(source=True), _Visual()
        for edit in (self.raw, self.visual):
            edit.imagesPasted.connect(self.imagesPasted)
        self.images = _Images(self)
        self.visual.images = self.images
        self.stack.addWidget(self.raw)
        self.stack.addWidget(self.visual)
        layout = QVBoxLayout(self)
        for widget in (self.tabs, self.toolbar, self.stack):
            layout.addWidget(widget)
        self._style_controls()
        self._page_tools(layout)
        self.format_actions, commands = {}, {}
        for name, label, shortcut in (
            ("Undo", "↶", "Ctrl+Z"), ("Redo", "↷", "Ctrl+Y"),
            ("Normal", "Normal text", ""), ("Heading", "Heading 1", "Ctrl+1"),
            ("Heading 2", "Heading 2", "Ctrl+2"), ("Heading 3", "Heading 3", "Ctrl+3"),
            ("Bold", "B", "Ctrl+B"), ("Italic", "I", "Ctrl+I"),
            ("Strike", "S", "Ctrl+Shift+X"), ("Code", "</>", "Ctrl+`"),
            ("Outdent", "←|", "Ctrl+["), ("Indent", "|→", "Ctrl+]"),
            ("Shortcuts", "? Help", "F1"),
            ("Bullets", "• List", "Ctrl+Shift+8"), ("Numbered", "1. List", "Ctrl+Shift+7"),
            ("Quote", "❝ Quote", "Ctrl+Shift+Q"), ("Link", "Link", "Ctrl+K"),
            ("Web link", "Web link", "Ctrl+Shift+K"),
            ("Image", "Image", "Ctrl+Shift+I"), ("Table", "▦ Table", "Ctrl+Shift+T"),
            ("Infobox", "☐ Infobox", "Ctrl+Shift+B"), ("Reference", "[1] Ref", "Ctrl+Shift+R"),
            ("Citation", "Citation from library", "Ctrl+Shift+C"),
            ("Symbols", "Ω Symbols", "Ctrl+M"),
        ):
            title = {"Normal": "Normal text", "Heading": "Heading 1"}.get(name, name)
            action = commands[name] = QAction(title, self)
            if name in ("Normal", "Heading", "Heading 2", "Heading 3", "Bold", "Italic", "Strike",
                        "Code", "Bullets", "Numbered", "Quote"):
                self.format_actions[name] = action
            action.setIconText(label)
            if shortcut:
                action.setShortcut(shortcut)
            action.setToolTip(f"{title} ({shortcut})" if shortcut else title)
            action.setShortcutContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
            self.addAction(action)
            action.triggered.connect(partial(self._action, name))
        self.commands = commands
        self._build_toolbar(commands)
        self.visual.follow.connect(self.follow)
        for edit in (self.visual, self.raw):
            edit.extendMenu.connect(self._editor_menu)
            edit.cursorPositionChanged.connect(self._sync_toggles)
            edit.selectionChanged.connect(self._sync_toggles)
        self.visual.currentCharFormatChanged.connect(self._sync_toggles)
        self.raw.textChanged.connect(self._edited)
        self.visual.textChanged.connect(self._edited)
        self.tabs.currentChanged.connect(self._switch)
        self.load("", {})

    def _sync_toggles(self):
        visual = self.tabs.currentIndex() == self.VISUAL
        if visual:
            cursor = self.visual.textCursor()
            fmt = self.visual.currentCharFormat()
            block = cursor.blockFormat()
            level = block.headingLevel()
            listing = cursor.currentList()
            numbered = bool(listing and listing.format().style() == QTextListFormat.Style.ListDecimal)
            active = {
                "Bold": fmt.fontWeight() >= 700, "Italic": fmt.fontItalic(),
                "Strike": fmt.fontStrikeOut(), "Code": fmt.fontFixedPitch(),
                "Bullets": bool(listing) and not numbered, "Numbered": numbered,
                "Quote": bool(block.intProperty(_PROP.BlockQuoteLevel)),
            }
            self.style_actions["Underline"].setChecked(fmt.fontUnderline())
            for name, alignment in _SCRIPT.items():
                self.style_actions[name].setChecked(fmt.verticalAlignment() == alignment)
            for action in self.style_menus["Align"].actions():
                action.setChecked(bool(block.alignment() & _ALIGN[action.text()]))
        else:
            # Markdown inline tools insert delimiters; they don't set a typing mode.
            # Markdown inline tools insert delimiters; only line markers have a state.
            line = _LINE.match(self.raw.textCursor().block().text())
            heading = (line["heading"] or "").strip()
            level = len(heading) if heading else 0
            listing = line["list"] or ""
            active = {"Bullets": bool(listing) and not listing[0].isdigit(),
                      "Numbered": listing[:1].isdigit(), "Quote": bool(line["quote"])}
        for index, name in enumerate(("Heading", "Heading 2", "Heading 3"), 1):
            active[name] = level == index
        active["Normal"] = not level and not active["Quote"]
        # Table cells and code can't hold headings, lists or quotes, so don't offer them there.
        cursor = self.visual.textCursor()
        blocked = visual and (cursor.currentTable() is not None
                              or cursor.blockFormat().hasProperty(_PROP.BlockCodeFence))
        for name, action in self.format_actions.items():
            action.setCheckable(name in active)
            action.setChecked(not blocked and active.get(name, False))
            if name not in ("Bold", "Italic", "Strike", "Code"):
                action.setEnabled(not blocked)
        current = next((name for name in ("Heading", "Heading 2", "Heading 3", "Quote") if active[name]), "Normal")
        labels = {"Normal": "Normal text", "Heading": "Heading 1", "Quote": "Quote"}
        style = "Normal text" if blocked else labels.get(current, current)
        self.style_action.setText(style)
        self.style_action.setIconText(f"{style} ▾")
        self.style_action.setEnabled(not blocked)
        self.table_tools.setVisible(visual and cursor.currentTable() is not None)

    def _editor_menu(self, menu):
        if self.tabs.currentIndex() == self.PREVIEW:
            return
        visual = self.tabs.currentIndex() == self.VISUAL
        commands = self.commands
        menu.addSeparator()
        in_table = visual and self.visual.textCursor().currentTable() is not None
        if self._infobox_table():
            menu.addAction("Edit infobox").triggered.connect(commands["Infobox"].trigger)
        if in_table:
            menu.addMenu(self.style_menus["Edit table"])
        formatting = menu.addMenu("Format")
        for name in ("Bold", "Italic", "Strike", "Code"):
            formatting.addAction(commands[name])
        if visual:
            formatting.addActions(list(self.style_actions.values()))
            formatting.addAction(commands["Outdent"])
            formatting.addAction(commands["Indent"])
            menu.addMenu(self.style_menus["Align"])
        formatting.addSeparator()
        for name in ("Normal", "Heading", "Heading 2", "Heading 3", "Bullets", "Numbered", "Quote"):
            formatting.addAction(commands[name])
        insert = menu.addMenu("Insert")
        for name in ("Link", "Web link", "Image", "Infobox", "Reference", "Citation", "Symbols"):
            insert.addAction(commands[name])
        if not in_table:
            insert.addAction(commands["Table"])
        find = menu.addAction("Find / replace")
        find.setCheckable(True)
        find.setChecked(self.find_button.isChecked())
        find.triggered.connect(self.find_button.click)

    def _style_controls(self):
        self.style_actions = {}
        self.style_menus = {}
        self.family = QFontComboBox()
        self.family.setMaximumWidth(140)
        self.family.setToolTip("Font family")
        self.family.activated.connect(lambda: self._style("Font"))
        self.points = QSpinBox()
        self.points.setRange(6, 144)
        self.points.setSuffix(" pt")
        self.points.setKeyboardTracking(False)
        self.points.valueChanged.connect(lambda: self._style("Size"))
        # A small window of its own; drop-down lists inside a menu are unreliable.
        self.font_dialog = QDialog(self)
        self.font_dialog.setWindowTitle("Font and size")
        row = QHBoxLayout(self.font_dialog)
        row.addWidget(self.family)
        row.addWidget(self.points)
        close = QPushButton("Close")
        close.setAutoDefault(False)  # Enter confirms a typed size without closing.
        close.clicked.connect(self.font_dialog.close)
        row.addWidget(close)
        for name, label in (("Underline", "U"), ("Text colour", "Text colour"), ("Highlight", "Highlight"),
                            ("Superscript", "x²"), ("Subscript", "x₂")):
            action = QAction(name, self)
            action.setIconText(label)
            action.setCheckable(name == "Underline" or name in _SCRIPT)
            self.style_actions[name] = action
            action.setToolTip(name)
            if name == "Underline":
                action.setShortcut("Ctrl+U")
                action.setShortcutContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
                action.setToolTip("Underline (Ctrl+U)")
                self.visual.addAction(action)
            action.triggered.connect(partial(self._style, name))
        for label, options, callback in (
            ("Align", _ALIGN, self._style),
            ("Edit table", ("Row above", "Row below", "Column left", "Column right",
                            "Delete row", "Delete column", "Delete table"), self._table),
        ):
            menu = self.style_menus[label] = QMenu(label, self)
            for option in options:
                action = menu.addAction(option)
                action.setCheckable(option in _ALIGN)
                action.triggered.connect(partial(callback, option))
        self.visual.currentCharFormatChanged.connect(self._sync_font)
        self._sync_font(self.visual.currentCharFormat())

    def _build_toolbar(self, commands):
        """One row of the common tools; the rest sit in drop-downs."""
        bar = self.toolbar
        # A menu action, unlike a plain button widget, still works from the overflow menu of a narrow window.
        bar.setStyleSheet("QToolButton { padding: 3px 6px; } QToolButton::menu-indicator { image: none; }")

        def drop_down(label, hint, entries, menu=None):
            menu = menu or QMenu(label, self)
            for entry in entries:
                if entry is None:
                    menu.addSeparator()
                elif isinstance(entry, QMenu):
                    menu.addMenu(entry)
                else:
                    menu.addAction(commands.get(entry) or self.style_actions.get(entry) or entry)
            action = QAction(label, self)
            action.setIconText(f"{label} ▾")  # The button shows an arrow; the overflow menu draws its own.
            action.setToolTip(hint)
            action.setMenu(menu)
            bar.addAction(action)
            button = bar.widgetForAction(action)
            button.setAccessibleName(hint)
            button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
            return action

        def buttons(*actions):
            for action in actions:
                bar.addAction(action)
                button = bar.widgetForAction(action)
                button.setAccessibleName(action.text())
                font = button.font()
                font.setBold(action.text() == "Bold")
                font.setItalic(action.text() == "Italic")
                font.setUnderline(action.text() == "Underline")
                button.setFont(font)

        buttons(commands["Undo"], commands["Redo"])
        bar.addSeparator()
        self.style_action = drop_down("Normal text", "Text style",
                                      ("Normal", "Heading", "Heading 2", "Heading 3", "Quote"))
        self.style_button = bar.widgetForAction(self.style_action)
        self.style_button.setMinimumWidth(self.style_button.sizeHint().width() + 8)  # So the row doesn't shift.
        bar.addSeparator()
        buttons(commands["Bold"], commands["Italic"], self.style_actions["Underline"])
        bar.addSeparator()
        buttons(commands["Bullets"], commands["Numbered"])
        bar.addSeparator()
        drop_down("Link", "Link to a page or website", ("Link", "Web link"))
        drop_down("Insert", "Insert", ("Image", "Table", "Infobox", "Reference", "Citation", "Symbols"))
        font = QAction("Font and size…", self)
        font.triggered.connect(self.font_dialog.open)
        more = QMenu("More", self)
        drop_down("More", "More formatting", (
            font, "Text colour", "Highlight", None, "Strike", "Code", "Superscript", "Subscript", None,
            self.style_menus["Align"], "Indent", "Outdent", None, "Shortcuts"), more)
        self.table_tools = drop_down("Edit table", "Edit rows and columns or delete table", (),
                                     self.style_menus["Edit table"])
        self.visual_tools = [font, self.style_menus["Align"].menuAction(), commands["Indent"], commands["Outdent"],
                             *self.style_actions.values()]

    def _show_visual_tools(self, visible):
        for action in self.visual_tools:
            action.setVisible(visible)
        if not visible:
            self.font_dialog.close()

    def _sync_font(self, fmt):
        with QSignalBlocker(self.family), QSignalBlocker(self.points):
            font = fmt.font().resolve(self.visual.document().defaultFont())
            self.family.setCurrentFont(font)
            self.points.setValue(font.pointSize())

    def _style(self, name):
        edit = self.visual
        if name in _ALIGN:
            edit.setAlignment(_ALIGN[name])
        else:
            fmt = QTextCharFormat()
            current = edit.currentCharFormat()
            if name == "Font":
                fmt.setFontFamilies([self.family.currentFont().family()])
            elif name == "Size":
                fmt.setFontPointSize(self.points.value())
            elif name == "Underline":
                fmt.setFontUnderline(not current.fontUnderline())
            elif name in _SCRIPT:
                alignment = _SCRIPT[name]
                fmt.setVerticalAlignment(_VERTICAL.AlignNormal if current.verticalAlignment() == alignment
                                         else alignment)
            else:
                color = QColorDialog.getColor(edit.textColor() if name == "Text colour" else QColor("yellow"),
                                              self, name)
                if not color.isValid():
                    return
                if name == "Text colour":
                    fmt.setForeground(color)
                else:
                    fmt.setBackground(color)
            edit.mergeCurrentCharFormat(fmt)
        self._sync_toggles()
        edit.setFocus()

    def _infobox_table(self):
        if self.tabs.currentIndex() == self.VISUAL:
            table = self.visual.textCursor().currentTable()
            if table and table.format().position() != QTextFrameFormat.Position.InFlow:
                return table
        return None

    def read_infobox(self):
        """(side, image, sentence, facts) of the infobox at the Visual cursor, or None."""
        table = self._infobox_table()
        if not table:
            return None
        side, _, body = _INFOBOX.match(_box_markdown(table)).groups()
        lines = [": ".join(row) if len(row) == 2 else _sentence_line(row[0]) for row in _box_rows(body)]
        # An underscore inside a word needs no escape, so show it as typed.
        lines = [re.sub(r"(?<=[^\W_])\\_(?=[^\W_])", "_", line) for line in lines]
        image, sentence = None, ""
        if lines and (match := _FACT.fullmatch(lines[0])):
            image = (match[1], match[2].removeprefix("asset:"))
            del lines[0]
        if lines and not _FACT.fullmatch(lines[0]) and len(split_fact(lines[0])) == 1:
            sentence = split_fact(lines.pop(0))[0]
        return side, image, sentence, "\n".join(lines)

    def replace_infobox(self, markdown):
        """Rebuild the infobox at the Visual cursor as one undo step."""
        table = self._infobox_table()
        side, _, body = _INFOBOX.match(markdown).groups()
        cursor = self.visual.textCursor()
        start = table.firstPosition() - 1
        sizes = {run.charFormat().stringProperty(_PROP.ImageName): run.charFormat().intProperty(_WIDTH)
                 for run in _picture_runs(table.firstCursorPosition().block(), table.lastCursorPosition().block())
                 if run.charFormat().intProperty(_WIDTH)}
        old = table.format()
        width, label = old.intProperty(_BOXWIDTH), old.intProperty(_LABEL)
        cursor.beginEditBlock()
        table.removeRows(0, table.rows())
        cursor.setPosition(start)
        table = _insert_box(cursor, side, _box_rows(body), width, label)
        first, last = table.firstCursorPosition().block(), table.lastCursorPosition().block()
        # The dialog names the picture without its size, so carry the dragged width across.
        for position, length, fmt in [(run.position(), run.length(), run.charFormat())
                                      for run in _picture_runs(first, last)]:
            if width := sizes.get(fmt.stringProperty(_PROP.ImageName)):
                resize = QTextCursor(self.visual.document())
                resize.setPosition(position)
                resize.setPosition(position + length, QTextCursor.MoveMode.KeepAnchor)
                fmt.setProperty(_WIDTH, width)
                resize.setCharFormat(fmt)
        _fit_infobox(table)
        cursor.endEditBlock()
        self.visual.setTextCursor(cursor)
        self.visual.setFocus()

    def _table(self, option):
        cursor = self.visual.textCursor()
        table = cursor.currentTable()
        if not table:
            QMessageBox.information(self, "Edit table", "Click inside a table first.")
            return
        cell = table.cellAt(cursor)
        row, col = cell.row(), cell.column()
        infobox = table.format().position() != QTextFrameFormat.Position.InFlow
        if infobox and "olumn" in option:
            QMessageBox.information(self, "Edit table", "An infobox always has two columns.")
            return
        if option.startswith("Delete"):
            if (option == "Delete column" and table.columns() == 1
                    or option == "Delete row" and table.rows() <= (1 if infobox else 2)):
                QMessageBox.information(self, "Edit table", "Keep a header, one data row and one column.")
                return
            if QMessageBox.question(self, "Edit table", option + " including its contents?",
                                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                                    QMessageBox.StandardButton.Cancel) != QMessageBox.StandardButton.Yes:
                return
            if option == "Delete table":
                table.removeRows(0, table.rows())
                self.visual.setFocus()
                return
        cursor.beginEditBlock()
        if option.startswith("Row"):
            row += int(option == "Row below")
            table.insertRows(row, 1)
        elif option.startswith("Column"):
            col += int(option == "Column right")
            table.insertColumns(col, 1)
        elif option == "Delete row":
            table.removeRows(row, 1)
        else:
            table.removeColumns(col, 1)
        _fit_infobox(table) if infobox else _fit_table(table)
        cursor.endEditBlock()
        cell = table.cellAt(min(row, table.rows() - 1), min(col, table.columns() - 1))
        self.visual.setTextCursor(cell.firstCursorPosition())
        self.visual.setFocus()

    def _page_tools(self, layout):
        self.find_button = QPushButton("Find / replace")
        self.find_button.setCheckable(True)
        self.find_bar = QWidget()
        row = QHBoxLayout(self.find_bar)
        row.setContentsMargins(0, 0, 0, 0)
        self.needle = QLineEdit(placeholderText="Find in page")
        self.replacement = QLineEdit(placeholderText="Replace with")
        row.addWidget(self.needle)
        row.addWidget(self.replacement)
        self.needle.returnPressed.connect(self._find)
        for text, slot in (("Next", self._find), ("Replace", self._replace),
                           ("Replace all", self._replace_all), ("Close", self.find_button.click)):
            button = QPushButton(text)
            button.clicked.connect(slot)
            row.addWidget(button)
        layout.addWidget(self.find_bar)
        self.find_bar.hide()
        footer = QHBoxLayout()
        self.counts = QLabel()
        footer.addWidget(self.counts, 1)
        self.feedback = QLabel()
        footer.addWidget(self.feedback)
        self.find_button.setShortcut("Ctrl+Alt+F")
        self.find_button.setToolTip("Find and replace (Ctrl+Alt+F)")
        self.find_button.toggled.connect(self.find_bar.setVisible)
        self.find_button.toggled.connect(self._open_find)
        footer.addWidget(self.find_button)
        layout.addLayout(footer)

    def _open_find(self):
        if not self.find_button.isChecked():
            self.stack.currentWidget().setFocus()
            return
        if self.selected():
            self.needle.setText(self.selected())
        self.needle.selectAll()
        self.needle.setFocus()

    def _find(self):
        edit = self.stack.currentWidget()
        term = self.needle.text()
        if not term:
            self.feedback.setText("Enter search text")
            return
        match = edit.document().find(term, edit.textCursor())
        if match.isNull():
            match = edit.document().find(term)
        self.feedback.setText("Not found" if match.isNull() else "")
        if not match.isNull():
            edit.setTextCursor(match)

    def _replace(self):
        term = self.needle.text()
        if term and self.selected().casefold() == term.casefold():
            self.stack.currentWidget().insertPlainText(self.replacement.text())
        self._find()

    def _replace_all(self):
        term = self.needle.text()
        if not term:
            self.feedback.setText("Enter search text")
            return
        doc = self.stack.currentWidget().document()
        cursor = QTextCursor(doc)
        cursor.beginEditBlock()
        count, pos = 0, 0
        while True:
            match = doc.find(term, pos)
            if match.isNull():
                break
            match.insertText(self.replacement.text())
            pos = match.position()
            count += 1
        cursor.endEditBlock()
        self.feedback.setText(f"Replaced {count}")

    def _count(self):
        text = self.stack.currentWidget().toPlainText()
        self.counts.setText(f"{len(text.split())} words  ·  {len(text)} characters")

    def set_pages(self, pages):
        self.raw.pages = self.visual.pages = pages

    def load(self, text: str, images: dict[str, bytes]):
        for edit in (self.raw, self.visual):
            edit.suggestions.hide()
        self.images.reset(images)
        self._text = text
        self._rendered = None
        self._approved = False
        self.tabs.setCurrentIndex(self.MARKDOWN)
        self._set_raw(text)
        self.find_button.setChecked(False)
        self.feedback.clear()
        self._show_visual_tools(False)
        self._count()
        self._sync_toggles()

    def _set_raw(self, text):
        self.raw.blockSignals(True)
        self.raw.setPlainText(text)
        self.raw.blockSignals(False)
        self.raw._checking.start()

    def set_spelling(self, enabled):
        for edit in (self.raw, self.visual):
            edit.spelling_on = enabled
            edit.check_spelling()

    def _edited(self):
        if self.sender() is self.raw:
            self._text = self.raw.document().toRawText().replace("\u2029", "\n")
            self._rendered = None
            self._approved = False
        else:
            self._text = _markdown(self.visual.document()) if self.visual.document().isModified() else self._original
            self._rendered = self._text
        self._count()
        self._sync_toggles()
        self.changed.emit()

    def _confirm(self, before, after):
        if before == after or before == after + "\n":
            return True
        box = QMessageBox(self)
        box.setTextFormat(Qt.TextFormat.PlainText)
        box.setWindowTitle("Review visual conversion")
        box.setText("Unsupported Markdown or spacing may change on editing. "
                    "See details for the original and proposed Markdown.")
        box.setDetailedText(f"Original:\n{before}\n\nVisual conversion:\n{after}")
        box.setStandardButtons(QMessageBox.StandardButton.Ok | QMessageBox.StandardButton.Cancel)
        box.setDefaultButton(QMessageBox.StandardButton.Cancel)
        return box.exec() == QMessageBox.StandardButton.Ok

    def _switch(self, mode):
        if mode == self.MARKDOWN:
            if self.raw.toPlainText() != self._text:
                self._set_raw(self._text)
            self.stack.setCurrentWidget(self.raw)
        else:
            if self._rendered != self._text:
                self.visual.render(self._text, self.images)
                self._original = self._rendered = self._text
            if mode == self.VISUAL and not self._approved:
                if not self._confirm(self._text, _markdown(self.visual.document())):
                    self.tabs.setCurrentIndex(self.MARKDOWN)
                    return
                self._approved = True
            self.visual.setReadOnly(mode == self.PREVIEW)
            self.visual._checking.start()
            self.stack.setCurrentWidget(self.visual)
        self.toolbar.setEnabled(mode != self.PREVIEW)
        self._show_visual_tools(mode == self.VISUAL)
        self.find_bar.setEnabled(mode != self.PREVIEW)
        self._count()
        self._sync_toggles()
        if mode == self.VISUAL:
            self._sync_font(self.visual.currentCharFormat())
        self.stack.currentWidget().setFocus()

    def source(self) -> str:
        return self._text

    def selected(self) -> str:
        return self.stack.currentWidget().textCursor().selectedText().replace("\u2029", "\n")

    def insert(self, text: str, confirm=True):
        """Insert Markdown at the cursor; False if the user declined the Visual conversion."""
        if self.tabs.currentIndex() == self.MARKDOWN:
            self.raw.insertPlainText(text)
        else:
            doc = _parse(text)
            if confirm and not self._confirm(text.strip(), _markdown(doc).strip()):
                return False
            self.tabs.setCurrentIndex(self.VISUAL)
            if self.tabs.currentIndex() != self.VISUAL:
                return False
            cursor = self.visual.textCursor()
            if not text.strip():
                cursor.insertText(text)
                return True
            block = doc.begin()
            fmt = block.blockFormat()
            if (doc.blockCount() == 1 and not block.textList()
                    and not fmt.headingLevel() and not fmt.intProperty(_PROP.BlockQuoteLevel)
                    and not fmt.hasProperty(_PROP.BlockCodeFence)):
                # Inserting a whole document would reset the destination heading/list.
                cursor.beginEditBlock()
                cursor.removeSelectedText()
                cursor.insertText(text[:len(text) - len(text.lstrip())], QTextCharFormat())
                for run in _runs(block):
                    cursor.insertText(run.text(), run.charFormat())
                cursor.insertText(text[len(text.rstrip()):], QTextCharFormat())
                cursor.endEditBlock()
            else:
                cursor.insertFragment(QTextDocumentFragment(doc))
        return True

    def _symbols(self):
        dialog = QDialog(self)
        dialog.setWindowTitle("Insert a symbol")
        grid = QGridLayout(dialog)
        for row, (group, symbols) in enumerate((
            ("Math", "±×÷≈≠≤≥∞√∑∫π"),
            ("Greek", "αβγδεθλμσφψω"),
            ("Arrows", "←→↑↓↔⇒⇔↗↘↳"),
            ("Writing", "—–…•✓✗§©®™°²"),
        )):
            grid.addWidget(QLabel(group), row, 0)
            for col, symbol in enumerate(symbols, 1):
                button = QPushButton(symbol)
                button.setFixedSize(36, 36)
                button.setStyleSheet("font-size: 18px")
                button.setToolTip(unicodedata.name(symbol).title())
                button.setAccessibleName(button.toolTip())
                button.clicked.connect(lambda checked, s=symbol: dialog.done(ord(s)))
                grid.addWidget(button, row, col)
        code = dialog.exec()
        dialog.deleteLater()
        if code:
            self.stack.currentWidget().insertPlainText(chr(code))
        self.stack.currentWidget().setFocus()

    def _reference(self):
        text, ok = QInputDialog.getText(self, "Reference", "Source or note")
        text = text.replace("}}", "").strip()
        if ok and text:
            self.insert_marker(f"{{{{ref: {text}}}}}")

    def insert_marker(self, marker):
        """Put a reference or citation marker after the cursor or selection."""
        edit = self.stack.currentWidget()
        cursor = edit.textCursor()
        cursor.setPosition(cursor.selectionEnd())
        edit.setTextCursor(cursor)
        if edit is self.raw:
            cursor.insertText(marker)
        else:
            # Insert directly: escaping such as "\_" would otherwise ask to review the conversion.
            parsed = _parse(marker)
            for run in _runs(parsed.begin()):
                cursor.insertText(run.text(), run.charFormat())

    def replace_source(self, text):
        """Replace the whole draft as one edit, keeping the current editing surface."""
        mode = self.tabs.currentIndex()
        self.tabs.setCurrentIndex(self.MARKDOWN)
        cursor = QTextCursor(self.raw.document())
        cursor.select(QTextCursor.SelectionType.Document)
        cursor.insertText(text)
        self.tabs.setCurrentIndex(mode)

    def _web_link(self):
        label = self.selected()
        if not label.strip() or any(char in label for char in "\n\ufffc\ufdd0\ufdd1"):
            QMessageBox.information(self, "Web link", "Select text within one paragraph first.")
            return
        address, ok = QInputDialog.getText(self, "Web link", "Website address (https:// or http://)")
        if not ok:
            return
        url = _web_url(address.strip())
        if url is None:
            QMessageBox.warning(self, "Web link", "Enter a valid HTTP or HTTPS address without login details.")
            return
        href = bytes(url.toEncoded()).decode("ascii").replace("(", "%28").replace(")", "%29")
        if self.tabs.currentIndex() == self.MARKDOWN:
            self.raw.insertPlainText(f"[{label}]({href})")
        else:
            fmt = QTextCharFormat()
            fmt.setAnchor(True)
            fmt.setAnchorHref(href)
            fmt.setForeground(self.visual.palette().link())
            self.visual.textCursor().mergeCharFormat(fmt)

    def _action(self, name, checked=False):
        if self.tabs.currentIndex() == self.PREVIEW:
            return
        edit = self.stack.currentWidget()
        if name == "Symbols":
            self._symbols()
        elif name == "Shortcuts":
            QMessageBox.information(self, "Formatting shortcuts",
                                    "Underline (Ctrl+U, Visual)\nFind / replace (Ctrl+Alt+F)\n" + "\n".join(
                a.toolTip() for a in self.actions() if not a.shortcut().isEmpty()))
        elif name == "Link":
            self.pickLink.emit()
        elif name == "Web link":
            self._web_link()
        elif name == "Image":
            self.pickImage.emit()
        elif name == "Infobox":
            self.pickInfobox.emit()
        elif name == "Reference":
            self._reference()
        elif name == "Citation":
            self.pickCitation.emit()
        elif name == "Undo":
            edit.undo()
        elif name == "Redo":
            edit.redo()
        elif name == "Table":
            cursor = edit.textCursor()
            cursor.setPosition(cursor.selectionEnd())
            edit.setTextCursor(cursor)
            self.insert("\n\n" + _TABLE + "\n\n")
        elif edit is self.raw:
            self._format_raw(name)
        else:
            self._format_visual(name)
        self._sync_toggles()

    def _format_raw(self, name):
        cursor = self.raw.textCursor()
        marker = {"Bold": "**", "Italic": "*", "Code": "`", "Strike": "~~"}.get(name)
        if marker:
            empty = not cursor.hasSelection()
            cursor.insertText(marker + self.selected() + marker)
            if empty:
                cursor.movePosition(QTextCursor.MoveOperation.Left, n=len(marker))
            self.raw.setTextCursor(cursor)
            return
        self._format_lines(name, cursor)

    def _format_lines(self, name, cursor):
        """Toggle a heading, list or quote marker on the selected Markdown lines."""
        document = self.raw.document()
        block = document.findBlock(cursor.selectionStart())
        end = max(cursor.selectionStart(), cursor.selectionEnd() - 1)
        blocks = []
        while block.isValid() and block.position() <= end:
            blocks.append(block)
            block = block.next()
        if len(blocks) > 1:
            blocks = [b for b in blocks if b.text().strip()] or blocks
        lines = [_LINE.match(b.text()) for b in blocks]
        if name == "Normal":
            remove = True
        elif name.startswith("Heading"):
            marker = {"Heading": "# ", "Heading 2": "## ", "Heading 3": "### "}[name]
            remove = all(m["heading"] == marker for m in lines)
        elif name == "Quote":
            remove = all(m["quote"] for m in lines)
        else:
            ordered = name == "Numbered"
            marker = "1. " if ordered else "- "
            remove = all(m["list"] and m["list"][0].isdigit() == ordered for m in lines)
        edit = QTextCursor(document)
        edit.beginEditBlock()
        for block, m in zip(blocks, lines):
            quote, indent, listing, heading = (m[g] or "" for g in ("quote", "indent", "list", "heading"))
            if name == "Normal":
                quote, heading = "", ""
            elif name.startswith("Heading"):
                heading = "" if remove else marker
            elif name == "Quote":
                quote = re.sub(r"^[ \t]*>[ \t]?", "", quote) if remove else quote or "> "
            else:
                listing = "" if remove else marker
            old, new = m[0], quote + indent + listing + heading
            if old != new:
                # Replace only what differs, so the caret stays with the text.
                same = next((i for i, (a, b) in enumerate(zip(old, new)) if a != b), min(len(old), len(new)))
                edit.setPosition(block.position() + same)
                edit.setPosition(block.position() + len(old), QTextCursor.MoveMode.KeepAnchor)
                edit.insertText(new[same:])
        edit.endEditBlock()

    def _format_visual(self, name):
        cursor = self.visual.textCursor()
        if name in ("Bullets", "Numbered"):
            style = QTextListFormat.Style
            target = style.ListDisc if name == "Bullets" else style.ListDecimal
            listing = cursor.currentList()
            if listing and listing.format().style() == target:
                cursor.beginEditBlock()
                block = cursor.document().findBlock(cursor.selectionStart())
                end = max(cursor.selectionStart(), cursor.selectionEnd() - 1)
                while block.isValid() and block.position() <= end:
                    if block.textList() == listing:
                        listing.remove(block)
                        plain = block.blockFormat()
                        plain.setIndent(0)  # Qt otherwise leaves the list's indentation behind.
                        QTextCursor(block).setBlockFormat(plain)
                    block = block.next()
                cursor.endEditBlock()
            else:
                cursor.createList(target)
            return
        fmt = QTextCharFormat()
        current = cursor.charFormat()
        cursor.beginEditBlock()
        if name == "Normal" or name.startswith("Heading"):
            requested = {"Normal": 0, "Heading": 1, "Heading 2": 2, "Heading 3": 3}[name]
            level = 0 if cursor.blockFormat().headingLevel() == requested else requested
            fmt.setFontWeight(700 if level else 400)
            fmt.setProperty(_PROP.FontSizeAdjustment, 4 - level if level else 0)
            was_heading = cursor.blockFormat().headingLevel()
            # A heading styles whole paragraphs, whatever part of them is selected.
            block = cursor.document().findBlock(cursor.selectionStart())
            end = max(cursor.selectionStart(), cursor.selectionEnd() - 1)
            while block.isValid() and block.position() <= end:
                paragraph = block.blockFormat()
                # Normal text also leaves a quote, and keeps the bold of paragraphs that weren't headings.
                restyle = name != "Normal" or paragraph.headingLevel()
                if name == "Normal" and paragraph.intProperty(_PROP.BlockQuoteLevel):
                    paragraph.merge(_quote_format(0))
                paragraph.setHeadingLevel(level)
                line = QTextCursor(block)
                line.setBlockFormat(paragraph)
                if restyle:
                    line.mergeBlockCharFormat(fmt)
                    line.movePosition(QTextCursor.MoveOperation.EndOfBlock, QTextCursor.MoveMode.KeepAnchor)
                    line.mergeCharFormat(fmt)
                block = block.next()
            if not cursor.hasSelection() and (name != "Normal" or was_heading):
                self.visual.mergeCurrentCharFormat(fmt)  # So text typed next looks like the heading.
        elif name == "Quote":
            level = int(not cursor.blockFormat().intProperty(_PROP.BlockQuoteLevel))
            cursor.mergeBlockFormat(_quote_format(level))
        elif name in ("Indent", "Outdent"):
            step = 1 if name == "Indent" else -1
            block = cursor.document().findBlock(cursor.selectionStart())
            end = max(cursor.selectionStart(), cursor.selectionEnd() - 1)
            while block.isValid() and block.position() <= end:
                paragraph = block.blockFormat()
                depth = paragraph.indent() + step
                if 0 <= depth <= 8:
                    paragraph.setIndent(depth)
                    QTextCursor(block).setBlockFormat(paragraph)
                block = block.next()
        else:
            if name == "Bold":
                fmt.setFontWeight(400 if current.fontWeight() >= 700 else 700)
            elif name == "Italic":
                fmt.setFontItalic(not current.fontItalic())
            elif name == "Strike":
                fmt.setFontStrikeOut(not current.fontStrikeOut())
            else:
                enabled = not current.fontFixedPitch()
                fmt.setFontFixedPitch(enabled)
                fmt.setFontFamilies(["monospace" if enabled else self.visual.font().family()])
            self.visual.mergeCurrentCharFormat(fmt)
        cursor.endEditBlock()
