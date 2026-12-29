from io import BytesIO
from pathlib import Path
import tempfile
import unittest
from zipfile import ZipFile

import documents
import vault


class VaultTests(unittest.TestCase):
    def setUp(self):
        self.data = vault.new("My notes")
        self.a, self.b = vault.uid(), vault.uid()
        vault.update(self.data, self.a, vault.revision("Physics"))
        vault.update(self.data, self.b, vault.revision(
            "Optics", f"[Light](wiki:{self.a})", self.a, ["Science", "SCIENCE", "exam"]))
        for blob in (b"hello", b"dispersion"):
            key = vault.uid()
            self.data["files"][key] = dict(name="notes.txt", blob=blob, pages=[self.b])
        self.data["records"][vault.uid()] = {"file": key, "title": "Reading"}

    def test_portable_encrypted_roundtrip_and_authentication(self):
        raw = vault.pack(self.data)
        with ZipFile(BytesIO(raw)) as archive:
            self.assertIn(self.a.encode(), archive.read(f"pages/{self.b}.md"))
        protected = vault.pack(vault.unpack(raw), "passphrase")
        self.assertNotIn(b"dispersion", protected)
        self.assertEqual(self.data, vault.unpack(protected, "passphrase"))
        with self.assertRaises(ValueError):
            vault.unpack(protected, "wrong")
        with self.assertRaises(ValueError):
            vault.unpack(protected[:-1], "passphrase")

    def test_no_unsafe_entries_or_cycles(self):
        raw = BytesIO(vault.pack(self.data))
        with ZipFile(raw, "a") as z:
            z.writestr("../surprise", b"")
        with self.assertRaises(ValueError):
            vault.unpack(raw.getvalue())
        self.data["pages"][self.a]["parent"] = self.b
        with self.assertRaisesRegex(ValueError, "circular"):
            vault.pack(self.data)

    def test_stale_writer_does_not_replace_newer_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "example.wiki"
            token = vault.write(path, vault.pack(self.data))
            with self.assertRaises(FileExistsError):
                vault.write(path, b"other")
            vault.write(path, b"newer", token)
            with self.assertRaisesRegex(ValueError, "externally"):
                vault.write(path, b"stale", token)
            self.assertEqual(path.read_bytes(), b"newer")

    def test_document_search_with_scope_and_tags(self):
        texts, errors = documents.build_index(self.data["files"])
        self.assertFalse(errors)
        self.assertEqual(len(texts), 2)
        hits = list(documents.search(self.data, texts, "DISPERSION", {"exam", "science"}, self.a))
        self.assertEqual([(h[0], h[3]) for h in hits], [("File", "dispersion")])
        self.assertFalse(list(documents.search(self.data, texts, "", {"exam", "math"}, self.a)))

    def test_docx_reader(self):
        raw = BytesIO()
        with ZipFile(raw, "w") as doc:
            doc.writestr("word/document.xml", b'<doc xmlns="urn:test"><p><t>hello</t></p></doc>')
        self.assertEqual(documents.extract(".docx", raw.getvalue()), "hello")

    def test_restore_with_limit_preserves_current(self):
        self.data["limit"] = 1
        vault.update(self.data, self.a, vault.revision("Science"))
        old = self.data["pages"][self.a]["history"][0]
        vault.update(self.data, self.a, old)
        page = vault.unpack(vault.pack(self.data))["pages"][self.a]
        self.assertEqual(page["title"], "Physics")
        self.assertEqual([p["title"] for p in page["history"]], ["Science"])
