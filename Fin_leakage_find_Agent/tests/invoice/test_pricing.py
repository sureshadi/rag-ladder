"""Which contract price applies: special rate, then volume tier, then discount."""

import unittest
from datetime import date
from decimal import Decimal

from fin_leakage_find_agent.invoice.models import PriceBasis
from fin_leakage_find_agent.invoice.pricing import effective_price

from .helpers import item

DEC_10 = date(2026, 12, 10)
HOLIDAY = {"start": "2026-12-01", "end": "2026-12-31", "unit_price": "75.00", "note": "holiday support rate"}


class EffectivePriceTests(unittest.TestCase):
    def test_base_price(self):
        price = effective_price(item(), DEC_10, Decimal(5))
        self.assertEqual((price.unit_price, price.basis), (Decimal("15.00"), PriceBasis.BASE))

    def test_highest_tier_reached(self):
        tiers = [{"min_qty": "50", "unit_price": "6.50"}, {"min_qty": "100", "unit_price": "6.00"}]
        self.assertEqual(effective_price(item(unit_price="8", tiers=tiers), DEC_10, Decimal(60)).unit_price, Decimal("6.50"))
        self.assertEqual(effective_price(item(unit_price="8", tiers=tiers), DEC_10, Decimal(100)).unit_price, Decimal("6.00"))
        self.assertEqual(effective_price(item(unit_price="8", tiers=tiers), DEC_10, Decimal(49)).unit_price, Decimal("8"))

    def test_discount_applies_to_base_and_tier(self):
        discounted = effective_price(item(unit_price="80", discount_pct="10"), DEC_10, Decimal(3))
        self.assertEqual((discounted.unit_price, discounted.basis), (Decimal("72.0000"), PriceBasis.DISCOUNT))
        tiered = item(unit_price="8", tiers=[{"min_qty": "50", "unit_price": "6.50"}], discount_pct="10")
        self.assertEqual(effective_price(tiered, DEC_10, Decimal(60)).unit_price, Decimal("5.8500"))

    def test_special_rate_wins_outright(self):
        support = item(unit_price="85", unit="hour", discount_pct="10", special_rates=[HOLIDAY])
        price = effective_price(support, DEC_10, Decimal(10))
        self.assertEqual((price.unit_price, price.basis), (Decimal("75.00"), PriceBasis.SPECIAL))
        self.assertIn("holiday support rate", price.evidence)

    def test_special_rate_outside_window_is_ignored(self):
        support = item(unit_price="85", unit="hour", special_rates=[HOLIDAY])
        self.assertEqual(effective_price(support, date(2026, 11, 30), Decimal(10)).unit_price, Decimal("85"))

    def test_overlapping_rates(self):
        same = dict(HOLIDAY, start="2026-12-05", end="2026-12-20")
        clash = dict(same, unit_price="70.00")
        self.assertFalse(effective_price(item(special_rates=[HOLIDAY, same]), DEC_10, Decimal(1)).conflict)
        price = effective_price(item(special_rates=[HOLIDAY, clash]), DEC_10, Decimal(1))
        self.assertTrue(price.conflict)
        self.assertIsNone(price.unit_price)


if __name__ == "__main__":
    unittest.main()
