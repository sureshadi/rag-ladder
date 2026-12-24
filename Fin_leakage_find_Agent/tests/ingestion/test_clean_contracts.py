"""Step 2, clean_contracts.py: line endings, page boilerplate and table rows."""

import unittest

from ingestion import read_contracts
from ingestion.clean_contracts import normalise_newlines, remove_boilerplate, tidy_tables
from ingestion.read_contracts import Line, read_pdf_lines

NIMBUS = read_contracts.DOCS_DIR / "Nimbus_Wireless_Acme_Agreement.pdf"
FOOTER = "Fictional sample contract for training use only. Not legal advice.   NW-BSA-2027-0418 | Page 1"


class NormaliseNewlinesTests(unittest.TestCase):
    def test_windows_and_old_mac_endings(self):
        self.assertEqual(normalise_newlines("a\r\nb\rc\nd"), "a\nb\nc\nd")


class RemoveBoilerplateTests(unittest.TestCase):
    def test_drops_footer_and_blank_lines_only(self):
        lines = [Line(1, FOOTER), Line(1, "1. Term and Renewal"), Line(1, "   "), Line(2, "  1.1 The term is 36 months.")]
        self.assertEqual(remove_boilerplate(lines), [lines[1], lines[3]])

    def test_real_contract_has_no_footer_left(self):
        raw = read_pdf_lines(NIMBUS.read_bytes())
        cleaned = remove_boilerplate(raw)
        self.assertLess(len(cleaned), len(raw))
        self.assertFalse(any("Fictional sample contract" in line.text for line in cleaned))
        self.assertFalse(any(not line.text.strip() for line in cleaned))


class TidyTablesTests(unittest.TestCase):
    def test_rows_become_label_value_and_wrapped_values_rejoin(self):
        lines = [
            Line(1, "Rate plan        Nimbus Business Unlimited"),
            Line(1, "                 with hotspot"),
            Line(1, "Plain sentence after the table."),
        ]
        self.assertEqual(
            tidy_tables(lines),
            "Rate plan: Nimbus Business Unlimited with hotspot\nPlain sentence after the table.",
        )

    def test_ordinary_text_is_only_stripped(self):
        self.assertEqual(tidy_tables([Line(1, "   6.1 Fees apply.")]), "6.1 Fees apply.")


if __name__ == "__main__":
    unittest.main()
