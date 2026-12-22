"""Tests for store.py against a fake in-memory Pinecone index. Run: python -m unittest -v"""

import os
import unittest
from unittest import mock

from fin_leakage_find_agent import store
from tests.fakes import FakeIndex


def make_pdf(pages: list[str]) -> bytes:
    """Build a minimal valid PDF with one line of Helvetica text per page."""
    objects = ["<< /Type /Catalog /Pages 2 0 R >>"]
    kids = " ".join(f"{4 + 2 * i} 0 R" for i in range(len(pages)))
    objects.append(f"<< /Type /Pages /Kids [{kids}] /Count {len(pages)} >>")
    objects.append("<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    for i, text in enumerate(pages):
        content_id = 5 + 2 * i
        objects.append(
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            f"/Resources << /Font << /F1 3 0 R >> >> /Contents {content_id} 0 R >>"
        )
        stream = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET"
        objects.append(f"<< /Length {len(stream)} >>\nstream\n{stream}\nendstream")
    out = b"%PDF-1.4\n"
    offsets = []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += f"{number} 0 obj\n{body}\nendobj\n".encode("latin-1")
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    out += "".join(f"{o:010d} 00000 n \n" for o in offsets).encode()
    out += f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    return out


class ChunkingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.path = store.DOCS_DIR / "sotu_address_obama.txt"
        cls.records = store.chunk_file(cls.path.name, cls.path.read_bytes())

    def test_chunks_are_at_most_500_characters(self):
        self.assertTrue(self.records)
        self.assertLessEqual(max(len(r["chunk_text"]) for r in self.records), 500)

    def test_no_windows_line_endings(self):
        self.assertFalse(any("\r" in r["chunk_text"] for r in self.records))

    def test_short_paragraphs_stay_whole(self):
        text = self.path.read_bytes().decode("utf-8").replace("\r\n", "\n")
        short = [p.strip() for p in text.split("\n") if p.strip() and len(p.strip()) <= 450]
        for paragraph in short:
            self.assertTrue(any(paragraph in r["chunk_text"] for r in self.records), paragraph[:60])

    def test_record_shape_and_ids(self):
        first = self.records[0]
        self.assertEqual(first["_id"], "sotu_address_obama.txt#1")
        self.assertEqual(first["file"], "sotu_address_obama.txt")
        self.assertEqual(first["chunk"], 1)
        self.assertNotIn("page", first)
        self.assertEqual(len({r["_id"] for r in self.records}), len(self.records))

    def test_markdown_and_bom(self):
        records = store.chunk_file("notes.md", "﻿# Title\r\nSome notes.".encode("utf-8"))
        self.assertEqual(records[0]["chunk_text"], "# Title\nSome notes.")

    def test_pdf_pages_are_tracked(self):
        records = store.chunk_file("report.pdf", make_pdf(["Revenue grew in spring.", "Costs fell in autumn."]))
        self.assertEqual([(r["page"], r["chunk"]) for r in records], [(1, 1), (2, 2)])
        self.assertIn("Revenue grew", records[0]["chunk_text"])
        self.assertIn("Costs fell", records[1]["chunk_text"])

    def test_rejects_unsupported_and_non_utf8(self):
        with self.assertRaisesRegex(ValueError, "unsupported"):
            store.chunk_file("data.csv", b"a,b")
        with self.assertRaisesRegex(ValueError, "not UTF-8"):
            store.chunk_file("bad.txt", b"\xff\xfe\xfa")


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.index = FakeIndex()
        self.kb = store.Store(self.index)

    def add(self, name, text):
        return self.kb.add_file(name, text.encode())

    def test_upserts_in_batches_of_at_most_96(self):
        text = "\n".join(f"Paragraph number {i} talks about topic {i} in some detail here." for i in range(800))
        count = self.add("big.txt", text)
        self.assertGreater(count, 96)
        self.assertLessEqual(max(self.index.documents.upsert_sizes), 96)
        self.assertEqual(sum(self.index.documents.upsert_sizes), count)

    def test_reupload_overwrites_and_removes_only_stale_chunks(self):
        self.add("a.txt", "\n".join(f"Line {i} " + "x" * 300 for i in range(6)))
        before = set(self.index.documents.docs)
        self.add("a.txt", "Line 0 is now the only line.")
        self.assertEqual(set(self.index.documents.docs), {"a.txt#1"})
        self.assertEqual(self.index.documents.docs["a.txt#1"]["chunk_text"], "Line 0 is now the only line.")
        # the chunk that still exists was overwritten, never deleted
        self.assertNotIn("a.txt#1", self.index.documents.deleted_ids)
        self.assertEqual(set(self.index.documents.deleted_ids), before - {"a.txt#1"})

    def test_reupload_does_not_touch_other_files(self):
        self.add("a.txt", "Apples are red.")
        self.add("ab.txt", "Bananas are yellow.")
        self.add("a.txt", "Apples are green.")
        self.assertIn("ab.txt#1", self.index.documents.docs)

    def test_list_and_delete_sources(self):
        self.add("a.txt", "Apples are red.")
        long_text = "Bananas are yellow.\n" + "More text. " * 60
        expected = len(store.chunk_file("b.md", long_text.encode()))
        self.assertGreater(expected, 1)
        self.add("b.md", long_text)
        self.assertEqual(self.kb.list_sources(), {"a.txt": 1, "b.md": expected})
        self.kb.delete_source("b.md")
        self.assertEqual(self.kb.list_sources(), {"a.txt": 1})

    def test_search_maps_fields(self):
        self.kb.add_file("report.pdf", make_pdf(["Revenue grew in spring.", "Costs fell in autumn."]))
        matches = self.kb.search("why did costs fall", k=2)
        self.assertEqual(matches[0].id, "report.pdf#2")
        self.assertEqual((matches[0].file, matches[0].page, matches[0].chunk), ("report.pdf", 2, 2))
        self.assertIn("Costs fell", matches[0].text)

    def test_empty_file_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "no text"):
            self.add("empty.txt", "   \n  ")

    def test_wait_until_searchable_times_out(self):
        self.assertFalse(self.kb.wait_until_searchable({"_id": "x#1", "chunk_text": "nothing"}, timeout_s=0))

    def test_progress_messages(self):
        messages = []
        self.kb.add_file("a.txt", b"Apples are red.", progress=messages.append)
        self.assertEqual(messages[0], "Split into 1 chunks")
        self.assertTrue(any("Uploaded 1 of 1" in m for m in messages))


