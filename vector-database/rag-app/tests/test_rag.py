"""Tests for rag.py. Fake embeddings and a fake chat model are used, so no API key
or network is needed. The chunking tests run on the real document in ../docs.

Run with:  python -m unittest -v
"""

import io
import json
import os
import shutil
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from langchain_core.embeddings import DeterministicFakeEmbedding
from langchain_core.language_models.fake_chat_models import FakeListChatModel

import rag


class ChunkingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.documents = rag.load_documents()
        cls.chunks = rag.split_documents(cls.documents)

    def test_loads_the_docs_folder(self):
        self.assertEqual([d.metadata["source"] for d in self.documents], ["ap_invoice_review_policy.txt"])

    def test_no_chunk_exceeds_500_characters(self):
        self.assertTrue(self.chunks)
        self.assertLessEqual(max(len(c.page_content) for c in self.chunks), 500)

    def test_windows_line_endings_are_gone(self):
        self.assertFalse(any("\r" in c.page_content for c in self.chunks))

    def test_short_paragraphs_stay_whole(self):
        # Splitting on \n first means every paragraph under ~450 characters
        # (room for overlap) should appear intact inside a single chunk.
        paragraphs = [p.strip() for p in self.documents[0].page_content.split("\n") if p.strip()]
        short = [p for p in paragraphs if len(p) <= 450]
        self.assertTrue(short)
        for paragraph in short:
            self.assertTrue(
                any(paragraph in c.page_content for c in self.chunks),
                f"paragraph was split: {paragraph[:60]!r}",
            )

    def test_long_paragraphs_are_split_at_sentence_ends(self):
        # A chunk cut from a long paragraph should usually end on a sentence.
        ends = [c.page_content.rstrip()[-1] for c in self.chunks]
        sentence_ends = sum(e in '.?!:"”’' for e in ends)
        self.assertGreater(sentence_ends / len(ends), 0.8)

    def test_chunks_are_numbered_and_keep_source(self):
        self.assertEqual([c.metadata["chunk"] for c in self.chunks], list(range(1, len(self.chunks) + 1)))
        self.assertTrue(all(c.metadata["source"] == "ap_invoice_review_policy.txt" for c in self.chunks))

    def test_chunk_report(self):
        report = rag.format_chunk_report(self.chunks)
        self.assertIn(f"{len(self.chunks)} chunks", report)
        self.assertIn("chunk_size=500, overlap=50", report)


class IndexTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.docs = self.tmp / "docs"
        self.docs.mkdir()
        (self.docs / "a.txt").write_text(
            "Cats are small domestic animals.\nDogs are loyal companions.\nThe economy grew by three percent.\n"
        )
        self.index_dir = self.tmp / "index"
        self.embeddings = DeterministicFakeEmbedding(size=32)

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def build(self, **kwargs):
        with redirect_stderr(io.StringIO()):
            return rag.load_or_build_index(self.embeddings, self.docs, self.index_dir, **kwargs)

    def test_builds_saves_and_reloads(self):
        self.build()
        self.assertTrue((self.index_dir / "index.faiss").exists())
        manifest = json.loads((self.index_dir / rag.MANIFEST_NAME).read_text())
        self.assertEqual(manifest["chunk_size"], 500)
        self.assertEqual(manifest["embedding_model"], "text-embedding-3-small")

        with mock.patch.object(rag, "build_index") as build:
            store = rag.load_or_build_index(self.embeddings, self.docs, self.index_dir)
        build.assert_not_called()  # loaded from disk
        self.assertEqual(store.index.ntotal, 1)  # 3 short lines fit in one 500-char chunk

    def test_rebuilds_when_docs_change(self):
        self.build()
        (self.docs / "b.txt").write_text("A brand new document.")
        self.assertFalse(rag.index_is_current(self.index_dir, rag.build_manifest(self.docs)))
        store = self.build()
        self.assertEqual(store.index.ntotal, 2)

    def test_rebuilds_when_settings_change(self):
        self.build()
        with mock.patch.object(rag, "CHUNK_SIZE", 20):
            self.assertFalse(rag.index_is_current(self.index_dir, rag.build_manifest(self.docs)))

    def test_rebuild_flag_forces_build(self):
        self.build()
        with mock.patch.object(rag, "build_index") as build:
            rag.load_or_build_index(self.embeddings, self.docs, self.index_dir, rebuild=True)
        build.assert_called_once()

    def test_empty_docs_folder_is_reported(self):
        empty = self.tmp / "empty"
        empty.mkdir()
        with self.assertRaises(SystemExit) as ctx:
            rag.load_documents(empty)
        self.assertIn("No .txt files", str(ctx.exception))


