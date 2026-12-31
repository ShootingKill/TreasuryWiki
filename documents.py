from io import BytesIO
from pathlib import Path
import subprocess
import sys
from zipfile import ZipFile

from vault import MB, DOCUMENTS, require, subtree
import canvas


def extract(ext, raw):
    if ext in (".txt", ".md"):
        return raw.decode("utf-8-sig")
    if ext == ".docx":
        from defusedxml.ElementTree import fromstring
        with ZipFile(BytesIO(raw)) as archive:
            with archive.open("word/document.xml") as body:
                xml = body.read(16 * MB + 1)
                require(len(xml) <= 16 * MB)
                root = fromstring(xml)
        return "\n".join("".join(t.text or "" for t in p.iterfind(".//{*}t"))
                         for p in root.iterfind(".//{*}p"))
    if ext == ".pdf":
        from pypdf import PdfReader
        reader = PdfReader(BytesIO(raw))
        require(len(reader.pages) <= 500)
        return "\n".join(page.extract_text() for page in reader.pages)
    raise ValueError("Unsupported document")


def build_index(files):
    texts, errors = {}, []
    command = ([str(Path(sys.executable).with_name("WikiExtract.exe"))]
               if getattr(sys, "frozen", False) else [sys.executable, __file__])
    for key, file in files.items():
        ext = Path(file["name"]).suffix.lower()
        if ext not in DOCUMENTS:
            continue
        try:
            child = subprocess.run([*command, ext], input=file["blob"],
                                   stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                                   timeout=25, check=True)
            texts[key] = child.stdout.decode()
        except (subprocess.SubprocessError, OSError, UnicodeError):
            errors.append(file["name"])
    return texts, errors


def search(data, texts, query, tags, root):
    pages = data["pages"]
    scope = subtree(pages, root) if root else set(pages)
    scope = {k for k in scope if tags.issubset(pages[k]["tags"])}
    needle = query.strip().casefold()

    def match(kind, key, title, body):
        pos = body.casefold().find(needle)
        if pos >= 0 or needle in title.casefold():
            snippet = body[max(0, pos-32):pos+72].replace("\n", " ") if pos >= 0 else ""
            yield kind, key, title, snippet

    for k, p in pages.items():
        if k in scope:
            yield from match("Page", k, p["title"], canvas.searchable(p["body"]))
    if needle:
        for k, file in data["files"].items():
            if not (tags or root) or scope.intersection(file["pages"]):
                yield from match("File", k, file["name"], texts.get(k, ""))


if __name__ == "__main__":
    text = extract(sys.argv[1], sys.stdin.buffer.read())
    require(text.strip() and len(text) <= 4 * MB)
    sys.stdout.buffer.write(text.encode())
