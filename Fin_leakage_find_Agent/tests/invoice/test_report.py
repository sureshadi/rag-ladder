"""The sample invoice end to end, invoice-level checks, JSON output and the `cli.py check` command."""

import contextlib
import io
import json
import unittest
from decimal import Decimal
from unittest import mock

from fin_leakage_find_agent import cli
from fin_leakage_find_agent.invoice import report
from fin_leakage_find_agent import store
from fin_leakage_find_agent.invoice.models import InvoiceReport, LineMatch, MatchMethod, Status
from tests.fakes import FakeIndex

from .helpers import SAMPLE_CONTRACT, SAMPLE_INVOICE, SAMPLE_MATCHES, FakeJudgeLLM, contract, invoice, line

EXPECTED = {
    "L1": Status.MISMATCH, "L2": Status.MATCH, "L3": Status.MATCH, "L4": Status.MISMATCH, "L5": Status.MATCH,
    "L6": Status.MATCH, "L7": Status.MATCH, "L8": Status.NO_CONTRACT_MATCH, "L9": Status.NEEDS_REVIEW,
    "L10": Status.NEEDS_REVIEW,
}


class SampleInvoiceTests(unittest.TestCase):
    """The 10-line sample from the design doc must give exactly the documented results."""

    @classmethod
    def setUpClass(cls):
        cls.report = report.check_files(SAMPLE_INVOICE, SAMPLE_CONTRACT, SAMPLE_MATCHES)
        cls.lines = {r.line_id: r for r in cls.report.lines}

    def test_every_line_status(self):
        self.assertEqual({k: r.status for k, r in self.lines.items()}, EXPECTED)

    def test_totals(self):
        r = self.report
        self.assertEqual(r.status_counts, {"Match": 5, "Mismatch": 2, "No contract match": 1, "Needs review": 2})
        self.assertEqual((r.overbilled, r.underbilled, r.held_for_review), (Decimal("140.00"), Decimal("0.00"), Decimal("175.00")))
        self.assertEqual(r.not_in_contract, Decimal("90.00"))  # L8, the desk lamp
        self.assertEqual(r.invoice_flags, [])

    def test_line_differences(self):
        self.assertEqual(self.lines["L1"].difference_total, Decimal("40.00"))
        self.assertEqual(self.lines["L4"].difference_total, Decimal("100.00"))
        self.assertEqual(self.lines["L5"].difference_total, Decimal("-0.03"))

    def test_documented_explanations(self):
        self.assertEqual(
            self.lines["L3"].explanation,
            "The invoiced price of $1.00 each ($10.00 per box) matches the contract price of $10.00 per box.",
        )
        self.assertTrue(self.lines["L10"].explanation.startswith(
            "Held for review because quantity times unit price ($150.00) does not equal the line total ($105.00)"
        ))

    def test_evidence_names_contract_and_price_source(self):
        self.assertEqual(self.lines["L1"].evidence, ["Contract C-2026-ACME, valid 2026-01-01 to 2026-12-31", "base price $15.00 each"])
        self.assertIn("holiday support rate", self.lines["L4"].evidence[1])

    def test_json_round_trip(self):
        again = InvoiceReport.model_validate_json(self.report.model_dump_json())
        self.assertEqual(again, self.report)

    def test_text_report(self):
        text = report.format_text(self.report)
        self.assertIn("Summary: 5 Match, 2 Mismatch, 1 No contract match, 2 Needs review", text)
        self.assertIn("Overbilled $140.00 · underbilled $0.00 · held for review $175.00 · not in contract $90.00", text)


