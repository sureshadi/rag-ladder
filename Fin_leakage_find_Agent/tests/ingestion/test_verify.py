"""Tests for `python -m app.cli verify`: local chunking compared with Pinecone, without writing anything."""

import io
import shutil
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

from ingestion import config
from app import cli
from ingestion import read_contracts, vector_store
from ingestion.ingest_contracts import ingest_file
from tests.fakes import FakeIndex

NIMBUS = "Nimbus_Wireless_Acme_Agreement.pdf"
SPEECH = "sotu_address_obama.txt"


class VerifyTests(unittest.TestCase):
    def setUp(self):
        self.index = FakeIndex()
        self.kb = vector_store.Store(self.index)
        for name in (NIMBUS, SPEECH):
            ingest_file(self.kb, name, (read_contracts.DOCS_DIR / name).read_bytes())
        self.uploads_before = list(self.index.documents.upsert_sizes)
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)

    def run_verify(self, paths):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(config, "missing_keys", return_value=["OPENAI_API_KEY"]), \
             mock.patch.object(vector_store, "connect", return_value=self.kb), \
             redirect_stdout(out), redirect_stderr(err):
            code = cli.main(["verify", *map(str, paths)])
        return code, out.getvalue()

    def assert_nothing_written(self):
        self.assertEqual(self.index.documents.upsert_sizes, self.uploads_before)
        self.assertEqual(self.index.documents.deleted_ids, [])

    def test_unchanged_files_match(self):
        code, out = self.run_verify([read_contracts.DOCS_DIR / NIMBUS, read_contracts.DOCS_DIR / SPEECH])
        self.assertEqual(code, 0)
        self.assertIn(f"OK        {NIMBUS}: 10 chunks, same IDs as in the vector DB", out)
        self.assertIn(f"OK        {SPEECH}: 122 chunks", out)
        self.assertIn("2 of 2 files match the vector DB.", out)
        self.assert_nothing_written()

    def test_file_not_stored_yet(self):
        code, out = self.run_verify([read_contracts.DOCS_DIR / "Vertex_Mobile_Acme_Agreement.pdf"])
        self.assertEqual(code, 1)
        self.assertIn("NOT STORED Vertex_Mobile_Acme_Agreement.pdf: 10 chunks locally, none in the vector DB", out)
        self.assert_nothing_written()

    def test_changed_file_shows_added_and_removed_ids(self):
        path = self.tmp / "notes.txt"
        path.write_text("\n".join(f"Paragraph {i} " + "x" * 400 for i in range(4)))
        ingest_file(self.kb, path.name, path.read_bytes())          # 4 chunks stored
        self.uploads_before = list(self.index.documents.upsert_sizes)
        path.write_text("\n".join(f"Paragraph {i} " + "x" * 400 for i in range(6)))  # now 6 locally
        code, out = self.run_verify([path])
        self.assertEqual(code, 1)
        self.assertIn("DIFFERS   notes.txt: 6 chunks locally, 4 in the vector DB", out)
        self.assertIn("ingest would add:    notes.txt#5, notes.txt#6", out)
        self.assertNotIn("would remove", out)
        self.assert_nothing_written()

    def test_extra_chunks_in_pinecone_are_reported(self):
        self.index.documents.upsert(vector_store.NAMESPACE, [{"_id": "nimbus-s10", "chunk_text": "stray", "file": NIMBUS}])
        self.uploads_before = list(self.index.documents.upsert_sizes)
        code, out = self.run_verify([read_contracts.DOCS_DIR / NIMBUS])
        self.assertEqual(code, 1)
        self.assertIn(f"DIFFERS   {NIMBUS}: 10 chunks locally, 11 in the vector DB", out)
        self.assertIn("ingest would remove: nimbus-s10", out)
        self.assert_nothing_written()

    def test_unreadable_file_is_an_error_not_a_crash(self):
        bad = self.tmp / "bad.txt"
        bad.write_bytes(b"\xff\xfe\xfa")
        code, out = self.run_verify([bad, read_contracts.DOCS_DIR / NIMBUS])
        self.assertEqual(code, 1)
        self.assertIn("ERROR     bad.txt: bad.txt: not UTF-8 text", out)
        self.assertIn(f"OK        {NIMBUS}", out)
        self.assertIn("1 of 2 files match the vector DB.", out)

    def test_needs_only_the_pinecone_key(self):
        code, _ = self.run_verify([read_contracts.DOCS_DIR / NIMBUS])  # OPENAI_API_KEY reported missing
        self.assertEqual(code, 0)

    def test_long_id_lists_are_shortened(self):
        self.assertEqual(cli.preview([f"a#{i}" for i in range(8)]), "a#0, a#1, a#2, a#3, a#4 (+3 more)")


if __name__ == "__main__":
    unittest.main()
