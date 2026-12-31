"""References for the research library: citation keys, formatting and BibTeX. No widgets or storage."""

import re
import unicodedata
from urllib.parse import quote, urlsplit

FIELDS = ("title", "authors", "year", "journal", "doi", "url")
_ACCENTS = {"'": "\u0301", "`": "\u0300", '"': "\u0308", "^": "\u0302", "~": "\u0303", "=": "\u0304",
            ".": "\u0307", "c": "\u0327", "v": "\u030c", "u": "\u0306", "H": "\u030b", "k": "\u0328", "r": "\u030a"}
_LETTERS = {"ss": "ß", "o": "ø", "O": "Ø", "ae": "æ", "AE": "Æ", "aa": "å", "AA": "Å", "l": "ł", "L": "Ł",
            "i": "i", "j": "j"}
_INITIALS = re.compile(r"(?:[A-Z]\.?-?){1,3}")


def _names(authors):
    return [name.strip() for name in re.split(r";|,| and ", authors) if name.strip()]


def _surname(name):
    words = name.split()
    # "Jane Smith" from most sources, but "Smith J" from Europe PMC.
    return words[0] if len(words) > 1 and _INITIALS.fullmatch(words[-1]) else words[-1]


def cite_key(record_id, record):
    """A readable marker such as Smith2020-1a2b3c; only the part after the dash has to match."""
    names = _names(record.get("authors", ""))
    surname = unicodedata.normalize("NFKD", _surname(names[0]) if names else "Source")
    surname = re.sub(r"[^A-Za-z]", "", surname) or "Source"
    year = re.search(r"\d{4}", record.get("year", ""))
    return f"{surname}{year[0] if year else ''}-{record_id[:6]}"


def find(records, key):
    """The ID of the record a marker names, or None if it is missing or unclear."""
    prefix = key.rsplit("-", 1)[-1].strip()
    matches = [rid for rid in records if len(prefix) >= 6 and rid.startswith(prefix)]
    return matches[0] if len(matches) == 1 else None


def link(record):
    doi = record.get("doi", "").strip()
    if re.fullmatch(r"10\.\d{4,9}/[^\s<>]+", doi):
        return "https://doi.org/" + quote(doi, safe="/")
    url = record.get("url", "").strip()
    try:
        parsed = urlsplit(url)
    except ValueError:
        return ""
    if parsed.scheme in ("http", "https") and parsed.hostname and parsed.username is None:
        return quote(url, safe=":/?&=%+#-._~,;@!$'*")
    return ""


def reference(record):
    """(text, italic, address) pieces of one reference."""
    def sentence(text):
        text = " ".join(text.split())
        return text if text.endswith((".", "?", "!")) else text + "."

    authors = " ".join(record.get("authors", "").split()) or "Unknown author"
    pieces = [(f"{authors} ({record.get('year') or 'n.d.'}). ", False, ""),
              (sentence(record.get("title") or "Untitled"), False, "")]
    if record.get("journal"):
        pieces += [(" ", False, ""), (sentence(record["journal"]), True, "")]
    if address := link(record):
        pieces += [(" ", False, ""), (address, False, address)]
    return pieces


def reference_markdown(record):
    out = []
    for text, italic, address in reference(record):
        if address:
            out.append(f"<{address}>")
            continue
        text = re.sub(r"([\\`*_\[\]<>])", r"\\\1", text)
        out.append(f"*{text}*" if italic else text)
    return "".join(out)


def _balanced(text, start):
    """Index after the bracket that closes the one at start; ValueError if it never closes."""
    opening, depth = text[start], 0
    closing = "}" if opening == "{" else ")"
    for index in range(start, len(text)):
        if text[index] == opening and text[index - 1] != "\\":
            depth += 1
        elif text[index] == closing and text[index - 1] != "\\":
            depth -= 1
            if not depth:
                return index + 1
    raise ValueError("Unclosed entry")


def _value(body, at, macros):
    parts = []
    while True:
        at += len(body[at:]) - len(body[at:].lstrip())
        if body[at:at + 1] == "{":
            end = _balanced(body, at)
            parts.append(body[at + 1:end - 1])
        elif body[at:at + 1] == '"':
            end, depth = at + 1, 0
            while end < len(body) and (body[end] != '"' or depth or body[end - 1] == "\\"):
                depth += {"{": 1, "}": -1}.get(body[end], 0)
                end += 1
            parts.append(body[at + 1:end])
            end += 1
        else:
            word = re.compile(r"[^,#\s}]*").match(body, at)
            end = word.end()
            parts.append(macros.get(word[0].lower(), word[0]))
        at = end + len(body[end:]) - len(body[end:].lstrip())
        if body[at:at + 1] != "#":
            return "".join(parts), at
        at += 1


