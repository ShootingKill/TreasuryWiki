"""Versioned, self-contained snapshots. Never extract archive paths to disk."""
from datetime import datetime, timezone
from functools import lru_cache
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import re
import tempfile
from uuid import uuid4
from zipfile import BadZipFile, ZIP_STORED, ZipFile

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt
from PyQt6.QtCore import QLockFile

MB = 1024 ** 2
MAX = 128 * MB
FILE_MAX = 25 * MB
MAGIC = b"WIKI-AES1"
ID = re.compile("[a-f0-9]{32}")
IMAGES = {".png", ".jpg", ".jpeg"}
DOCUMENTS = {".txt", ".md", ".pdf", ".docx"}
LINK = re.compile(r"[(\"]wiki:([0-9a-f]{32})[)\"]")  # Markdown links and canvas page cards.


def uid():
    return uuid4().hex


def new(name):
    return dict(version=1, id=uid(), name=name, pages={}, files={}, records={},
                limit=0, index=False, pending=True, sync={})


def revision(title, body="", parent="", tags=()):
    return dict(title=title.strip(), body=body, parent=parent,
                tags=sorted({t.strip().casefold() for t in tags if t.strip()}),
                saved=datetime.now(timezone.utc).isoformat(timespec="seconds"))


def update(data, key, rev):
    old = data["pages"].get(key)
    history = []
    if old:
        history = [{k: v for k, v in old.items() if k != "history"}, *old["history"]]
    data["pages"][key] = dict(rev, history=history[:data["limit"] or None])


def subtree(pages, root):
    children = {}
    for k, page in pages.items():
        children.setdefault(page["parent"], []).append(k)
    result, todo = set(), [root]
    while todo:
        key = todo.pop()
        if key not in result:
            result.add(key)
            todo.extend(children.get(key, []))
    return result


def require(condition, message="Invalid wiki data or unsupported format"):
    if not condition:
        raise ValueError(message)


def valid_name(name):
    return (isinstance(name, str) and 0 < len(name) <= 255
            and not re.search(r'[\\/:*?"<>|\x00-\x1f]', name)
            and not name.endswith((" ", "."))
            and not re.fullmatch(r"(?i:con|prn|aux|nul|com\d|lpt\d)", name.split(".")[0]))


def _validate_page(page):
    require(type(page) is dict and type(page["history"]) is list)
    for rev in [page, *page["history"]]:
        fields = {"title", "body", "tags", "parent", "saved"}
        require(set(rev) == (fields | {"history"} if rev is page else fields))
        require(all(isinstance(rev[k], str) for k in fields - {"tags"}))
        require(rev["title"].strip(), "Enter a page title.")
        require(not rev["parent"] or ID.fullmatch(rev["parent"]))
        require(type(rev["tags"]) is list and all(isinstance(t, str) and "," not in t for t in rev["tags"]))
        require(rev["tags"] == sorted({t.strip().casefold() for t in rev["tags"] if t.strip()}))


