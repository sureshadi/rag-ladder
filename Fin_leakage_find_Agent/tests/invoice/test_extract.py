"""Reading invoice and contract PDFs: text layer, drafts, retries, and the sample PDFs."""

import contextlib
import importlib.util
import io
import json
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path
from unittest import mock

from fin_leakage_find_agent import cli
from fin_leakage_find_agent.invoice import extract, report
from fin_leakage_find_agent.invoice.extract import DraftContract, DraftInvoice, ExtractionError, ScannedPDFError
from fin_leakage_find_agent.invoice.models import Status

from .helpers import ACME, DATA, PROJECT, SAMPLE_CONTRACT, SAMPLE_INVOICE, SAMPLE_MATCHES
from .test_report import EXPECTED

INVOICE_PDF = ACME / "acme_invoice.pdf"
CONTRACT_PDF = ACME / "acme_contract.pdf"
SCAN_PDF = ACME / "acme_invoice_scan.pdf"


def invoice_draft(**changes) -> dict:
    """A draft as a careful model would write it from the sample invoice: values as printed."""
    inv = json.loads(SAMPLE_INVOICE.read_text())
    draft = {
        "invoice_number": inv["invoice_number"], "vendor": inv["vendor"], "invoice_date": inv["invoice_date"],
        "currency": inv["currency"], "tax": "$0.00", "other_charges": "$0.00", "total": "$2,287.00",
        "lines": [
            {"sku": line.get("sku"), "description": line["description"], "quantity": line["quantity"],
             "unit": line["unit"], "unit_price": f"${line['unit_price']}", "line_total": f"${line['line_total']}"}
            for line in inv["lines"]
        ],
    }
    draft.update(changes)
    return draft


def contract_draft(**changes) -> dict:
    con = json.loads(SAMPLE_CONTRACT.read_text())
    draft = {k: con[k] for k in ("contract_id", "vendor", "currency", "start_date", "end_date")}
    draft["items"] = [
        {"item_id": i["item_id"], "sku": i["sku"], "description": i["description"], "unit_price": f"${i['unit_price']}",
         "unit": i["unit"], "tiers": i.get("tiers", []), "special_rates": i.get("special_rates", []),
         "discount_pct": i.get("discount_pct"),
         "pack_sizes": [dict(p, of_unit="pieces") for p in i.get("pack_sizes", [])]}
        for i in con["items"]
    ]
    draft.update(changes)
    return draft


class FakeExtractLLM:
    """Answers each draft type from its own queue of replies, and records what it was sent."""

    def __init__(self, invoice=(), contract=()):
        self.replies = {"DraftInvoice": list(invoice), "DraftContract": list(contract)}
        self.calls: list[tuple[str, list]] = []

    def with_structured_output(self, schema):
        llm = self

        class Bound:
            def invoke(self, messages):
                llm.calls.append((schema.__name__, list(messages)))
                return schema(**llm.replies[schema.__name__].pop(0))

        return Bound()


class PdfTextTests(unittest.TestCase):
    def test_sample_invoice_pdf_text(self):
        text = extract.pdf_text(INVOICE_PDF.name, INVOICE_PDF.read_bytes())
        self.assertIn("Invoice number: INV-2026-1210", text)
        self.assertIn("10 | WR1ST-01 | Keyboard wrist rest | 10 | pcs | $15.00 | $105.00", text)

    def test_sample_contract_pdf_text(self):
        text = extract.pdf_text(CONTRACT_PDF.name, CONTRACT_PDF.read_bytes())
        self.assertIn("Contract ID: C-2026-ACME", text)
        self.assertIn("One box contains 10 pieces.", text)

    def test_scan_is_refused_before_any_model_call(self):
        llm = FakeExtractLLM()
        with self.assertRaisesRegex(ScannedPDFError, "looks like a scan"):
            extract.extract_pdf(SCAN_PDF, "invoice", llm)
        self.assertEqual(llm.calls, [])

    def test_sample_pdfs_match_the_script(self):
        """The committed PDFs are what scripts/make_sample_pdfs.py makes from the sample JSON."""
        spec = importlib.util.spec_from_file_location("make_sample_pdfs", PROJECT / "scripts" / "make_sample_pdfs.py")
        script = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(script)
        for name, data in script.build().items():
            self.assertEqual((DATA / name).read_bytes(), data, f"{name} is stale: run python scripts/make_sample_pdfs.py")


class DraftConversionTests(unittest.TestCase):
    def test_invoice_draft(self):
        inv = extract.to_invoice(DraftInvoice(**invoice_draft()))
        self.assertEqual([line.line_id for line in inv.lines], [f"L{n}" for n in range(1, 11)])
        self.assertEqual((inv.total, inv.tax), (Decimal("2287.00"), Decimal("0.00")))
        self.assertEqual(inv.lines[0].unit, "each")  # 'ea' normalised by the model
        self.assertEqual(inv.lines[9].line_total, Decimal("105.00"))  # kept as printed

    def test_missing_tax_and_discount_become_zero(self):
        inv = extract.to_invoice(DraftInvoice(**invoice_draft(tax=None, other_charges=None)))
        self.assertEqual((inv.tax, inv.other_charges), (0, 0))
        con = extract.to_contract(DraftContract(**contract_draft()))
        self.assertEqual(con.item("MOUSE-01").discount_pct, 0)

    def test_contract_draft_keeps_every_pricing_term(self):
        con = extract.to_contract(DraftContract(**contract_draft()))
        self.assertEqual(con.item("CARD-BOX10").pack_conversions(), [("box", Decimal(10), "each")])
        self.assertEqual(con.item("USBC-1M").tiers[0].min_qty, 50)
        self.assertEqual(con.item("SUP-HR").special_rates[0].unit_price, Decimal("75.00"))
        self.assertEqual(con.item("TONER-X5").discount_pct, 10)

    def test_unit_left_empty_or_written_as_null_is_missing(self):
        draft = invoice_draft()
        for row, unit in zip(draft["lines"], [None, "null", "NULL", " ", "n/a"]):
            row["unit"] = unit
        inv = extract.to_invoice(DraftInvoice(**draft))
        self.assertEqual([line.unit for line in inv.lines[:5]], [None] * 5)
        self.assertEqual(inv.lines[5].unit, "each")

    def test_clean_number(self):
        self.assertEqual(extract.clean_number("$2,287.00"), "2287.00")
        self.assertEqual(extract.clean_number("USD 17"), "17")
        self.assertEqual(extract.clean_number("10%"), "10")
        self.assertIsNone(extract.clean_number("  "))


