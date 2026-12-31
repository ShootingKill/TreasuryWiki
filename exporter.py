"""Write the whole wiki as a folder of ordinary Markdown files that Obsidian and other tools can open."""

import json
from pathlib import Path
import posixpath
import re
from urllib.parse import quote

import canvas
import citations
from editor import split_fact
import vault

_INFOBOX = re.compile(r"<!--wiki:infobox=[^>]*-->\r?\n(.*?)^<!--/wiki-->[ \t\r]*$", re.DOTALL | re.MULTILINE)
_CODE = re.compile(r"(^```.*?^```[ \t\r]*$|`[^`\n]+`)", re.DOTALL | re.MULTILINE)


def safe_name(title, used):
    """A file name for a title that is not already used in its folder."""
    name = re.sub(r'[\\/:*?"<>|#^\[\]\x00-\x1f]', "-", title).strip(" .")[:60].strip(" .")
    if not vault.valid_name(name):
        name = "Untitled"
    candidate, number = name, 1
    while candidate.casefold() in used:
        number += 1
        candidate = f"{name} ({number})"
    used.add(candidate.casefold())
    return candidate


def _relative(target, source):
    return quote(posixpath.relpath(target, posixpath.dirname(source) or "."), safe="/")


def _infobox(match):
    """An infobox as pictures and sentences followed by a two-column table."""
    above, rows = [], []
    for line in match[1].splitlines():
        line = line.strip()
        if not line:
            continue
        if re.match(r"(?:<!--wiki:[^>]*-->)?!\[", line):
            above.append(line)
        elif len(parts := split_fact(line)) == 2:
            rows.append("| **{}** | {} |".format(*(part.replace("|", "\\|") for part in parts)))
        elif parts[0]:
            above.append(parts[0])
    if rows:
        above.append("\n".join(["| | |", "|---|---|", *rows]))
    return "\n\n".join(above).replace("&#58;", ":")


def _plain(body, records):
    """Replace the wiki's own markup, leaving code alone."""
    notes, numbers = [], {}

    def note(match):
        kind, value = match[1], match[2]
        if kind == "cite":
            rid = citations.find(records, value)
            key = rid or value
            if key not in numbers:
                notes.append(citations.reference_markdown(records[rid]) if rid else f"Missing record: {value}")
                numbers[key] = len(notes)
            return f"[^{numbers[key]}]"
        notes.append(value)
        return f"[^{len(notes)}]"

    pieces = _CODE.split(_INFOBOX.sub(_infobox, body))
    for index in range(0, len(pieces), 2):
        text = pieces[index]
        text = re.sub(r"<!--wiki:[^>]*\bmark=[^>]*-->(.*?)<!--/wiki-->", r"==\1==", text)
        text = re.sub(r"<!--wiki:[^>]*-->|<!--/wiki-->", "", text)
        pieces[index] = re.sub(r"\{\{(ref|cite):\s*(.+?)\s*\}\}", note, text)
    text = "".join(pieces)
    if notes:
        text = text.rstrip() + "\n\n" + "\n".join(f"[^{number}]: {note}" for number, note in enumerate(notes, 1))
    return text


def build(data, render_canvas):
    """{relative path: bytes} for every page and file. render_canvas(block) gives PNG bytes or None."""
    pages, output = data["pages"], {}
    children = {}
    for key, page in pages.items():
        children.setdefault(page["parent"], []).append(key)

    attached, used = {}, set()
    for file_id, file in data["files"].items():
        stem, suffix = Path(file["name"]).stem, Path(file["name"]).suffix
        name = safe_name(stem, used) + suffix
        attached[file_id] = f"attachments/{name}"
        output[attached[file_id]] = file["blob"]

    paths, todo = {}, [("", "", {"attachments"})]  # (parent ID, folder, names used there)
    while todo:
        parent, folder, taken = todo.pop()
        for key in children.get(parent, []):
            name = safe_name(pages[key]["title"], taken)
            if key in children:
                inside = posixpath.join(folder, name)
                paths[key] = posixpath.join(inside, name + ".md")  # Obsidian's "folder note".
                todo.append((key, inside, {name.casefold()}))
            else:
                paths[key] = posixpath.join(folder, name + ".md")

    for key, path in paths.items():
        page = pages[key]
        embedded = set()

        def drawing(match):
            raw = render_canvas(match[0])
            if not raw:
                return match[0]
            name = f"attachments/{safe_name('canvas ' + Path(path).stem, used)}.png"
            output[name] = raw
            return f"![Canvas]({_relative(name, path)})"

        def address(match):
            kind, target = match[1], match[2]
            found = (paths if kind == "wiki" else attached).get(target)
            if found is None:
                return match[0]
            if kind == "asset":
                embedded.add(target)
            return f"]({_relative(found, path)})"

        body = canvas.BLOCK.sub(drawing, page["body"])
        body = _plain(body, data["records"])
        body = re.sub(r"\]\((wiki|asset):([0-9a-fA-F]{32})\)", address, body)
        body = re.sub(r"\[([^\[\]\n]*)\]\(wiki:[0-9a-fA-F]{32}\)", r"\1", body)  # Links to deleted pages.
        loose = [file_id for file_id, file in data["files"].items()
                 if key in file["pages"] and file_id not in embedded]
        if loose:
            listed = "\n".join(f"- [{Path(data['files'][i]['name']).stem}]({_relative(attached[i], path)})"
                               for i in loose)
            body = f"{body.rstrip()}\n\n## Attachments\n\n{listed}"
        header = []
        if page["tags"]:
            header += ["tags:", *(f"  - {json.dumps(re.sub(r'[ ]+', '-', tag), ensure_ascii=False)}"
                                  for tag in page["tags"])]
        if Path(path).stem != page["title"]:
            header += ["aliases:", f"  - {json.dumps(page['title'], ensure_ascii=False)}"]
        if header:
            body = "\n".join(["---", *header, "---", "", body])
        output[path] = (body.rstrip() + "\n").encode("utf-8")
    if data["records"]:
        output["references.bib"] = citations.to_bibtex(data["records"]).encode("utf-8")
    return output


def write(parent, name, files):
    """Put the files in a new folder inside parent and return it. Nothing existing is overwritten."""
    folder = parent / safe_name(name, {entry.name.casefold() for entry in parent.iterdir()})
    longest = max((len(str(folder / path)) for path in files), default=0)
    vault.require(longest < 260, "Some file names would be too long for Windows. Export to a shorter folder path.")
    folder.mkdir()
    for path, raw in files.items():
        target = folder / path
        target.parent.mkdir(parents=True, exist_ok=True)
        with open(target, "xb") as stream:
            stream.write(raw)
    return folder
