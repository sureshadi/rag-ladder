"""Price comparison and line status: every challenge in the brief, and the review guardrails."""

import unittest
from datetime import date
from decimal import Decimal

from fin_leakage_find_agent.invoice.compare import ComparisonPolicy, compare_price, normalize_vendor
from fin_leakage_find_agent.invoice.models import ReasonCode as R
from fin_leakage_find_agent.invoice.models import Status

from .helpers import check, contract, item, line, match

BOX_OF_10 = dict(item_id="CARD", description="Cardstock, box of 10", unit_price="10.00", unit="box",
                 pack_sizes=[{"unit": "box", "quantity": "10", "of_unit": "each"}])


class ComparePriceTests(unittest.TestCase):
    def test_exact_match(self):
        result = compare_price(Decimal("15"), Decimal("15.00"))
        self.assertEqual((result.status, result.reason), (Status.MATCH, R.PRICE_MATCH))

    def test_rounding_noise_within_a_cent(self):
        result = compare_price(Decimal("4.4974"), Decimal("4.50"))
        self.assertEqual((result.status, result.reason), (Status.MATCH, R.PRICE_WITHIN_TOLERANCE))

    def test_percentage_tolerance(self):
        policy = ComparisonPolicy(pct_tolerance=Decimal("1"))
        self.assertEqual(compare_price(Decimal("100.90"), Decimal("100"), policy).status, Status.MATCH)
        self.assertEqual(compare_price(Decimal("101.50"), Decimal("100"), policy).status, Status.MISMATCH)

    def test_above_and_below(self):
        above = compare_price(Decimal("17"), Decimal("15"))
        self.assertEqual((above.status, above.reason, above.difference_pct), (Status.MISMATCH, R.PRICE_ABOVE_CONTRACT, Decimal("13.33")))
        self.assertEqual(compare_price(Decimal("14"), Decimal("15")).reason, R.PRICE_BELOW_CONTRACT)

    def test_free_contract_item_has_no_percentage(self):
        self.assertIsNone(compare_price(Decimal("1"), Decimal("0")).difference_pct)


class VendorTests(unittest.TestCase):
    def test_company_suffixes_and_punctuation_are_ignored(self):
        self.assertEqual(normalize_vendor("ACME Office Supply LLC"), normalize_vendor("Acme Office Supply, Inc."))
        self.assertNotEqual(normalize_vendor("Acme Office Supply"), normalize_vendor("Apex Office Supply"))


class BriefExampleTests(unittest.TestCase):
    def test_wireless_mouse_overbilled(self):
        r = check()
        self.assertEqual(r.status, Status.MISMATCH)
        self.assertEqual(r.reasons, [R.PRICE_ABOVE_CONTRACT])
        self.assertEqual((r.difference_per_unit, r.difference_total), (Decimal("2.0000"), Decimal("40.00")))
        self.assertEqual(
            r.explanation,
            "The invoice charges $17.00 each, $2.00 (13.33%) more than the contract price of $15.00 each. "
            "Across 20 units that is $40.00 overbilled.",
        )

    def test_correct_price_is_a_match(self):
        r = check(line(unit_price="15.00"))
        self.assertEqual((r.status, r.reasons), (Status.MATCH, [R.PRICE_MATCH]))

    def test_underbilled(self):
        r = check(line(unit_price="14.00"))
        self.assertEqual(r.status, Status.MISMATCH)
        self.assertIn("$20.00 underbilled", r.explanation)


class UnitTests(unittest.TestCase):
    def test_box_price_vs_piece_price_matches(self):
        r = check(line(quantity="30", unit="pcs", unit_price="1.00"), contract(item(**BOX_OF_10)), match("CARD"))
        self.assertEqual(r.status, Status.MATCH)
        self.assertEqual((r.invoice_price_in_contract_unit, r.quantity_in_contract_units), (Decimal("10.0000"), Decimal("3.0000")))
        self.assertIn("$1.00 each ($10.00 per box)", r.explanation)

    def test_box_price_vs_piece_price_overbilled(self):
        r = check(line(quantity="30", unit="pcs", unit_price="1.20"), contract(item(**BOX_OF_10)), match("CARD"))
        self.assertEqual(r.status, Status.MISMATCH)
        self.assertEqual(r.difference_total, Decimal("6.00"))
        self.assertIn("Across 3 boxes", r.explanation)

    def test_pounds_vs_kilograms_within_tolerance(self):
        coffee = item(item_id="COF", description="Coffee", unit_price="4.50", unit="kg")
        r = check(line(quantity="25", unit="lb", unit_price="2.04"), contract(coffee), match("COF"))
        self.assertEqual((r.status, r.reasons), (Status.MATCH, [R.PRICE_WITHIN_TOLERANCE]))
        self.assertEqual(r.difference_total, Decimal("-0.03"))

    def test_unknown_unit_goes_to_review(self):
        r = check(line(unit="bundle"))
        self.assertEqual(r.status, Status.NEEDS_REVIEW)
        self.assertIn(R.UOM_UNKNOWN, r.reasons)
        self.assertIn("cannot be converted", r.explanation)


