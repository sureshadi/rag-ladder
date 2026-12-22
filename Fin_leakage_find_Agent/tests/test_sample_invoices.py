"""The 18 sample invoices in data/invoices against hand-computed expected results.

data/invoices/expected.json was written by hand, line by line, independently of the engine.
Matches come from each invoice's hand-written <name>.matches.json, so the run is offline and
repeatable; it checks the pricing rules, not the LLM matcher.

Two invoices ("pdf": "supplied") came with their own PDF, made elsewhere; their JSON was typed in
from that PDF, and scripts/make_sample_pdfs.py leaves the PDF alone.
"""

import json
import unittest
from decimal import Decimal

from fin_leakage_find_agent import extract, report

from .invoice_helpers import DATA

INVOICES = DATA / "invoices"
EXPECTED = json.loads((INVOICES / "expected.json").read_text())


def dollars(amount: str) -> str:
    """'-1875.00' -> '-$1,875.00', as the supplied PDFs print it."""
    value = Decimal(amount)
    return f"{'-' if value < 0 else ''}${abs(value):,}"


def run(name: str):
    spec = EXPECTED[name]
    return report.check_files(INVOICES / f"{name}.json", DATA / spec["contract"], INVOICES / f"{name}.matches.json")


class SampleInvoiceSetTests(unittest.TestCase):
    def test_every_invoice_has_its_files(self):
        names = sorted(p.stem for p in INVOICES.glob("*.json") if not p.stem.endswith(".matches") and p.stem != "expected")
        self.assertEqual(names, sorted(EXPECTED))
        self.assertEqual(len(names), 18)
        for name in names:
            with self.subTest(name=name):
                self.assertTrue((INVOICES / f"{name}.matches.json").is_file())
                self.assertTrue((INVOICES / f"{name}.pdf").is_file())

    def test_invoice_totals(self):
        for name, spec in EXPECTED.items():
            with self.subTest(name=name):
                result = run(name)
                self.assertEqual(result.status_counts, spec["status_counts"])
                self.assertEqual(result.overbilled, Decimal(spec["overbilled"]))
                self.assertEqual(result.underbilled, Decimal(spec["underbilled"]))
                self.assertEqual(result.held_for_review, Decimal(spec["held_for_review"]))
                self.assertEqual(result.not_in_contract, Decimal(spec["not_in_contract"]))
                self.assertEqual([f.value for f in result.invoice_flags], spec["invoice_flags"])

    def test_every_line(self):
        for name, spec in EXPECTED.items():
            result = {r.line_id: r for r in run(name).lines}
            self.assertEqual(sorted(result), sorted(spec["lines"]), name)
            for line_id, want in spec["lines"].items():
                with self.subTest(invoice=name, line=line_id):
                    got = result[line_id]
                    self.assertEqual(got.status.value, want["status"])
                    self.assertEqual([r.value for r in got.reasons], want["reasons"])
                    expected_diff = None if want["difference_total"] is None else Decimal(want["difference_total"])
                    self.assertEqual(got.difference_total, expected_diff)

    def test_pdfs_carry_the_invoice(self):
        for name, spec in EXPECTED.items():
            with self.subTest(name=name):
                invoice = json.loads((INVOICES / f"{name}.json").read_text())
                pdf = INVOICES / f"{name}.pdf"
                text = extract.pdf_text(pdf.name, pdf.read_bytes())
                if spec.get("pdf") == "supplied":  # another layout: check the figures the JSON was typed from
                    amounts = [invoice["total"], invoice["tax"]] + [row["line_total"] for row in invoice["lines"]]
                    for value in [invoice["invoice_number"], invoice["vendor"].upper()] + [dollars(a) for a in amounts]:
                        self.assertIn(value, text)
                    continue
                self.assertIn(f"Invoice number: {invoice['invoice_number']}", text)
                self.assertEqual(text.count(" | "), 6 * (len(invoice["lines"]) + 1))  # header + one row per line


if __name__ == "__main__":
    unittest.main()
