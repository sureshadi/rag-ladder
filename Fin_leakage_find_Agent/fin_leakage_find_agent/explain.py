"""Plain-English explanations, built only from a LineResult's numbers.

Templates, not a model: the wording can change later, but every number in an explanation
comes from the result that evaluate_line computed, so an explanation can never disagree with it.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from .models import REVIEW_REASONS, Contract, Invoice, LineResult, PriceBasis, ReasonCode, Status
from .money import fmt_amount, fmt_price, fmt_qty, fmt_signed, price, qty_phrase

if TYPE_CHECKING:
    from .compare import ComparisonPolicy

_BASIS = {
    PriceBasis.SPECIAL: " (special rate)",
    PriceBasis.TIER: " (volume tier)",
    PriceBasis.DISCOUNT: " (after the negotiated discount)",
}


def _join(parts: list[str]) -> str:
    return parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " and " + parts[-1]


def _invoice_price(r: LineResult) -> str:
    """'$17.00 each', or '$1.00 each ($10.00 per box)' when the units differ. Credits are shown
    as the amount credited, without the minus sign."""
    sign = -1 if r.contract_credit else 1
    text = fmt_price(sign * r.invoice_unit_price, r.invoice_unit)
    if r.contract_unit and r.invoice_unit != r.contract_unit and r.invoice_price_in_contract_unit is not None:
        text += f" ({fmt_price(sign * r.invoice_price_in_contract_unit, r.contract_unit)})"
    return text


def _contract_price(r: LineResult) -> str:
    sign = -1 if r.contract_credit else 1
    return fmt_price(sign * r.contract_unit_price, r.contract_unit) + _BASIS.get(r.price_basis, "")


def _credit_mismatch(r: LineResult) -> str:
    """A credit that differs from the contract: too small is overbilled, too large underbilled."""
    smaller = r.difference_per_unit > 0
    pct = f" ({abs(r.difference_pct)}%)" if r.difference_pct is not None else ""
    return (f"The invoice credits {_invoice_price(r)}, {fmt_amount(abs(r.difference_per_unit))}{pct} "
            f"{'less' if smaller else 'more'} than the contract credit of {_contract_price(r)}. "
            f"Across {qty_phrase(r.quantity_in_contract_units, r.contract_unit)} that is "
            f"{fmt_amount(abs(r.difference_total))} {'overbilled' if smaller else 'underbilled'}.")


def _review_reason(code: ReasonCode, r: LineResult, contract: Contract, invoice: Invoice, policy: ComparisonPolicy) -> str:
    if code == ReasonCode.LOW_CONFIDENCE_MATCH:
        target = f"the contract item {r.contract_item}" if r.contract_item else "the contract item"
        return f"the match to {target} is uncertain (confidence {r.match.confidence:.2f}, below {policy.min_confidence:.2f})"
    if code == ReasonCode.UNKNOWN_CONTRACT_ITEM:
        return f"the matched item ({r.match.contract_id} / {r.match.item_id}) is not in contract {contract.contract_id}"
    if code == ReasonCode.CONTRACT_NOT_ACTIVE:
        return (f"contract {contract.contract_id} is not active on the invoice date "
                f"({invoice.invoice_date}; valid {contract.start_date} to {contract.end_date})")
    if code == ReasonCode.VENDOR_MISMATCH:
        return f"the invoice vendor ({invoice.vendor}) is not the contract vendor ({contract.vendor})"
    if code == ReasonCode.CURRENCY_MISMATCH:
        return f"the invoice currency ({invoice.currency}) differs from the contract currency ({contract.currency})"
    if code == ReasonCode.UOM_UNKNOWN:
        return f"the invoice unit ({r.invoice_unit}) cannot be converted to the contract unit ({r.contract_unit})"
    if code == ReasonCode.UNIT_MISSING:
        return (f"the invoice does not say what unit the quantity is in, so it cannot be compared with "
                f"the contract's price per {r.contract_unit}")
    if code == ReasonCode.CONFLICTING_SPECIAL_RATES:
        return "two special rates with different prices apply on the invoice date"
    if code == ReasonCode.LINE_TOTAL_MISMATCH:
        return (f"quantity times unit price ({fmt_amount(r.computed_total)}) does not equal the line total "
                f"({fmt_amount(r.line_total)}), which suggests a data-extraction error")
    if code == ReasonCode.INVALID_QUANTITY:
        return f"the quantity ({fmt_qty(r.quantity)}) is not a positive number"
    if code == ReasonCode.INVALID_PRICE:
        if r.contract_credit:
            return f"the unit price ({fmt_amount(r.invoice_unit_price)}) is a charge, but the contract item is a credit"
        return f"the unit price ({fmt_amount(r.invoice_unit_price)}) is negative and the line is not matched to a contract credit"
    raise ValueError(f"no review text for {code}")


def _would(r: LineResult) -> str | None:
    """What the price shows on the data as read, for a line held for review."""
    if r.contract_unit_price is None:
        return None
    noun = "credit" if r.contract_credit else "price"
    if r.price_check == Status.MATCH:
        return f"the invoiced {_invoice_price(r)} would match the contract {noun} of {_contract_price(r)}"
    if r.contract_credit:
        direction = "less than" if r.difference_per_unit > 0 else "more than"
        return (f"the invoiced credit of {_invoice_price(r)} would be {fmt_amount(abs(r.difference_per_unit))} "
                f"{direction} the contract credit of {_contract_price(r)}")
    direction = "above" if r.difference_per_unit > 0 else "below"
    return (f"the invoiced {_invoice_price(r)} would be {fmt_amount(abs(r.difference_per_unit))} {direction} "
            f"the contract price of {_contract_price(r)}")


def explain_line(r: LineResult, contract: Contract, invoice: Invoice, policy: ComparisonPolicy) -> str:
    if r.status == Status.NEEDS_REVIEW:
        held = [_review_reason(c, r, contract, invoice, policy) for c in r.reasons if c in REVIEW_REASONS]
        text = f"Held for review because {_join(held)}."
        would = _would(r)
        return text + (f" On the data as read, {would}." if would else "")

    if r.status == Status.NO_CONTRACT_MATCH:
        return "No contract item matches this line, so there is no agreed price to check it against."

    noun = "credit" if r.contract_credit else "price"
    if ReasonCode.PRICE_MATCH in r.reasons:
        return f"The invoiced {noun} of {_invoice_price(r)} matches the contract {noun} of {_contract_price(r)}."

    unit = r.contract_unit
    if r.status == Status.MATCH:  # within tolerance
        tolerance = max(policy.abs_tolerance, abs(r.contract_unit_price) * policy.pct_tolerance / 100)
        return (f"The invoiced {noun} of {_invoice_price(r)} is within tolerance of the contract {noun} of "
                f"{_contract_price(r)}: it differs by {fmt_signed(price(r.difference_per_unit))} per {unit} "
                f"({fmt_signed(r.difference_total)} in total), inside the {fmt_amount(tolerance)} per {unit} tolerance.")

    if r.contract_credit:
        return _credit_mismatch(r)
    more = r.difference_per_unit > 0
    pct = f" ({abs(r.difference_pct)}%)" if r.difference_pct is not None else ""
    return (f"The invoice charges {_invoice_price(r)}, {fmt_amount(abs(r.difference_per_unit))}{pct} "
            f"{'more' if more else 'less'} than the contract price of {_contract_price(r)}. "
            f"Across {qty_phrase(r.quantity_in_contract_units, unit)} that is "
            f"{fmt_amount(abs(r.difference_total))} {'overbilled' if more else 'underbilled'}.")