def validate(data):
    # "trash" is only present while the recycle bin holds pages, so other wikis stay readable by older releases.
    require(type(data) is dict and set(data) - {"trash"} == set(new("")))
    require(type(data["version"]) is int and data["version"] == 1,
            "Unsupported wiki version. Open with a compatible release.")
    require(ID.fullmatch(data["id"]) and isinstance(data["name"], str) and data["name"].strip())
    require(type(data["index"]) is bool and type(data["pending"]) is bool)
    require(type(data["limit"]) is int and 0 <= data["limit"] <= 1000000)
    require(isinstance(data["sync"], dict))
    for section in ("pages", "files", "records"):
        require(isinstance(data[section], dict) and all(ID.fullmatch(k) for k in data[section]))
    for f in data["files"].values():
        require(set(f) == {"name", "blob", "pages"} and valid_name(f["name"]),
                "Unsafe filename or missing attachment")
        require(isinstance(f["blob"], bytes) and len(f["blob"]) <= FILE_MAX)
        require(type(f["pages"]) is list and all(p in data["pages"] for p in f["pages"]))
    for record in data["records"].values():
        require(isinstance(record, dict) and all(isinstance(v, str) for v in record.values()))
        require(not record.get("file") or record["file"] in data["files"])
    for key, page in data["pages"].items():
        _validate_page(page)
        seen = set()
        while key:
            require(key in data["pages"] and key not in seen and len(seen) < 128,
                    "Missing parent, circular hierarchy or more than 128 levels.")
            seen.add(key)
            key = data["pages"][key]["parent"]
    require(type(data.get("trash", {})) is dict)
    for key, entry in data.get("trash", {}).items():
        require(ID.fullmatch(key) and type(entry) is dict and set(entry) == {"deleted", "root", "pages", "files"})
        require(isinstance(entry["deleted"], str) and entry["root"] in entry["pages"])
        for page_key, page in entry["pages"].items():
            require(ID.fullmatch(page_key))
            _validate_page(page)
        require(all(type(pages) is list and all(p in entry["pages"] for p in pages)
                    for pages in entry["files"].values()))


def trash_pages(data, root):
    """Move a page and its subpages into the recycle bin."""
    keys = subtree(data["pages"], root)
    entry = dict(deleted=datetime.now(timezone.utc).isoformat(timespec="seconds"), root=root,
                 pages={k: data["pages"].pop(k) for k in [k for k in data["pages"] if k in keys]}, files={})
    for file_key, file in data["files"].items():
        removed = [k for k in file["pages"] if k in keys]
        if removed:
            entry["files"][file_key] = removed
            file["pages"] = [k for k in file["pages"] if k not in keys]
    data.setdefault("trash", {})[uid()] = entry


def restore_pages(data, entry_key):
    entry = data["trash"].pop(entry_key)
    require(not entry["pages"].keys() & data["pages"].keys(), "These pages already exist.")
    data["pages"].update(entry["pages"])
    # The former parent may itself have been deleted.
    if data["pages"][entry["root"]]["parent"] not in data["pages"]:
        data["pages"][entry["root"]]["parent"] = ""
    for file_key, pages in entry["files"].items():
        file = data["files"].get(file_key)
        if file:
            file["pages"] += [k for k in pages if k not in file["pages"]]
    if not data["trash"]:
        del data["trash"]
    return entry["root"]


def draft_path(path):
    return path.with_name(path.name + ".draft")


_DRAFT = b"WIKI-DRAFT1"
_DRAFT_SALT = os.urandom(16)


@lru_cache(maxsize=4)
def _draft_cipher(password, salt):
    return cipher(password, salt)  # Deriving the key once keeps frequent draft writes quick.


def write_draft(path, draft, password=""):
    """Keep unsaved edits beside the wiki, encrypted when the wiki is."""
    raw = json.dumps(draft, ensure_ascii=False).encode()
    if password:
        nonce = os.urandom(12)
        raw = _DRAFT + _DRAFT_SALT + nonce + _draft_cipher(password, _DRAFT_SALT).encrypt(nonce, raw, _DRAFT)
    target = draft_path(path)
    temp = target.with_name(target.name + ".tmp")
    temp.write_bytes(raw)
    os.replace(temp, target)


def read_draft(path, password=""):
    """The saved draft, or None if there is none. Raises ValueError if unreadable."""
    target = draft_path(path)
    if not target.exists():
        return None
    raw = read(target)
    try:
        if raw.startswith(_DRAFT):
            payload = raw[len(_DRAFT):]
            raw = _draft_cipher(password, payload[:16]).decrypt(payload[16:28], payload[28:], _DRAFT)
        draft = json.loads(raw.decode())
        require(all(isinstance(draft[name], str) for name in ("wiki", "page", "title", "tags", "body")))
    except (InvalidTag, KeyError, TypeError, UnicodeError, ValueError):
        raise ValueError("The recovery draft is damaged or uses another password.") from None
    return draft


def cipher(password, salt):
    key = Scrypt(salt=salt, length=32, n=2**16, r=8, p=1).derive(password.encode())
    return AESGCM(key)