class AnswerTests(unittest.TestCase):
    def setUp(self):
        chunks = [
            rag.Document(page_content="Invoices are paid within 30 days of the invoice date.", metadata={"source": "s.txt", "chunk": 1}),
            rag.Document(page_content="Overbilled amounts are disputed in writing within 60 days.", metadata={"source": "s.txt", "chunk": 2}),
            rag.Document(page_content="Lines with no contract item are listed as not in contract.", metadata={"source": "s.txt", "chunk": 3}),
        ]
        self.store = rag.FAISS.from_documents(chunks, DeterministicFakeEmbedding(size=32))
        # A mock chat model, so the test can inspect the exact prompt sent.
        self.llm = mock.Mock()
        self.llm.invoke.return_value = SimpleNamespace(content="Invoices are paid within 30 days [1].")

    def test_prompt_contains_question_and_retrieved_chunks(self):
        answer = rag.answer_question(self.store, self.llm, "When are invoices paid?", k=2)
        self.assertEqual(answer.text, "Invoices are paid within 30 days [1].")
        self.assertEqual(len(answer.sources), 2)

        system, human = self.llm.invoke.call_args.args[0]
        self.assertEqual(human.content, "When are invoices paid?")
        self.assertIn("using only the numbered context passages", system.content)
        for i, (doc, _) in enumerate(answer.sources, start=1):
            self.assertIn(f"[{i}] {doc.page_content}", system.content)

    def test_format_answer_lists_sources(self):
        answer = rag.answer_question(self.store, self.llm, "When are invoices paid?", k=3)
        out = rag.format_answer(answer)
        self.assertTrue(out.startswith("Invoices are paid within 30 days [1]."))
        self.assertIn("Sources:", out)
        self.assertEqual(out.count("s.txt chunk"), 3)
        self.assertIn("distance", out)


class CliTests(unittest.TestCase):
    def test_missing_api_key(self):
        with mock.patch.dict(os.environ, {}, clear=True), \
             mock.patch.object(rag, "load_dotenv"), \
             self.assertRaises(SystemExit) as ctx:
            rag.require_api_key()
        self.assertIn("OPENAI_API_KEY is not set", str(ctx.exception))

    def test_chunks_flag_needs_no_key(self):
        out = io.StringIO()
        with mock.patch.dict(os.environ, {}, clear=True), redirect_stdout(out):
            code = rag.main(["--chunks"])
        self.assertEqual(code, 0)
        self.assertIn("chunk_size=500", out.getvalue())

    def test_rejects_bad_k(self):
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            rag.parse_args(["hi", "--k", "0"])

    def test_question_end_to_end_with_fakes(self):
        tmp = Path(tempfile.mkdtemp())
        try:
            docs = tmp / "docs"
            docs.mkdir()
            (docs / "a.txt").write_text("Exports will double in five years.\n")
            llm = FakeListChatModel(responses=["Exports will double [1]."])
            out = io.StringIO()
            with mock.patch.object(rag, "DOCS_DIR", docs), \
                 mock.patch.object(rag, "INDEX_DIR", tmp / "index"), \
                 mock.patch.object(rag, "require_api_key"), \
                 mock.patch.object(rag, "make_models", return_value=(DeterministicFakeEmbedding(size=16), llm)), \
                 mock.patch.object(rag.load_or_build_index, "__defaults__", (docs, tmp / "index", False)), \
                 redirect_stdout(out), redirect_stderr(io.StringIO()):
                code = rag.main(["What", "about", "exports?"])
            self.assertEqual(code, 0)
            self.assertIn("Exports will double [1].", out.getvalue())
            self.assertIn("a.txt chunk 1", out.getvalue())
        finally:
            shutil.rmtree(tmp)


if __name__ == "__main__":
    unittest.main()
