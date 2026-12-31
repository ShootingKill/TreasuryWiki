"""Turn an Obsidian vault into wiki pages. The vault is only read, never changed."""
import os
from pathlib import Path
import re
from urllib.parse import unquote

from PyQt6.QtCore import QBuffer, QIODevice
from PyQt6.QtGui import QImage

import vault

_PICTURES = {".png", ".jpg", ".jpeg"}
_CONVERTIBLE = {".gif", ".bmp", ".webp", ".svg", ".tif", ".tiff"}
_HIGHLIGHT = "<!--wiki:ink=1f1f1f;mark=fff176-->"  # Dark ink stays readable on dark pages too.

_CODE = re.compile(r"^[ \t]*(?:>[ \t]*)*(?P<fence>```+|~~~+)[^\n]*(?:\n.*?)??(?:\n[ \t]*(?:>[ \t]*)*(?P=fence)[`~]*[ \t]*$|\Z)"
                   r"|(?P<tick>`+)[^\n]*?(?P=tick)", re.MULTILINE | re.DOTALL)
_PROPERTIES = re.compile(r"\A---[ \t]*\n(.*?)\n?(?:---|\.\.\.)[ \t]*(?:\n|\Z)", re.DOTALL)
_QUOTE = re.compile(r"^[ \t]*(?:>[ \t]?)+")
_LIST = re.compile(r"^[ \t]*(?:[-*+]|\d{1,9}[.)])[ \t]")
_CALLOUT = re.compile(r"^([ \t]*(?:>[ \t]?)+)\[!([\w-]+)\][+-]?[ \t]*(.*)$", re.MULTILINE)
_DEFINITION = re.compile(r"^\[\^([^\]\s]+)\]:[ \t]*(.*(?:\n(?:[ \t]{2,}|\t).*)*)\n?", re.MULTILINE)
_MARKDOWN_LINK = re.compile(r"(!?)\[([^\[\]\n]*)\]\((<[^>\n]+>|[^()\s]*(?:\([^()\s]*\)[^()\s]*)*)(?:[ \t]+\"[^\"\n]*\")?\)")
_WIKI_LINK = re.compile(r"(!?)\[\[([^\[\]\n]+?)\]\]")
_TAG = re.compile(r"(?<!\S)#([\w/-]+)")


def _label(text):
    return re.sub(r"([\\\[\]])", r"\\\1", text)


def _properties(text):
    """Split the properties block into tags, aliases and the lines worth keeping."""
    match = _PROPERTIES.match(text)
    if not match:
        return text, [], [], []
    values, other, name = {"tags": [], "aliases": []}, [], ""
    for line in match[1].split("\n"):
        entry = re.match(r"([^\s:#-][^:]*):[ \t]*(.*)$", line)
        if entry:
            name = {"tag": "tags", "alias": "aliases"}.get(entry[1].strip().lower(), entry[1].strip().lower())
            value = entry[2].strip()
        else:
            item = re.match(r"\s*-\s+(.*)$", line)
            value = item[1].strip() if item else ""
        if name in values:
            if value.startswith("[") and value.endswith("]"):
                value = value[1:-1]
            values[name] += [v.strip().strip("\"'").lstrip("#") for v in value.split(",") if v.strip()]
        if name != "tags" and line.strip():
            other.append(line)
    return text[match.end():], values["tags"], values["aliases"], other


def _separate(line, following):
    """Whether Markdown would otherwise run these two lines together."""
    def indented(text):
        return text.startswith(("  ", "\t"))

    def row(text):
        return text.lstrip().startswith("|")

    if row(line) and row(following):
        return False
    if _LIST.match(following) and (_LIST.match(line) or indented(line)):
        return False
    if indented(following):
        return False  # A blank line here could turn the text into a code block.
    return not re.fullmatch(r"[ \t]*(=+|-+)[ \t]*", following)


