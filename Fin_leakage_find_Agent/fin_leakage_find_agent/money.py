"""Exact money arithmetic and formatting.

All money is Decimal, never float: a float cannot hold $0.10 exactly. Rounding is explicit:
cents for money amounts, four decimal places for unit prices.
"""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal

CENT = Decimal("0.01")
PRICE_STEP = Decimal("0.0001")


def money(value) -> Decimal:
    """Round to cents."""
    return Decimal(value).quantize(CENT, rounding=ROUND_HALF_UP)


def price(value) -> Decimal:
    """Round a unit price to four decimal places."""
    return Decimal(value).quantize(PRICE_STEP, rounding=ROUND_HALF_UP)


def fmt_amount(value) -> str:
    """$1,234.56, or four decimals when cents are not enough ($4.4974). Negative: -$0.03."""
    rounded = price(value)
    shown = f"{abs(rounded):,.2f}" if rounded == money(rounded) else f"{abs(rounded):,.4f}"
    return ("-" if rounded < 0 else "") + "$" + shown


def fmt_signed(value) -> str:
    """+$2.00, -$0.03 or $0.00."""
    text = fmt_amount(value)
    return text if text.startswith("-") or price(value) == 0 else "+" + text


def fmt_price(value, unit: str) -> str:
    """$17.00 each, $75.00 per hour."""
    return f"{fmt_amount(value)} each" if unit == "each" else f"{fmt_amount(value)} per {unit}"


def fmt_qty(value) -> str:
    """20, 2.5 or 11.34: at most two decimals, no trailing zeros."""
    value = Decimal(value)
    if value != value.quantize(CENT):
        value = value.quantize(CENT, rounding=ROUND_HALF_UP)
    return format(value.normalize(), "f")


def qty_phrase(quantity, unit: str) -> str:
    """'20 units', '10 hours', '3 boxes', '11.34 kg'."""
    text = fmt_qty(quantity)
    one = Decimal(quantity) == 1
    if unit == "each":
        return f"{text} unit" + ("" if one else "s")
    if one or unit in {"kg", "g", "lb", "oz"}:
        return f"{text} {unit}"
    return f"{text} {unit}" + ("es" if unit.endswith(("s", "x", "ch", "sh")) else "s")