def _clean(value):
    value = re.sub(r"\\url\{([^{}]*)\}", r"\1", value)

    def accent(match):
        return match[2] + _ACCENTS[match[1]]

    value = re.sub(r"\\(['`\"^~=.]|[cvuHkr](?![A-Za-z]))\s*\{?\\?([A-Za-z])\}?", accent, value)
    value = re.sub(r"\\(ss|ae|AE|aa|AA|[oOlLij])(?![A-Za-z])\s*", lambda m: _LETTERS[m[1]], value)
    value = re.sub(r"\\([&%_#${}])", lambda m: m[1] if m[1] not in "{}" else "", value)
    value = re.sub(r"\\[A-Za-z]+\*?\s*", "", value).replace("---", "—").replace("--", "–").replace("~", " ")
    return unicodedata.normalize("NFC", " ".join(re.sub(r"[{}$]", "", value).split()))


def _authors(value):
    """BibTeX's "Last, First and {An Organisation}" as "First Last, An Organisation"."""
    names, depth, start = [], 0, 0
    for match in re.finditer(r"[{}]|\s+and\s+", value):
        if match[0] in "{}":
            depth += 1 if match[0] == "{" else -1
        elif not depth:
            names.append(value[start:match.start()])
            start = match.end()
    names.append(value[start:])
    out = []
    for name in (name.strip() for name in names):
        if name == "others":
            out.append("et al.")
        elif name.startswith("{") and name.endswith("}"):
            out.append(_clean(name))
        elif parts := [part for part in (_clean(part) for part in name.split(",")) if part]:
            out.append(" ".join([parts[-1], parts[0], *parts[1:-1]]) if len(parts) > 1 else parts[0])
    return ", ".join(out)


def parse_bibtex(text):
    """Library records from BibTeX. Entries that cannot be read are skipped."""
    records, macros, at = [], {}, 0
    while match := re.compile(r"@\s*(\w+)\s*([{(])").search(text, at):
        kind = match[1].lower()
        try:
            end = _balanced(text, match.start(2))
        except ValueError:
            at = match.end()
            continue
        body, at = text[match.end():end - 1], end
        if kind in ("comment", "preamble"):
            continue
        fields, cursor = {}, 0 if kind == "string" else body.find(",") + 1
        if kind != "string" and not cursor:
            continue
        try:
            while name := re.compile(r"[\s,]*([\w\-:+./]+)\s*=").match(body, cursor):
                fields[name[1].lower()], cursor = _value(body, name.end(), macros)
        except ValueError:
            pass  # Keep the fields read before the damage.
        if kind == "string":
            macros.update(fields)
            continue
        year = re.search(r"\d{4}", fields.get("year") or fields.get("date", ""))
        doi = re.sub(r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)", "", _clean(fields.get("doi", "")), flags=re.I)
        record = dict(title=_clean(fields.get("title", "")), authors=_authors(fields.get("author", "")),
                      year=year[0] if year else "",
                      journal=_clean(fields.get("journal") or fields.get("journaltitle") or fields.get("booktitle")
                                     or fields.get("publisher", "")),
                      doi=doi, url=fields.get("url", "").replace("\\url{", "").strip("{} ").replace("\\", ""))
        if record["title"] or record["doi"]:
            records.append(record)
    return records


def to_bibtex(records):
    def escape(text):
        return re.sub(r"([&%#$_])", r"\\\1", re.sub(r"[{}\\]", "", " ".join(text.split())))

    def author(name):
        words = name.split()
        if len(words) > 1 and _INITIALS.fullmatch(words[-1]):
            return f"{' '.join(words[:-1])}, {words[-1]}"
        return name

    entries = []
    for rid, record in records.items():
        lines = [f"@{'article' if record.get('journal') else 'misc'}{{{cite_key(rid, record)},"]
        values = {
            "title": f"{{{escape(record.get('title', ''))}}}",  # Extra braces keep capital letters.
            "author": " and ".join(escape(author(name)) for name in _names(record.get("authors", ""))),
            "year": record.get("year", ""), "journal": escape(record.get("journal", "")),
            "doi": record.get("doi", ""), "url": record.get("url", ""),
        }
        lines += [f"  {name} = {{{value}}}," for name, value in values.items() if value and value != "{}"]
        entries.append("\n".join([*lines, "}"]))
    return "\n\n".join(entries) + "\n" if entries else ""