class PricingRuleTests(unittest.TestCase):
    def test_special_rate_inside_window(self):
        support = item(item_id="SUP", description="Support", unit_price="85", unit="hour",
                       special_rates=[{"start": "2026-12-01", "end": "2026-12-31", "unit_price": "75"}])
        r = check(line(quantity="10", unit="hrs", unit_price="85"), contract(support), match("SUP"))
        self.assertEqual((r.status, r.difference_total), (Status.MISMATCH, Decimal("100.00")))
        self.assertIn("(special rate)", r.explanation)

    def test_special_rate_outside_window(self):
        support = item(item_id="SUP", description="Support", unit_price="85", unit="hour",
                       special_rates=[{"start": "2026-12-01", "end": "2026-12-31", "unit_price": "75"}])
        r = check(line(quantity="10", unit="hrs", unit_price="85"), contract(support), match("SUP"),
                  invoice_date=date(2026, 11, 20))
        self.assertEqual(r.status, Status.MATCH)

    def test_tier_is_measured_in_contract_units(self):
        cable = item(item_id="USB", description="USB-C cable", unit_price="8", unit="each",
                     tiers=[{"min_qty": "50", "unit_price": "6.50"}])
        r = check(line(quantity="5", unit="dozen", unit_price="78.00"), contract(cable), match("USB"))  # 60 each
        self.assertEqual(r.status, Status.MATCH)
        self.assertEqual(r.contract_unit_price, Decimal("6.50"))

    def test_discount(self):
        toner = item(item_id="TONER", description="Toner", unit_price="80", discount_pct="10")
        self.assertEqual(check(line(quantity="3", unit_price="72"), contract(toner), match("TONER")).status, Status.MATCH)
        self.assertEqual(check(line(quantity="3", unit_price="80"), contract(toner), match("TONER")).status, Status.MISMATCH)

    def test_clashing_special_rates_go_to_review(self):
        rates = [{"start": "2026-12-01", "end": "2026-12-31", "unit_price": "75"},
                 {"start": "2026-12-05", "end": "2026-12-15", "unit_price": "70"}]
        r = check(the_contract=contract(item(special_rates=rates)))
        self.assertEqual(r.status, Status.NEEDS_REVIEW)
        self.assertIn(R.CONFLICTING_SPECIAL_RATES, r.reasons)


class ReviewGuardrailTests(unittest.TestCase):
    def test_low_confidence_match_with_verdict_as_read(self):
        r = check(the_match=match(confidence=0.55))
        self.assertEqual(r.status, Status.NEEDS_REVIEW)
        self.assertEqual(r.reasons, [R.LOW_CONFIDENCE_MATCH, R.PRICE_ABOVE_CONTRACT])
        self.assertIn("confidence 0.55, below 0.85", r.explanation)
        self.assertIn("would be $2.00 above the contract price of $15.00 each", r.explanation)

    def test_review_wins_over_mismatch_and_match(self):
        self.assertEqual(check(the_match=match(confidence=0.84)).status, Status.NEEDS_REVIEW)
        self.assertEqual(check(line(unit_price="15"), the_match=match(confidence=0.84)).status, Status.NEEDS_REVIEW)

    def test_hallucinated_item_id(self):
        r = check(the_match=match("MOUSE-99"))
        self.assertEqual(r.status, Status.NEEDS_REVIEW)
        self.assertIn(R.UNKNOWN_CONTRACT_ITEM, r.reasons)
        self.assertIsNone(r.contract_unit_price)

    def test_item_from_another_contract(self):
        self.assertIn(R.UNKNOWN_CONTRACT_ITEM, check(the_match=match(contract_id="C-OTHER")).reasons)

    def test_contract_not_active_on_invoice_date(self):
        r = check(invoice_date=date(2027, 1, 15))
        self.assertEqual(r.status, Status.NEEDS_REVIEW)
        self.assertIn(R.CONTRACT_NOT_ACTIVE, r.reasons)
        self.assertIn("valid 2026-01-01 to 2026-12-31", r.explanation)

    def test_vendor_and_currency_must_match(self):
        self.assertIn(R.VENDOR_MISMATCH, check(vendor="Apex Office Supply").reasons)
        self.assertIn(R.CURRENCY_MISMATCH, check(currency="EUR").reasons)
        self.assertNotIn(R.VENDOR_MISMATCH, check().reasons)  # LLC vs Inc. is the same vendor

    def test_line_total_mismatch_suggests_scan_error(self):
        r = check(line(quantity="10", unit_price="15.00", line_total="105.00"))
        self.assertEqual(r.status, Status.NEEDS_REVIEW)
        self.assertEqual(r.line_amount, Decimal("105.00"))
        self.assertIn("($150.00) does not equal the line total ($105.00)", r.explanation)
        self.assertIn("would match the contract price of $15.00 each", r.explanation)

    def test_zero_quantity_and_negative_price(self):
        self.assertIn(R.INVALID_QUANTITY, check(line(quantity="0")).reasons)
        self.assertIn(R.INVALID_PRICE, check(line(unit_price="-1")).reasons)

    def test_missing_unit_goes_to_review(self):
        r = check(line(unit=None, unit_price="17.00"))
        self.assertEqual(r.status, Status.NEEDS_REVIEW)
        self.assertIn(R.UNIT_MISSING, r.reasons)
        self.assertNotIn(R.UOM_UNKNOWN, r.reasons)
        self.assertIsNone(r.contract_unit_price)
        self.assertEqual(r.explanation, "Held for review because the invoice does not say what unit the quantity "
                                        "is in, so it cannot be compared with the contract's price per each.")

    def test_missing_unit_does_not_matter_without_a_contract_item(self):
        r = check(line(unit=None), the_match=match(None))
        self.assertEqual((r.status, r.reasons), (Status.NO_CONTRACT_MATCH, [R.NO_CONTRACT_ITEM]))

    def test_several_review_reasons_are_all_explained(self):
        r = check(line(unit="bundle"), the_match=match(confidence=0.5))
        self.assertIn("uncertain", r.explanation)
        self.assertIn("cannot be converted", r.explanation)