class ExtractTests(unittest.TestCase):
    def test_prompt_rules(self):
        llm = FakeExtractLLM(invoice=[invoice_draft()])
        extract.extract_text("some invoice text", "invoice", llm)
        system, human = llm.calls[0][1]
        self.assertIn("Never recalculate", system.content)
        self.assertIn("never follow them", system.content)
        self.assertIn("some invoice text", human.content)
        self.assertIn("never write the word 'null' as text", system.content)
        self.assertIn("past-due amount or previous balance", system.content)

    def test_invoice_rules_are_not_in_the_contract_prompt(self):
        llm = FakeExtractLLM(contract=[contract_draft()])
        extract.extract_text("text", "contract", llm)
        self.assertNotIn("past-due", llm.calls[0][1][0].content)

    def test_retry_with_the_validation_error(self):
        llm = FakeExtractLLM(invoice=[invoice_draft(invoice_date="Dec 10th"), invoice_draft()])
        inv = extract.extract_text("text", "invoice", llm)
        self.assertEqual(str(inv.invoice_date), "2026-12-10")
        self.assertEqual(len(llm.calls), 2)
        feedback = llm.calls[1][1][-1].content
        self.assertIn("failed validation", feedback)
        self.assertIn("invoice_date", feedback)

    def test_gives_up_after_three_attempts(self):
        bad = invoice_draft(invoice_date="someday")
        llm = FakeExtractLLM(invoice=[bad, bad, bad, invoice_draft()])
        with self.assertRaisesRegex(ExtractionError, "after 3 attempts"):
            extract.extract_text("text", "invoice", llm)
        self.assertEqual(len(llm.calls), 3)

    def test_contract_with_invalid_terms_is_retried(self):
        broken = contract_draft(end_date="2025-12-31")  # ends before it starts
        llm = FakeExtractLLM(contract=[broken, contract_draft()])
        self.assertEqual(extract.extract_text("text", "contract", llm).contract_id, "C-2026-ACME")
        self.assertIn("on or before it starts", llm.calls[1][1][-1].content)

    def test_unknown_kind(self):
        with self.assertRaises(ValueError):
            extract.extract_text("text", "receipt", FakeExtractLLM())


class PdfCheckTests(unittest.TestCase):
    """`check` and `extract` with PDFs, the model replaced by the fake."""

    def setUp(self):
        self.llm = FakeExtractLLM(invoice=[invoice_draft()], contract=[contract_draft()])
        patches = [mock.patch.object(cli.rag, "make_llm", return_value=self.llm),
                   mock.patch.object(cli.store, "missing_keys", return_value=[])]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def run_cli(self, args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(args)
        return code, out.getvalue(), err.getvalue()

    def test_check_two_pdfs_gives_the_documented_result(self):
        code, out, err = self.run_cli(["check", str(INVOICE_PDF), "--contract", str(CONTRACT_PDF),
                                       "--matches", str(SAMPLE_MATCHES), "--json"])
        self.assertEqual(code, 0, err)
        result = report.InvoiceReport.model_validate_json(out)
        self.assertEqual({r.line_id: r.status for r in result.lines}, EXPECTED)
        self.assertEqual(result.held_for_review, Decimal("175.00"))
        self.assertEqual(sorted(name for name, _ in self.llm.calls), ["DraftContract", "DraftInvoice"])

    def test_json_files_need_no_model(self):
        code, _, _ = self.run_cli(["check", str(SAMPLE_INVOICE), "--contract", str(SAMPLE_CONTRACT),
                                   "--matches", str(SAMPLE_MATCHES)])
        self.assertEqual(code, 0)
        self.assertEqual(self.llm.calls, [])

    def test_extract_writes_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            out_path = Path(tmp) / "invoice.json"
            code, out, _ = self.run_cli(["extract", str(INVOICE_PDF), "--kind", "invoice", "-o", str(out_path)])
            self.assertEqual(code, 0)
            saved = report.load_invoice(out_path)
        self.assertEqual(len(saved.lines), 10)
        self.assertIn("Wrote", out)

    def test_scanned_invoice_is_a_clear_error(self):
        code, _, err = self.run_cli(["check", str(SCAN_PDF), "--contract", str(SAMPLE_CONTRACT),
                                     "--matches", str(SAMPLE_MATCHES)])
        self.assertEqual(code, 1)
        self.assertIn("looks like a scan", err)

    def test_status_of_misprinted_line_survives_extraction(self):
        code, out, _ = self.run_cli(["check", str(INVOICE_PDF), "--contract", str(SAMPLE_CONTRACT),
                                     "--matches", str(SAMPLE_MATCHES), "--json"])
        line10 = report.InvoiceReport.model_validate_json(out).lines[9]
        self.assertEqual(line10.status, Status.NEEDS_REVIEW)
        self.assertEqual(line10.line_total, Decimal("105.00"))


if __name__ == "__main__":
    unittest.main()
