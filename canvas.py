"""Canvas drawings live in a fenced block of the page body, so revisions, backup and sync apply."""
import json
import re

BLOCK = re.compile(r"^```wiki-canvas[ \t]*\r?\n(.*?)\r?\n```[ \t\r]*$", re.MULTILINE | re.DOTALL)
LIMIT = 100000
_BOX = {"x", "y", "w", "h"}
# Required and optional fields of each item type.
_FIELDS = {"pen": ({"points"}, set()), "arrow": ({"points"}, {"from", "to"}),
           "rect": (_BOX, {"id", "text"}), "ellipse": (_BOX, {"id", "text"}),
           "card": ({"x", "y", "text"}, {"id", "w", "link"})}
_OPTIONAL = {"id": "[0-9a-f]{1,32}", "from": "[0-9a-f]{1,32}", "to": "[0-9a-f]{1,32}",
             "link": "wiki:[0-9a-f]{32}"}


def _number(value):
    return type(value) in (int, float) and abs(value) <= LIMIT


def _text(value):
    return isinstance(value, str) and len(value) <= 4000


def _valid(item):
    if not isinstance(item, dict) or item.get("type") not in _FIELDS:
        return False
    kind = item["type"]
    required, optional = _FIELDS[kind]
    fields = set(item) - {"type", "color"}
    if not ("color" in item and required <= fields <= required | optional):
        return False
    if not (isinstance(item["color"], str) and re.fullmatch("#[0-9a-f]{6}", item["color"])):
        return False
    for name in fields & set(_OPTIONAL):
        if not (isinstance(item[name], str) and re.fullmatch(_OPTIONAL[name], item[name])):
            return False
    if "text" in fields and not _text(item["text"]):
        return False
    if "points" in item:
        points = item["points"]
        return (isinstance(points, list) and (len(points) == 2 if kind == "arrow" else 1 <= len(points) <= 20000)
                and all(isinstance(p, list) and len(p) == 2 and all(map(_number, p)) for p in points))
    if kind == "card":
        width = item.get("w", 240)
        return _number(item["x"]) and _number(item["y"]) and _number(width) and 80 <= width <= 2000
    return all(_number(item[name]) for name in _BOX)


def load(text):
    """Return the drawing's items, None without a canvas, or raise ValueError if damaged."""
    match = BLOCK.search(text)
    if not match:
        return None
    try:
        items = json.loads(match[1])
    except RecursionError:
        raise ValueError("Damaged canvas") from None
    if not (isinstance(items, list) and len(items) <= 5000 and all(map(_valid, items))):
        raise ValueError("Damaged canvas")
    return items


def dumps(items):
    return "```wiki-canvas\n" + json.dumps(items, ensure_ascii=False, separators=(",", ":")) + "\n```"


def put(text, items):
    """Replace the page's canvas block, or append one."""
    block = dumps(items)
    if BLOCK.search(text):
        return BLOCK.sub(lambda match: block, text, count=1)
    return f"{text.rstrip()}\n\n{block}" if text.strip() else block


def searchable(text):
    """Page text for search: card and shape labels instead of drawing coordinates."""
    try:
        items = load(text)
    except ValueError:
        return text
    if items is None:
        return text
    labels = "\n".join(item["text"] for item in items if item.get("text"))
    return BLOCK.sub(lambda match: labels, text, count=1)
