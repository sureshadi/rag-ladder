"""Compare one invoice line with its contract item and decide its status. No LLM involved.

evaluate_line follows the design's four rules:
1. Bring the invoice into contract units (units.conversion_factor, item pack sizes).
2. Work out the contract price for that date and quantity (pricing.effective_price).
3. Compare within a tolerance: the larger of abs_tolerance and pct_tolerance % of the contract price.
4. Assign a status. Any review reason wins over Match or Mismatch; the price comparison is still
   recorded, so the explanation can say what the price would show on the data as read.

A credit item (ContractItem.credit) is compared as a negative price: the contract credit of
$12.50 becomes -$12.50, so an invoice credit of only $10.00 (-$10.00) is $2.50 above the contract
and counts as overbilled, like any other price above the contract. A negative unit price is
valid only on a credit item, and a positive one is invalid there.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field

from . import explain, money
from .models import (
    REVIEW_REASONS,
    Contract,
    Invoice,
    InvoiceLine,
    LineMatch,
    LineResult,
    ReasonCode,
    Status,
)
from .pricing import effective_price
from .units import conversion_factor


class ComparisonPolicy(BaseModel):
    """Thresholds finance can tune. Defaults follow the design doc."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    abs_tolerance: Decimal = Field(default=Decimal("0.01"), ge=0)  # per contract unit
    pct_tolerance: Decimal = Field(default=Decimal(0), ge=0)  # percent of the contract price
    min_confidence: float = Field(default=0.85, ge=0, le=1)  # below this a match goes to review
    total_tolerance: Decimal = Field(default=Decimal("0.01"), ge=0)  # line and invoice total checks


DEFAULT_POLICY = ComparisonPolicy()


@dataclass(frozen=True)
class PriceComparison:
    status: Status  # Match or Mismatch
    reason: ReasonCode
    difference: Decimal  # invoice minus contract, per contract unit, unrounded
    difference_pct: Decimal | None  # None when the contract price is 0
    tolerance: Decimal


def compare_price(invoice_price: Decimal, contract_price: Decimal, policy: ComparisonPolicy = DEFAULT_POLICY) -> PriceComparison:
    """Match when |invoice - contract| is within the tolerance, else Mismatch above or below."""
    difference = invoice_price - contract_price
    tolerance = max(policy.abs_tolerance, abs(contract_price) * policy.pct_tolerance / 100)
    pct = None if contract_price == 0 else money.money(difference / abs(contract_price) * 100)
    if difference == 0:
        return PriceComparison(Status.MATCH, ReasonCode.PRICE_MATCH, difference, pct, tolerance)
    if abs(difference) <= tolerance:
        return PriceComparison(Status.MATCH, ReasonCode.PRICE_WITHIN_TOLERANCE, difference, pct, tolerance)
    reason = ReasonCode.PRICE_ABOVE_CONTRACT if difference > 0 else ReasonCode.PRICE_BELOW_CONTRACT
    return PriceComparison(Status.MISMATCH, reason, difference, pct, tolerance)


_VENDOR_SUFFIXES = {"inc", "incorporated", "llc", "ltd", "limited", "co", "corp", "corporation", "company", "plc", "gmbh"}


def normalize_vendor(name: str) -> str:
    """'ACME Office Supply LLC' and 'Acme Office Supply, Inc.' both become 'acme office supply'."""
    words = re.sub(r"[^\w\s]", " ", name.lower()).split()
    while words and words[-1] in _VENDOR_SUFFIXES:
        words.pop()
    return " ".join(words)


def evaluate_line(
    line: InvoiceLine,
    match: LineMatch,
    contract: Contract,
    invoice: Invoice,
    policy: ComparisonPolicy = DEFAULT_POLICY,
) -> LineResult:
    reasons: list[ReasonCode] = []
    evidence: list[str] = []

    computed_total = money.money(line.quantity * line.unit_price)
    named = contract.item(match.item_id) if match.item_id is not None and match.contract_id == contract.contract_id else None
    credit = named is not None and named.credit
    if line.quantity <= 0:
        reasons.append(ReasonCode.INVALID_QUANTITY)
    if (line.unit_price > 0) if credit else (line.unit_price < 0):
        reasons.append(ReasonCode.INVALID_PRICE)
    if line.line_total is not None and abs(computed_total - line.line_total) > policy.total_tolerance:
        reasons.append(ReasonCode.LINE_TOTAL_MISMATCH)
    if normalize_vendor(invoice.vendor) != normalize_vendor(contract.vendor):
        reasons.append(ReasonCode.VENDOR_MISMATCH)
    if invoice.currency.upper() != contract.currency.upper():
        reasons.append(ReasonCode.CURRENCY_MISMATCH)

    item = None
    if match.item_id is not None:
        if match.confidence < policy.min_confidence:
            reasons.append(ReasonCode.LOW_CONFIDENCE_MATCH)
        item = named
        if item is None:  # the matcher named an item this contract does not have
            reasons.append(ReasonCode.UNKNOWN_CONTRACT_ITEM)
        if not contract.is_active(invoice.invoice_date):
            reasons.append(ReasonCode.CONTRACT_NOT_ACTIVE)

    fields: dict = {}
    comparison = None
    if item is not None:
        evidence.append(f"Contract {contract.contract_id}, valid {contract.start_date} to {contract.end_date}")
        fields.update(contract_item=item.description, contract_unit=item.unit, contract_credit=item.credit)
        # How many invoice units make one contract unit (1 box = 10 each -> 10).
        factor = None if line.unit is None else conversion_factor(item.unit, line.unit, item.pack_conversions())
        if line.unit is None:
            reasons.append(ReasonCode.UNIT_MISSING)
        elif factor is None:
            reasons.append(ReasonCode.UOM_UNKNOWN)
        else:
            invoice_price = line.unit_price * factor
            quantity = line.quantity / factor
            price = effective_price(item, invoice.invoice_date, quantity)
            evidence.append(price.evidence)
            fields.update(
                invoice_price_in_contract_unit=money.price(invoice_price),
                quantity_in_contract_units=money.price(quantity),
                price_basis=price.basis,
            )
            if price.conflict:
                reasons.append(ReasonCode.CONFLICTING_SPECIAL_RATES)
            else:
                contract_price = -price.unit_price if item.credit else price.unit_price
                comparison = compare_price(invoice_price, contract_price, policy)
                fields.update(
                    contract_unit_price=contract_price,
                    price_check=comparison.status,
                    difference_per_unit=money.price(comparison.difference),
                    difference_pct=comparison.difference_pct,
                    difference_total=money.money(comparison.difference * quantity),
                )

    review = [r for r in reasons if r in REVIEW_REASONS]
    if review:
        status = Status.NEEDS_REVIEW
    elif item is None:
        status = Status.NO_CONTRACT_MATCH
    else:
        status = comparison.status
    if match.item_id is None:
        reasons.append(ReasonCode.NO_CONTRACT_ITEM)
    if comparison is not None:
        reasons.append(comparison.reason)

    result = LineResult(
        line_id=line.line_id,
        description=line.description,
        status=status,
        reasons=reasons,
        match=match,
        quantity=line.quantity,
        invoice_unit=line.unit,
        invoice_unit_price=line.unit_price,
        line_total=line.line_total,
        computed_total=computed_total,
        line_amount=line.line_total if line.line_total is not None else computed_total,
        evidence=evidence,
        **fields,
    )
    result.explanation = explain.explain_line(result, contract, invoice, policy)
    return result