DEVICE_CREDIT = dict(item_id="CREDIT", sku=None, description="Device credit, $300 per line over 24 months",
                     unit_price="12.50", unit="line", credit=True)


def credit_check(unit_price: str, quantity: str = "150", **item_overrides):
    the_item = item(**{**DEVICE_CREDIT, **item_overrides})
    return check(line(description="Device credit", quantity=quantity, unit="line", unit_price=unit_price),
                 contract(the_item), match("CREDIT"))


class CreditTests(unittest.TestCase):
    def test_credit_as_agreed_is_a_match(self):
        r = credit_check("-12.50")
        self.assertEqual((r.status, r.reasons), (Status.MATCH, [R.PRICE_MATCH]))
        self.assertEqual(r.contract_unit_price, Decimal("-12.50"))
        self.assertTrue(r.contract_credit)
        self.assertEqual(r.explanation,
                         "The invoiced credit of $12.50 per line matches the contract credit of $12.50 per line.")

    def test_short_credit_is_overbilled(self):
        r = credit_check("-10.00")
        self.assertEqual((r.status, r.reasons), (Status.MISMATCH, [R.PRICE_ABOVE_CONTRACT]))
        self.assertEqual(r.difference_total, Decimal("375.00"))
        self.assertEqual(r.difference_pct, Decimal("20.00"))
        self.assertEqual(r.explanation, "The invoice credits $10.00 per line, $2.50 (20.00%) less than the contract "
                                        "credit of $12.50 per line. Across 150 lines that is $375.00 overbilled.")

    def test_larger_credit_is_underbilled(self):
        r = credit_check("-15.00")
        self.assertEqual((r.status, r.reasons), (Status.MISMATCH, [R.PRICE_BELOW_CONTRACT]))
        self.assertEqual(r.difference_total, Decimal("-375.00"))
        self.assertIn("$2.50 (20.00%) more than the contract credit", r.explanation)
        self.assertIn("$375.00 underbilled", r.explanation)

    def test_missing_credit_counts_in_full(self):
        r = credit_check("0")
        self.assertEqual(r.status, Status.MISMATCH)
        self.assertEqual(r.difference_total, Decimal("1875.00"))

    def test_credit_billed_as_a_charge_goes_to_review(self):
        r = credit_check("12.50")
        self.assertEqual(r.status, Status.NEEDS_REVIEW)
        self.assertIn(R.INVALID_PRICE, r.reasons)
        self.assertIn("is a charge, but the contract item is a credit", r.explanation)

    def test_percentage_tolerance_uses_the_credit_size(self):
        r = check(line(quantity="150", unit="line", unit_price="-12.40"), contract(item(**DEVICE_CREDIT)),
                  match("CREDIT"), policy=ComparisonPolicy(pct_tolerance=Decimal("1")))
        self.assertEqual((r.status, r.reasons), (Status.MATCH, [R.PRICE_WITHIN_TOLERANCE]))

    def test_negative_price_on_an_ordinary_item_still_goes_to_review(self):
        r = check(line(unit_price="-15.00"))
        self.assertEqual(r.status, Status.NEEDS_REVIEW)
        self.assertIn("not matched to a contract credit", r.explanation)


class NoContractMatchTests(unittest.TestCase):
    def test_item_not_in_contract(self):
        r = check(line(description="LED desk lamp"), the_match=match(None))
        self.assertEqual((r.status, r.reasons), (Status.NO_CONTRACT_MATCH, [R.NO_CONTRACT_ITEM]))
        self.assertIsNone(r.difference_total)


if __name__ == "__main__":
    unittest.main()
