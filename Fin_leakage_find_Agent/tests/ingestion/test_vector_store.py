"""Tests for vector_store.py and the ingest steps, against a fake in-memory Pinecone index."""

import os
import unittest
from unittest import mock

from ingestion import config
from ingestion import chunk_contracts, read_contracts, vector_store
from ingestion.ingest_contracts import ingest_file, remove_file
from tests.fakes import POLICY, FakeIndex, make_pdf


class ChunkingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.path = POLICY
        cls.records = chunk_contracts.chunk_file(cls.path.name, cls.path.read_bytes())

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
        self.assertEqual(first["_id"], "ap_invoice_review_policy.md#1")
        self.assertEqual(first["file"], "ap_invoice_review_policy.md")
        self.assertEqual(first["chunk"], 1)
        self.assertNotIn("page", first)
        self.assertEqual(len({r["_id"] for r in self.records}), len(self.records))

    def test_markdown_and_bom(self):
        records = chunk_contracts.chunk_file("notes.md", "﻿# Title\r\nSome notes.".encode("utf-8"))
        self.assertEqual(records[0]["chunk_text"], "# Title\nSome notes.")

    def test_pdf_pages_are_tracked(self):
        records = chunk_contracts.chunk_file("report.pdf", make_pdf(["Revenue grew in spring.", "Costs fell in autumn."]))
        self.assertEqual([(r["page"], r["chunk"]) for r in records], [(1, 1), (2, 2)])
        self.assertIn("Revenue grew", records[0]["chunk_text"])
        self.assertIn("Costs fell", records[1]["chunk_text"])

    def test_rejects_unsupported_and_non_utf8(self):
        with self.assertRaisesRegex(ValueError, "unsupported"):
            chunk_contracts.chunk_file("data.csv", b"a,b")
        with self.assertRaisesRegex(ValueError, "not UTF-8"):
            chunk_contracts.chunk_file("bad.txt", b"\xff\xfe\xfa")


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.index = FakeIndex()
        self.kb = vector_store.Store(self.index)

    def add(self, name, text):
        return ingest_file(self.kb, name, text.encode())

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
        expected = len(chunk_contracts.chunk_file("b.md", long_text.encode()))
        self.assertGreater(expected, 1)
        self.add("b.md", long_text)
        self.assertEqual(self.kb.list_sources(), {"a.txt": 1, "b.md": expected})
        remove_file(self.kb, "b.md")
        self.assertEqual(self.kb.list_sources(), {"a.txt": 1})

    def test_search_maps_fields(self):
        ingest_file(self.kb, "report.pdf", make_pdf(["Revenue grew in spring.", "Costs fell in autumn."]))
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
        ingest_file(self.kb, "a.txt", b"Apples are red.", progress=messages.append)
        self.assertEqual(messages[0], "Split into 1 chunks")
        self.assertTrue(any("Uploaded 1 of 1" in m for m in messages))


class HelperTests(unittest.TestCase):
    def test_iter_ids_reads_record_ids(self):
        from pinecone.models.documents.responses import ListedDocumentRecord

        listing = [ListedDocumentRecord(id="a#1"), ListedDocumentRecord(id="b#2")]
        self.assertEqual(list(vector_store._iter_ids(listing)), ["a#1", "b#2"])

    def test_search_reads_real_sdk_documents(self):
        from pinecone.models.documents.document import Document
        from types import SimpleNamespace

        doc = Document({"_id": "r.pdf#3", "_score": 0.87, "chunk_text": "Costs fell.", "source": "r.pdf", "chunk": 3, "page": 2})
        index = SimpleNamespace(documents=SimpleNamespace(search=lambda **kw: SimpleNamespace(matches=[doc])))
        (match,) = vector_store.Store(index).search("costs")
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
        vector_store.ensure_index(pc, "rag-docs")
        kwargs = pc.indexes.create.call_args.kwargs
        self.assertEqual(kwargs["name"], "rag-docs")
        self.assertEqual(kwargs["schema"]["fields"]["chunk_text"]["embed"], {})
        self.assertEqual(kwargs["deployment"], {"deployment_type": "managed", "cloud": "aws", "region": "us-east-1"})

    def test_reuses_matching_index(self):
        from types import SimpleNamespace

        pc = self.fake_pc(exists=True, field=SimpleNamespace(embed={"model": "llama-text-embed-v2"}, full_text_search={"language": "en"}))
        vector_store.ensure_index(pc, "rag-docs")
        pc.indexes.create.assert_not_called()

    def test_rejects_index_with_other_schema(self):
        pc = self.fake_pc(exists=True)
        with self.assertRaisesRegex(RuntimeError, "different name"):
            vector_store.ensure_index(pc, "rag-docs")

    def test_find_files(self):
        files = read_contracts.find_files([read_contracts.DOCS_DIR])
        self.assertEqual(sorted(f.suffix for f in files), [".pdf"] * 4)  # the JSON price lists are skipped
        with self.assertRaisesRegex(ValueError, "does not exist"):
            read_contracts.find_files([read_contracts.DOCS_DIR / "missing.txt"])

    def test_missing_keys(self):
        with mock.patch.dict(os.environ, {"OPENAI_API_KEY": "x"}, clear=True), mock.patch.object(config, "load_dotenv"):
            self.assertEqual(config.missing_keys(), ["PINECONE_API_KEY"])


class PathTests(unittest.TestCase):
    """ingestion/config.py sits one level down; the paths it builds must point to the app folder and the docs."""

    def test_project_dir_is_the_app_folder(self):
        self.assertEqual(config.PROJECT_DIR.name, "Fin_leakage_find_Agent")
        self.assertTrue((config.PROJECT_DIR / "app" / "cli.py").is_file())

    def test_docs_dir_finds_the_contracts(self):
        pdfs = sorted(p.name for p in read_contracts.DOCS_DIR.glob("*.pdf"))
        self.assertEqual(len(pdfs), 4)
        self.assertIn("Nimbus_Wireless_Acme_Agreement.pdf", pdfs)

    def test_env_file_is_loaded_from_the_app_folder(self):
        with mock.patch.object(config, "load_dotenv") as load:
            config.missing_keys()
        load.assert_called_once_with(config.PROJECT_DIR / ".env")


if __name__ == "__main__":
    unittest.main()
