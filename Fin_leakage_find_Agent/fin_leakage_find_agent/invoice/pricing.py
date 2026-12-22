"""The contract price that applies to an item on a date, for a quantity.

Precedence, in order:
1. A special rate active on the date wins outright (no tier, no discount).
   Two active special rates with different prices are ambiguous: no price, conflict=True.
2. Otherwise the highest volume tier the quantity reaches (in contract units), else the base price.
3. Then the negotiated discount percentage, if any.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from . import money
from .models import ContractItem, PriceBasis


@dataclass(frozen=True)
class EffectivePrice:
    unit_price: Decimal | None  # None when special rates clash
    basis: PriceBasis
    evidence: str  # where the price came from, in words
    conflict: bool = False


def effective_price(item: ContractItem, on: date, quantity: Decimal) -> EffectivePrice:
    """Price per contract unit for `quantity` contract units bought on `on`."""
    unit = item.unit
    active = [r for r in item.special_rates if r.start <= on <= r.end]
    if len({r.unit_price for r in active}) > 1:
        rates = ", ".join(f"{money.fmt_price(r.unit_price, unit)} ({r.start} to {r.end})" for r in active)
        return EffectivePrice(None, PriceBasis.SPECIAL, f"special rates clash on {on}: {rates}", conflict=True)
    if active:
        rate = active[0]
        note = f" ({rate.note})" if rate.note else ""
        evidence = f"special rate {money.fmt_price(rate.unit_price, unit)}, valid {rate.start} to {rate.end}{note}"
        return EffectivePrice(rate.unit_price, PriceBasis.SPECIAL, evidence)

    tier = max((t for t in item.tiers if quantity >= t.min_qty), key=lambda t: t.min_qty, default=None)
    if tier:
        price, basis = tier.unit_price, PriceBasis.TIER
        evidence = f"volume tier from {money.qty_phrase(tier.min_qty, unit)}: {money.fmt_price(price, unit)}"
    else:
        price, basis = item.unit_price, PriceBasis.BASE
        evidence = f"base price {money.fmt_price(price, unit)}"

    if item.discount_pct:
        price = money.price(price * (100 - item.discount_pct) / 100)
        evidence += f", less the {money.fmt_qty(item.discount_pct)}% negotiated discount = {money.fmt_price(price, unit)}"
        if basis == PriceBasis.BASE:
            basis = PriceBasis.DISCOUNT
    return EffectivePrice(price, basis, evidence)