def pack(data, password=""):
    validate(data)
    meta = dict(data, pages={}, files={})
    buffer = BytesIO()
    with ZipFile(buffer, "w") as archive:
        for key, page in data["pages"].items():
            meta["pages"][key] = {k: v for k, v in page.items() if k != "body"}
            archive.writestr(f"pages/{key}.md", page["body"].encode())
        for key, f in data["files"].items():
            meta["files"][key] = dict(name=f["name"], pages=f["pages"])
            archive.writestr(f"files/{key}", f["blob"])
        archive.writestr("wiki.json", json.dumps(meta, ensure_ascii=False, allow_nan=False).encode())
    raw = buffer.getvalue()
    require(len(raw) <= MAX - 64, "Wiki exceeds the 128 MiB snapshot limit.")
    if password:
        salt, nonce = os.urandom(16), os.urandom(12)
        return MAGIC + salt + nonce + cipher(password, salt).encrypt(nonce, raw, MAGIC)
    return raw


def unique(pairs):
    obj = dict(pairs)
    require(len(obj) == len(pairs), "Duplicate metadata key")
    return obj


def unpack(raw, password=""):
    require(len(raw) <= MAX, "Wiki exceeds 128 MiB.")
    if raw.startswith(MAGIC):
        require(password and len(raw) >= len(MAGIC) + 44, "Encrypted wiki requires a password.")
        payload = raw[len(MAGIC):]
        try:
            raw = cipher(password, payload[:16]).decrypt(payload[16:28], payload[28:], MAGIC)
        except InvalidTag:
            raise ValueError("Wrong password or damaged encrypted wiki.") from None
    elif password:
        raise ValueError("Expected an encrypted snapshot.")
    try:
        with ZipFile(BytesIO(raw)) as z:
            entries = z.infolist()
            names = {i.orig_filename for i in entries}
            require(len(names) == len(entries) and sum(i.file_size for i in entries) <= MAX)
            require(all(i.compress_type == ZIP_STORED and i.file_size == i.compress_size
                        and i.filename == i.orig_filename and not i.flag_bits & 1 for i in entries))
            data = json.loads(z.read("wiki.json").decode(), object_pairs_hook=unique)
            expected = {"wiki.json"}
            for k, page in data["pages"].items():
                require(ID.fullmatch(k) and "body" not in page)
                path = f"pages/{k}.md"
                expected.add(path)
                page["body"] = z.read(path).decode()
            for k, f in data["files"].items():
                require(ID.fullmatch(k) and "blob" not in f)
                path = f"files/{k}"
                expected.add(path)
                require(z.getinfo(path).file_size <= FILE_MAX, "Attachment exceeds 25 MiB.")
                f["blob"] = z.read(path)
            require(names == expected, "Unexpected or unsafe archive paths.")
            validate(data)
            return data
    except (BadZipFile, KeyError, AttributeError, TypeError, RecursionError, NotImplementedError):
        raise ValueError("Invalid wiki archive or missing page/attachment.") from None


def read(path: Path, limit=MAX):
    with path.open("rb") as stream:
        raw = stream.read(limit + 1)
    require(len(raw) <= limit, f"{path.name} exceeds {limit // MB} MiB.")
    return raw


def digest(raw):
    return sha256(raw).digest()


def write(path: Path, raw, previous=None):
    lock = QLockFile(str(path) + ".lock")
    require(lock.tryLock(0), "File busy or folder not writable. Retry or choose another location.")
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
            temp = Path(tmp.name)
            tmp.write(raw)
            tmp.flush()
            os.fsync(tmp.fileno())
        if previous is None:
            os.link(temp, path)
        else:
            require(not path.is_symlink() and digest(read(path)) == previous,
                    "File changed externally. Save a recovery copy before reopening.")
            os.replace(temp, path)
        return digest(raw)
    finally:
        lock.unlock()
        if "temp" in locals():
            temp.unlink(missing_ok=True)