class HelperTests(unittest.TestCase):
    def test_iter_ids_reads_record_ids(self):
        from pinecone.models.documents.responses import ListedDocumentRecord

        listing = [ListedDocumentRecord(id="a#1"), ListedDocumentRecord(id="b#2")]
        self.assertEqual(list(store._iter_ids(listing)), ["a#1", "b#2"])

    def test_search_reads_real_sdk_documents(self):
        from pinecone.models.documents.document import Document
        from types import SimpleNamespace

        doc = Document({"_id": "r.pdf#3", "_score": 0.87, "chunk_text": "Costs fell.", "source": "r.pdf", "chunk": 3, "page": 2})
        index = SimpleNamespace(documents=SimpleNamespace(search=lambda **kw: SimpleNamespace(matches=[doc])))
        (match,) = store.Store(index).search("costs")
        self.assertEqual((match.id, match.score, match.text, match.file, match.chunk, match.page),
                         ("r.pdf#3", 0.87, "Costs fell.", "r.pdf", 3, 2))

    def test_schema_builds_with_real_sdk(self):
        from pinecone import SchemaBuilder

        schema = SchemaBuilder().add_string_field("chunk_text", full_text_search={"language": "en"}, embed={}).build()
        self.assertEqual(
            schema,
            {"fields": {"chunk_text": {"type": "string", "full_text_search": {"language": "en"}, "embed": {}}}},
        )


class EnsureIndexTests(unittest.TestCase):
    def fake_pc(self, exists, field=None):
        from types import SimpleNamespace

        indexes = mock.Mock()
        indexes.exists.return_value = exists
        indexes.describe.return_value = SimpleNamespace(schema=SimpleNamespace(fields={"chunk_text": field} if field else {}))
        return SimpleNamespace(indexes=indexes)

    def test_creates_index_when_missing(self):
        pc = self.fake_pc(exists=False)
        store.ensure_index(pc, "rag-docs")
        kwargs = pc.indexes.create.call_args.kwargs
        self.assertEqual(kwargs["name"], "rag-docs")
        self.assertEqual(kwargs["schema"]["fields"]["chunk_text"]["embed"], {})
        self.assertEqual(kwargs["deployment"], {"deployment_type": "managed", "cloud": "aws", "region": "us-east-1"})

    def test_reuses_matching_index(self):
        from types import SimpleNamespace

        pc = self.fake_pc(exists=True, field=SimpleNamespace(embed={"model": "llama-text-embed-v2"}, full_text_search={"language": "en"}))
        store.ensure_index(pc, "rag-docs")
        pc.indexes.create.assert_not_called()

    def test_rejects_index_with_other_schema(self):
        pc = self.fake_pc(exists=True)
        with self.assertRaisesRegex(RuntimeError, "different name"):
            store.ensure_index(pc, "rag-docs")

    def test_iter_files(self):
        files = store.iter_files([store.DOCS_DIR])
        self.assertIn("sotu_address_obama.txt", [f.name for f in files])
        with self.assertRaisesRegex(ValueError, "does not exist"):
            store.iter_files([store.DOCS_DIR / "missing.txt"])

    def test_missing_keys(self):
        with mock.patch.dict(os.environ, {"OPENAI_API_KEY": "x"}, clear=True), mock.patch.object(store, "load_dotenv"):
            self.assertEqual(store.missing_keys(), ["PINECONE_API_KEY"])


class PathTests(unittest.TestCase):
    """store.py lives inside the fin_leakage_find_agent package; its paths must still point outside it."""

    def test_project_dir_is_the_app_folder(self):
        self.assertEqual(store.PROJECT_DIR.name, "Fin_leakage_find_Agent")
        self.assertTrue((store.PROJECT_DIR / "cli.py").is_file())

    def test_docs_dir_finds_the_contracts(self):
        pdfs = sorted(p.name for p in store.DOCS_DIR.glob("*.pdf"))
        self.assertEqual(len(pdfs), 4)
        self.assertIn("Nimbus_Wireless_Acme_Agreement.pdf", pdfs)

    def test_env_file_is_loaded_from_the_app_folder(self):
        with mock.patch.object(store, "load_dotenv") as load:
            store.missing_keys()
        load.assert_called_once_with(store.PROJECT_DIR / ".env")


if __name__ == "__main__":
    unittest.main()