def _paragraphs(text):
    """Obsidian shows every line on its own; Markdown joins neighbouring lines, so separate them."""
    lines, out = text.split("\n"), []
    for index, line in enumerate(lines):
        out.append(line)
        following = lines[index + 1] if index + 1 < len(lines) else ""
        if not line.strip() or not following.strip():
            continue
        quote, next_quote = _QUOTE.match(line), _QUOTE.match(following)
        first, second = _QUOTE.sub("", line), _QUOTE.sub("", following)
        if quote and next_quote:
            if first.strip() and second.strip() and _separate(first, second):
                out.append(quote[0].rstrip())
        elif _separate(line, following):
            out.append("")
    return "\n".join(out)


class _Import:
    def __init__(self, folder, data):
        self.folder, self.data = Path(folder), data
        self.notes, self.files = {}, {}  # Lower-case relative path to (path, relative path).
        self.ids, self.stems, self.aliases, self.names = {}, {}, {}, {}
        self.stored, self.size, self.links = {}, 0, 0
        self.problems = {}

    def problem(self, kind, detail):
        self.problems.setdefault(kind, []).append(detail)

    def scan(self):
        for base, folders, files in os.walk(self.folder):
            folders[:] = sorted(f for f in folders if not f.startswith(".") and not Path(base, f).is_symlink())
            for name in sorted(files):
                path = Path(base, name)
                if name.startswith(".") or path.is_symlink():
                    continue
                relative = path.relative_to(self.folder).as_posix()
                if path.suffix.lower() == ".md":
                    self.notes[relative[:-3].casefold()] = (path, relative[:-3])
                elif path.suffix.lower() == ".canvas":
                    self.problem("Canvases, which are not imported", relative)
                else:
                    self.files[relative.casefold()] = (path, relative)
                    self.names.setdefault(name.casefold(), []).append(relative.casefold())
        vault.require(self.notes, "No Markdown notes were found in that folder.")

    def read(self):
        bodies = {}
        for key, (path, relative) in self.notes.items():
            try:
                text = vault.read(path, vault.FILE_MAX).decode("utf-8-sig").replace("\r\n", "\n")
            except (OSError, UnicodeError, ValueError):
                self.problem("Notes that could not be read (not UTF-8, or over 25 MiB)", relative)
                continue
            self.ids[key] = vault.uid()
            self.stems.setdefault(key.rsplit("/", 1)[-1], []).append(key)
            bodies[key] = _properties(text)
            for alias in bodies[key][2]:
                self.aliases.setdefault(alias.casefold(), key)
        return bodies

    def find_note(self, name, folder):
        name = name.strip().replace("\\", "/").strip("/").casefold().removesuffix(".md")
        for candidate in (name, os.path.normpath(f"{folder}/{name}".strip("/")).replace("\\", "/")):
            if candidate in self.ids:
                return candidate
        matches = [k for k in self.stems.get(name.rsplit("/", 1)[-1], []) if k == name or k.endswith("/" + name)]
        if matches:  # Like Obsidian, prefer the note nearby, then the shortest path.
            return min(matches, key=lambda k: (k.rsplit("/", 1)[0].casefold() != folder, k.count("/"), k))
        return self.aliases.get(name)

    def find_file(self, name, folder):
        name = name.strip().replace("\\", "/").casefold()
        for candidate in (os.path.normpath(f"{folder}/{name}".strip("/")).replace("\\", "/"), name.strip("/")):
            if candidate in self.files:
                return candidate
        matches = self.names.get(name.rsplit("/", 1)[-1], [])
        return min(matches, key=lambda k: (k.count("/"), k)) if matches else None

    def store(self, key, page, picture=False):
        """Add an attachment once and attach it to the page. Returns (ID, name), or None if it can't be kept."""
        path, relative = self.files[key]
        convert = picture and path.suffix.lower() in _CONVERTIBLE
        cache = (key, convert)
        if cache not in self.stored:
            try:
                raw = vault.read(path, vault.FILE_MAX)
            except (OSError, ValueError):
                self.problem("Files that could not be read, or are over 25 MiB", relative)
                return None
            name = path.name
            if convert:
                image = QImage.fromData(raw)
                buffer = QBuffer()
                buffer.open(QIODevice.OpenModeFlag.WriteOnly)
                if image.isNull() or not image.save(buffer, "PNG"):
                    self.problem("Pictures in a format that cannot be shown", relative)
                    return self.store(key, page)
                raw, name = bytes(buffer.data()), path.stem + ".png"
                if path.suffix.lower() == ".gif":
                    self.problem("Animated pictures, kept as a still image", relative)
            self.size += len(raw)
            vault.require(vault.valid_name(name) and self.size < vault.MAX,
                          "The vault's files do not fit within the 128 MiB wiki limit.")
            file_id = vault.uid()
            self.data["files"][file_id] = dict(name=name, blob=raw, pages=[])
            self.stored[cache] = (file_id, name)
        file_id, name = self.stored[cache]
        if page and page not in self.data["files"][file_id]["pages"]:
            self.data["files"][file_id]["pages"].append(page)
        return file_id, name

    def embed(self, key, page, label):
        picture = Path(key).suffix in _PICTURES | _CONVERTIBLE
        stored = self.store(key, page, picture)
        if not stored:
            return label
        file_id, name = stored
        if Path(name).suffix.lower() in _PICTURES:
            return f"![{_label(Path(name).stem)}](asset:{file_id})"
        return f"Attached file: {_label(name)}"

    def link(self, label, note):
        self.links += 1
        return f"[{_label(label)}](wiki:{self.ids[note]})"

    def convert(self, body, note):
        """Rewrite one note's Obsidian syntax into what the wiki understands."""
        title = self.notes[note][1]
        folder = note.rsplit("/", 1)[0] if "/" in note else ""
        page = self.ids[note]
        code = []

        def hide(match):
            code.append(match[0])
            return f"\x00{len(code) - 1}\x00"

        text = _CODE.sub(hide, body.replace("\x00", ""))
        if any(c.lstrip("> \t").startswith(("```dataview", "~~~dataview")) for c in code):
            self.problem("Dataview queries, kept as code", title)
        if "%%" in text:
            self.problem("Notes with %% comments, which are now visible", title)

        notes = {m[1]: " ".join(m[2].split()) for m in _DEFINITION.finditer(text)}

        def footnote(match):
            source = notes.get(match[1])
            return f"{{{{ref: {source.replace('}}', '} }')}}}}}" if source else match[0]

        if notes:
            text = re.sub(r"\[\^([^\]\s]+)\]", footnote, _DEFINITION.sub("", text))
        text = re.sub(r"\^\[([^\[\]\n]+)\]", r"{{ref: \1}}", text)

        def markdown_link(match):
            bang, label, target = match[1], match[2], match[3].strip("<>")
            if re.match(r"[a-zA-Z][\w+.-]+:", target):
                if bang:
                    self.problem("Web pictures, which the wiki does not load", f"{title}: {target}")
                    return f"[{label or 'Picture'}]({match[3]})"
                return match[0]
            target = unquote(target).split("#", 1)[0]
            if not target:
                return label
            other = self.find_note(target, folder) if Path(target).suffix.lower() in ("", ".md") else None
            if other:
                return self.link(label or Path(target).stem, other)
            found = self.find_file(target, folder)
            if found:
                if bang:
                    return self.embed(found, page, label)
                stored = self.store(found, page)
                return f"{label} (attached file: {_label(stored[1])})" if stored else label
            self.problem("Links that point nowhere", f"{title}: {target}")
            return match[0]

        text = _MARKDOWN_LINK.sub(markdown_link, text)

        def wiki_link(match):
            parts = re.split(r"\\?\|", match[2], maxsplit=1)
            target, alias = parts[0], parts[1] if len(parts) > 1 else ""
            name, _, heading = target.partition("#")
            if not name.strip():
                return alias or heading.lstrip("^")
            found = self.find_file(name, folder) if Path(name).suffix.lower() not in ("", ".md") else None
            if found:
                if match[1]:
                    return self.embed(found, page, name)
                stored = self.store(found, page)
                return f"{alias or name} (attached file)" if stored else match[0]
            other = self.find_note(name, folder)
            if not other:
                self.problem("Links that point nowhere", f"{title}: {target}")
                return match[0]
            if heading:
                self.problem("Links to a heading, which now open the whole page", f"{title}: {target}")
            if match[1]:
                self.problem("Embedded notes, turned into links", f"{title}: {target}")
            return self.link(alias or name.rsplit("/", 1)[-1], other)

        text = _WIKI_LINK.sub(wiki_link, text)
        text = _CALLOUT.sub(lambda m: f"{m[1]}**{m[2].replace('-', ' ').capitalize()}"
                            f"{': ' + m[3].strip() if m[3].strip() else ''}**", text)
        text = re.sub(r"==(?=\S)([^\n]+?)(?<=\S)==", lambda m: f"{_HIGHLIGHT}{m[1]}<!--/wiki-->", text)
        tags = [t for t in _TAG.findall(text) if not t.replace("/", "").replace("-", "").isdigit()]
        text = _paragraphs(text)
        return re.sub("\x00(\\d+)\x00", lambda m: code[int(m[1])], text).strip("\n"), tags

    def pages(self, bodies):
        """Create pages so that folders become parents; returns the page holding the whole vault."""
        root = vault.uid()
        title = self.folder.name.strip() or "Obsidian vault"
        folders = {"": root}
        order = [(root, title, "", [], "")]
        # A note sharing its folder's name (beside it or inside it) becomes that folder's page.
        for key in sorted(bodies, key=lambda k: k.count("/")):
            parts = key.split("/")
            for depth in range(1, len(parts)):
                path = "/".join(parts[:depth])
                if path not in folders:
                    name = self.notes[key][1].split("/")[depth - 1]
                    own = next((k for k in (f"{path}/{parts[depth - 1]}", path)
                                if k in bodies and self.ids[k] not in folders.values()), None)
                    folders[path] = self.ids[own] if own else vault.uid()
                    if not own:
                        order.append((folders[path], name, folders["/".join(parts[:depth - 1])], [], ""))
        owned = {page: path for path, page in folders.items()}
        for key, (body, tags, _, other) in bodies.items():
            path = owned.get(self.ids[key], key)
            parent = folders[path.rsplit("/", 1)[0] if "/" in path else ""]
            text, inline = self.convert(body, key)
            if other:
                text += "\n\n## Properties\n\n```\n" + "\n".join(other) + "\n```"
            every = [t.replace(",", " ") for t in (*tags, *inline)]
            order.append((self.ids[key], self.notes[key][1].rsplit("/", 1)[-1], parent, every, text.strip("\n")))
        for page, name, parent, tags, body in order:
            vault.update(self.data, page, vault.revision(name, body, parent, tags))
        for key in self.files:
            if not any(stored_key == key for stored_key, _ in self.stored):
                self.store(key, "")  # Files no note mentions still come across, into the library.
        return root


def import_vault(folder, data):
    """Add the vault's notes and files to data. Returns (page ID of the vault, readable summary)."""
    job = _Import(folder, data)
    job.scan()
    bodies = job.read()
    before = len(data["pages"])
    root = job.pages(bodies)
    lines = [f"{len(bodies)} notes, in {len(data['pages']) - before} pages under “{data['pages'][root]['title']}”",
             f"{job.links} links between pages", f"{len(job.stored)} pictures and other files"]
    if job.problems:
        lines += ["", "Please check these:"]
        for kind, details in job.problems.items():
            lines += ["", f"{kind} ({len(details)})", *(f"  {detail}" for detail in details[:20])]
            if len(details) > 20:
                lines.append(f"  … and {len(details) - 20} more")
    return root, "\n".join(lines)
