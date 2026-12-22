"""Unit normalisation and conversion factors."""

import unittest
from decimal import Decimal

from fin_leakage_find_agent.invoice.money import fmt_amount, fmt_price, fmt_qty, fmt_signed, qty_phrase
from fin_leakage_find_agent.invoice.units import conversion_factor, normalize_unit


class NormalizeTests(unittest.TestCase):
    def test_aliases(self):
        for written, expected in [("pcs", "each"), ("EA", "each"), ("Piece", "each"), ("per hour", "hour"),
                                  ("Hrs.", "hour"), ("/kg", "kg"), ("lbs", "lb"), ("Boxes", "box"), ("doz", "dozen")]:
            with self.subTest(written=written):
                self.assertEqual(normalize_unit(written), expected)

    def test_unknown_unit_is_kept_cleaned_up(self):
        self.assertEqual(normalize_unit("  Bundle "), "bundle")

    def test_empty_unit_is_an_error(self):
        with self.assertRaises(ValueError):
            normalize_unit("  ")


class ConversionTests(unittest.TestCase):
    def test_same_unit_after_normalising(self):
        self.assertEqual(conversion_factor("pcs", "each"), 1)

    def test_standard_factors_both_ways(self):
        self.assertEqual(conversion_factor("dozen", "each"), 12)
        self.assertEqual(conversion_factor("each", "dozen") * 12, 1)
        self.assertEqual(conversion_factor("hour", "minute"), 60)
        self.assertEqual(conversion_factor("lb", "kg"), Decimal("0.45359237"))
        self.assertAlmostEqual(float(conversion_factor("kg", "lb")), 2.20462262, places=8)

    def test_chained_standard_factors(self):
        self.assertEqual(conversion_factor("kg", "g") / 1000, 1)
        self.assertAlmostEqual(float(conversion_factor("lb", "g")), 453.59237, places=6)

    def test_pack_sizes(self):
        packs = [("box", Decimal(10), "each")]
        self.assertEqual(conversion_factor("box", "each", packs), 10)
        self.assertEqual(conversion_factor("pcs", "box", packs), Decimal("0.1"))

    def test_pack_sizes_chain(self):
        packs = [("case", Decimal(4), "box"), ("box", Decimal(10), "each")]
        self.assertEqual(conversion_factor("case", "each", packs), 40)

    def test_no_path(self):
        self.assertIsNone(conversion_factor("box", "each"))  # pack size unknown
        self.assertIsNone(conversion_factor("kg", "hour"))
        self.assertIsNone(conversion_factor("bundle", "each"))


class MoneyFormatTests(unittest.TestCase):
    def test_amounts(self):
        self.assertEqual(fmt_amount(Decimal("1234.5")), "$1,234.50")
        self.assertEqual(fmt_amount(Decimal("4.49743")), "$4.4974")
        self.assertEqual(fmt_signed(Decimal("2")), "+$2.00")
        self.assertEqual(fmt_signed(Decimal("-0.03")), "-$0.03")
        self.assertEqual(fmt_signed(Decimal("-0.0026")), "-$0.0026")  # unit-price precision
        self.assertEqual(fmt_signed(Decimal("0")), "$0.00")

    def test_prices_and_quantities(self):
        self.assertEqual(fmt_price(Decimal("17"), "each"), "$17.00 each")
        self.assertEqual(fmt_price(Decimal("75"), "hour"), "$75.00 per hour")
        self.assertEqual(fmt_qty(Decimal("20.000")), "20")
        self.assertEqual(fmt_qty(Decimal("11.33980925")), "11.34")
        self.assertEqual(qty_phrase(Decimal(20), "each"), "20 units")
        self.assertEqual(qty_phrase(Decimal(3), "box"), "3 boxes")
        self.assertEqual(qty_phrase(Decimal("11.3398"), "kg"), "11.34 kg")


if __name__ == "__main__":
    unittest.main()
