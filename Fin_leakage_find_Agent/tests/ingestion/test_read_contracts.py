"""Step 1, read_contracts.py: finding files and getting their text out, unchanged."""

import tempfile
import unittest
from pathlib import Path

from ingestion import read_contracts
from ingestion.read_contracts import Line, find_files, read_file, read_pdf_lines
from tests.fakes import make_pdf

NIMBUS = read_contracts.DOCS_DIR / "Nimbus_Wireless_Acme_Agreement.pdf"


class FindFilesTests(unittest.TestCase):
    def test_folder_gives_supported_files_sorted(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            for name in ("b.md", "a.txt", "c.pdf", "skip.csv", "sub/d.txt"):
                (root / name).parent.mkdir(exist_ok=True)
                (root / name).write_bytes(b"x")
            found = [p.relative_to(root).as_posix() for p in find_files([root])]
        self.assertEqual(found, ["a.txt", "b.md", "c.pdf", "sub/d.txt"])

    def test_a_named_file_is_kept_whatever_its_type(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "notes.csv"
            path.write_bytes(b"x")
            self.assertEqual(find_files([path]), [path])  # read_file rejects it later, with a clear message

    def test_missing_path_is_an_error(self):
        with self.assertRaisesRegex(ValueError, "does not exist"):
            find_files([Path("no/such/file.txt")])


class ReadFileTests(unittest.TestCase):
    def test_text_file_is_one_piece_without_byte_order_mark(self):
        self.assertEqual(read_file("a.md", "﻿# Title\r\nBody".encode("utf-8")), [(None, "# Title\r\nBody")])

    def test_pdf_gives_one_piece_per_page(self):
        pieces = read_file("r.pdf", make_pdf(["First page.", "Second page."]))
        self.assertEqual([page for page, _ in pieces], [1, 2])
        self.assertIn("Second page.", pieces[1][1])

    def test_unsupported_type_and_bad_encoding(self):
        with self.assertRaisesRegex(ValueError, "unsupported file type"):
            read_file("data.csv", b"a,b")
        with self.assertRaisesRegex(ValueError, "not UTF-8"):
            read_file("bad.txt", b"\xff\xfe\xfa")


class ReadPdfLinesTests(unittest.TestCase):
    def test_lines_are_page_tagged_and_right_stripped(self):
        lines = read_pdf_lines(make_pdf(["Alpha", "Beta"]))
        texts = {line.page: line.text.strip() for line in lines if line.text.strip()}
        self.assertEqual(texts, {1: "Alpha", 2: "Beta"})
        self.assertTrue(all(line.text == line.text.rstrip() for line in lines))

    def test_nothing_is_removed_yet(self):
        """Boilerplate and blank lines are still there: removing them is step 2."""
        lines = read_pdf_lines(NIMBUS.read_bytes())
        self.assertTrue(any(line.text.strip().startswith("Fictional sample contract") for line in lines))
        self.assertIsInstance(lines[0], Line)


if __name__ == "__main__":
    unittest.main()
