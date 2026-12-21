"""Validation at the model boundary: bad contract data and invented fields are rejected."""

import unittest
from datetime import date
from decimal import Decimal

from pydantic import ValidationError

from fin_leakage_find_agent.models import LineMatch

from .invoice_helpers import contract, invoice, item, line


class ContractValidationTests(unittest.TestCase):
    def test_valid_contract_normalises_units(self):
        c = contract(item(unit="pcs"))
        self.assertEqual(c.items[0].unit, "each")

    def test_end_must_be_after_start(self):
        with self.assertRaisesRegex(ValidationError, "on or before it starts"):
            contract(start_date=date(2026, 6, 1), end_date=date(2026, 6, 1))

    def test_duplicate_item_ids(self):
        with self.assertRaisesRegex(ValidationError, "same item_id"):
            contract(item(), item())

    def test_special_rate_outside_contract_dates(self):
        rate = {"start": "2027-01-01", "end": "2027-01-31", "unit_price": "10"}
        with self.assertRaisesRegex(ValidationError, "outside the contract dates"):
            contract(item(special_rates=[rate]))

    def test_special_rate_end_before_start(self):
        with self.assertRaisesRegex(ValidationError, "ends"):
            item(special_rates=[{"start": "2026-05-02", "end": "2026-05-01", "unit_price": "10"}])

    def test_duplicate_tiers(self):
        tiers = [{"min_qty": "50", "unit_price": "6"}, {"min_qty": "50", "unit_price": "5"}]
        with self.assertRaisesRegex(ValidationError, "same quantity"):
            item(tiers=tiers)

    def test_price_and_discount_ranges(self):
        with self.assertRaises(ValidationError):
            item(unit_price="-1")
        with self.assertRaises(ValidationError):
            item(discount_pct="120")

    def test_extra_fields_are_rejected(self):
        with self.assertRaisesRegex(ValidationError, "Extra inputs"):
            item(colour="red")


class InvoiceValidationTests(unittest.TestCase):
    def test_money_is_exact_decimal(self):
        self.assertEqual(line(unit_price="2.04").unit_price, Decimal("2.04"))

    def test_lines_are_permissive_about_values(self):
        self.assertEqual(line(quantity="0").quantity, 0)  # flagged later, not dropped here

    def test_duplicate_line_ids(self):
        with self.assertRaisesRegex(ValidationError, "same line_id"):
            invoice(line(), line())


class LineMatchValidationTests(unittest.TestCase):
    def test_match_needs_both_ids(self):
        with self.assertRaisesRegex(ValidationError, "required for a match"):
            LineMatch(line_id="L1", method="sku", item_id="MOUSE-01")

    def test_none_must_not_carry_ids(self):
        with self.assertRaises(ValidationError):
            LineMatch(line_id="L1", method="none", contract_id="C-1", item_id="MOUSE-01")

    def test_confidence_range_and_unknown_method(self):
        with self.assertRaises(ValidationError):
            LineMatch(line_id="L1", method="sku", contract_id="C-1", item_id="X", confidence=1.5)
        with self.assertRaises(ValidationError):
            LineMatch(line_id="L1", method="guess", contract_id="C-1", item_id="X")


if __name__ == "__main__":
    unittest.main()