class InvoiceLevelTests(unittest.TestCase):
    def test_invoice_total_that_does_not_add_up(self):
        inv = invoice(line(unit_price="15", line_total="300.00"), total="350.00")
        result = report.build_report(inv, contract(), {})
        self.assertEqual([f.value for f in result.invoice_flags], ["INVOICE_TOTAL_MISMATCH"])
        self.assertIn("Invoice total does not add up", report.format_text(result))

    def test_tax_and_charges_count_towards_the_total(self):
        inv = invoice(line(unit_price="15", line_total="300.00"), tax="24.00", other_charges="6.00", total="330.00")
        self.assertEqual(report.build_report(inv, contract(), {}).invoice_flags, [])

    def test_held_credit_does_not_offset_a_held_charge(self):
        charge = line(line_id="L1", unit_price="15", line_total="999.00")  # line total wrong: review
        credit = line(line_id="L2", description="Credit", unit_price="-5", line_total="-100.00")  # not a contract credit
        matches = {i: LineMatch(line_id=i, method="sku", contract_id="C-1", item_id="MOUSE-01", confidence=1.0)
                   for i in ("L1", "L2")}
        result = report.build_report(invoice(charge, credit), contract(), matches)
        self.assertEqual([r.status for r in result.lines], [Status.NEEDS_REVIEW] * 2)
        self.assertEqual(result.held_for_review, Decimal("1099.00"))

    def test_not_in_contract_total(self):
        fee = line(line_id="L1", description="Maintenance fee", unit_price="2.99", quantity="150", line_total="448.50")
        credit = line(line_id="L2", description="Goodwill credit", unit_price="-50", quantity="1", line_total="-50.00")
        result = report.build_report(invoice(fee, credit), contract(), {})
        # An unmatched charge has no agreed price; an unmatched credit is held, since a negative price is valid
        # only on a contract credit. Neither total lets one line offset the other.
        self.assertEqual([r.status for r in result.lines], [Status.NO_CONTRACT_MATCH, Status.NEEDS_REVIEW])
        self.assertEqual((result.not_in_contract, result.held_for_review), (Decimal("448.50"), Decimal("50.00")))

    def test_line_without_a_match_result(self):
        result = report.build_report(invoice(), contract(), {})
        self.assertEqual(result.lines[0].status, Status.NO_CONTRACT_MATCH)

    def test_duplicate_matches_are_rejected(self):
        match = LineMatch(line_id="L1", method="none").model_dump(mode="json")
        with mock.patch("pathlib.Path.read_text", return_value=json.dumps([match, match])):
            with self.assertRaisesRegex(ValueError, "two matches"):
                report.load_matches("matches.json")


class CheckCommandTests(unittest.TestCase):
    ARGS = ["check", str(SAMPLE_INVOICE), "--contract", str(SAMPLE_CONTRACT), "--matches", str(SAMPLE_MATCHES)]

    def run_cli(self, args):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(cli.store, "connect", side_effect=AssertionError("check must not use Pinecone")), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(args)
        return code, out.getvalue(), err.getvalue()

    def test_text_output(self):
        code, out, _ = self.run_cli(self.ARGS)
        self.assertEqual(code, 0)
        self.assertIn("Overbilled $140.00", out)

    def test_json_output(self):
        code, out, _ = self.run_cli(self.ARGS + ["--json"])
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["held_for_review"], "175.00")
        self.assertEqual(json.loads(out)["not_in_contract"], "90.00")

    def test_bad_file(self):
        code, _, err = self.run_cli(["check", "missing.json", "--contract", str(SAMPLE_CONTRACT), "--matches", str(SAMPLE_MATCHES)])
        self.assertEqual(code, 1)
        self.assertIn("Could not check the invoice", err)


JUDGE_ANSWERS = {
    "65 Watt Laptop Power Adapter": {"item_id": "CHG-65W", "confidence": 0.92, "rationale": "the same 65 W charger"},
    "Laptop charger": {"item_id": "CHG-65W", "confidence": 0.55, "rationale": "a laptop charger, wattage not stated"},
}


class MatchedCheckTests(unittest.TestCase):
    """`items sync`, then `check` without --matches: the matcher replaces the hand-written file."""

    def setUp(self):
        self.index = FakeIndex()
        self.llm = FakeJudgeLLM(JUDGE_ANSWERS)
        patches = [
            mock.patch.object(cli.store, "connect", return_value=store.Store(self.index)),
            mock.patch.object(cli.store, "missing_keys", return_value=[]),
            mock.patch.object(cli.rag, "make_llm", return_value=self.llm),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def run_cli(self, args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(args)
        return code, out.getvalue(), err.getvalue()

    def test_sync_then_check(self):
        code, out, _ = self.run_cli(["items", "sync", str(SAMPLE_CONTRACT)])
        self.assertEqual(code, 0)
        self.assertIn("Uploaded 8 items of contract C-2026-ACME", out)

        code, out, _ = self.run_cli(["check", str(SAMPLE_INVOICE), "--contract", str(SAMPLE_CONTRACT), "--json"])
        self.assertEqual(code, 0)
        result = InvoiceReport.model_validate_json(out)
        self.assertEqual({r.line_id: r.status for r in result.lines}, EXPECTED)
        methods = {r.line_id: r.match.method for r in result.lines}
        self.assertEqual(methods["L1"], MatchMethod.SKU)
        self.assertEqual(methods["L10"], MatchMethod.OCR_SKU)
        self.assertEqual((methods["L2"], methods["L8"], methods["L9"]), (MatchMethod.LLM, MatchMethod.NONE, MatchMethod.LLM))
        self.assertEqual(len(self.llm.calls), 3)  # only the lines the free steps could not settle
        self.assertEqual((result.overbilled, result.held_for_review), (Decimal("140.00"), Decimal("175.00")))

    def test_check_before_sync_explains_what_to_do(self):
        code, _, err = self.run_cli(["check", str(SAMPLE_INVOICE), "--contract", str(SAMPLE_CONTRACT)])
        self.assertEqual(code, 1)
        self.assertIn("python cli.py items sync", err)


if __name__ == "__main__":
    unittest.main()
