"""Typed records passed between the invoice-checking stages (Pydantic v2).

Every model rejects fields it does not know (extra="forbid"), so a model or a file that
invents a field fails validation instead of passing silently. Money is Decimal.

Contract-side models are strict about values. InvoiceLine is deliberately permissive: a zero
quantity or a line total that does not add up is kept, so the checker can flag it for review
instead of the line disappearing at load time.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from enum import Enum

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from .units import normalize_unit


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


def _unit(value: str) -> str:
    return normalize_unit(value)


def _optional_unit(value: str | None) -> str | None:
    return None if value is None else normalize_unit(value)


# ---------- contract ----------

class VolumeTier(Strict):
    """From min_qty contract units upwards, the unit price is unit_price."""

    min_qty: Decimal = Field(gt=0)
    unit_price: Decimal = Field(ge=0)


class SpecialRate(Strict):
    """A negotiated price valid from start to end (inclusive). It replaces tiers and discounts."""

    start: date
    end: date
    unit_price: Decimal = Field(ge=0)
    note: str = ""

    @model_validator(mode="after")
    def _dates(self):
        if self.end < self.start:
            raise ValueError(f"special rate ends ({self.end}) before it starts ({self.start})")
        return self


class PackSize(Strict):
    """1 unit = quantity of_unit, e.g. 1 box = 10 each."""

    unit: str
    quantity: Decimal = Field(gt=0)
    of_unit: str

    _norm = field_validator("unit", "of_unit")(_unit)


class ContractItem(Strict):
    """A priced item. With credit=True it is a bill credit: unit_price is the credit per unit
    (stored positive) and the invoice shows it as a negative unit price."""

    item_id: str
    sku: str | None = None
    description: str
    unit_price: Decimal = Field(ge=0)
    unit: str
    tiers: list[VolumeTier] = []
    special_rates: list[SpecialRate] = []
    discount_pct: Decimal = Field(default=Decimal(0), ge=0, le=100)
    pack_sizes: list[PackSize] = []
    credit: bool = False

    _norm = field_validator("unit")(_unit)

    @model_validator(mode="after")
    def _tiers(self):
        levels = [t.min_qty for t in self.tiers]
        if len(levels) != len(set(levels)):
            raise ValueError(f"item {self.item_id}: two volume tiers start at the same quantity")
        return self

    def pack_conversions(self) -> list[tuple[str, Decimal, str]]:
        return [(p.unit, p.quantity, p.of_unit) for p in self.pack_sizes]


class Contract(Strict):
    contract_id: str
    vendor: str
    currency: str = "USD"
    start_date: date
    end_date: date
    items: list[ContractItem]

    @model_validator(mode="after")
    def _checks(self):
        if self.end_date <= self.start_date:
            raise ValueError(f"contract ends ({self.end_date}) on or before it starts ({self.start_date})")
        ids = [i.item_id for i in self.items]
        if len(ids) != len(set(ids)):
            raise ValueError("contract has two items with the same item_id")
        for item in self.items:
            for rate in item.special_rates:
                if rate.start < self.start_date or rate.end > self.end_date:
                    raise ValueError(
                        f"item {item.item_id}: special rate {rate.start} to {rate.end} "
                        f"is outside the contract dates {self.start_date} to {self.end_date}"
                    )
        return self

    def item(self, item_id: str | None) -> ContractItem | None:
        return next((i for i in self.items if i.item_id == item_id), None)

    def is_active(self, on: date) -> bool:
        return self.start_date <= on <= self.end_date


# ---------- invoice ----------

class InvoiceLine(Strict):
    line_id: str
    description: str
    sku: str | None = None
    quantity: Decimal
    unit: str | None = None  # None when the invoice does not say what the quantity counts
    unit_price: Decimal
    line_total: Decimal | None = None

    _norm = field_validator("unit")(_optional_unit)


class Invoice(Strict):
    invoice_number: str
    vendor: str
    invoice_date: date
    currency: str = "USD"
    lines: list[InvoiceLine]
    tax: Decimal = Decimal(0)
    other_charges: Decimal = Decimal(0)
    total: Decimal | None = None

    @model_validator(mode="after")
    def _unique_lines(self):
        ids = [line.line_id for line in self.lines]
        if len(ids) != len(set(ids)):
            raise ValueError("invoice has two lines with the same line_id")
        return self


# ---------- matching ----------

class MatchMethod(str, Enum):
    SKU = "sku"
    OCR_SKU = "ocr_sku"
    FUZZY = "fuzzy"
    EMBEDDING = "embedding"
    LLM = "llm"
    MANUAL = "manual"
    NONE = "none"


class LineMatch(Strict):
    """Which contract item an invoice line is, how it was found and how sure the matcher is."""

    line_id: str
    method: MatchMethod
    contract_id: str | None = None
    item_id: str | None = None
    confidence: float = Field(default=0.0, ge=0, le=1)
    rationale: str = ""

    @model_validator(mode="after")
    def _ids(self):
        has_ids = self.contract_id is not None and self.item_id is not None
        if (self.method == MatchMethod.NONE) == has_ids:
            raise ValueError(
                f"line {self.line_id}: contract_id and item_id are required for a match "
                "and must be empty when method is 'none'"
            )
        return self


# ---------- results ----------

class Status(str, Enum):
    MATCH = "Match"
    MISMATCH = "Mismatch"
    NO_CONTRACT_MATCH = "No contract match"
    NEEDS_REVIEW = "Needs review"


class ReasonCode(str, Enum):
    PRICE_MATCH = "PRICE_MATCH"
    PRICE_WITHIN_TOLERANCE = "PRICE_WITHIN_TOLERANCE"
    PRICE_ABOVE_CONTRACT = "PRICE_ABOVE_CONTRACT"
    PRICE_BELOW_CONTRACT = "PRICE_BELOW_CONTRACT"
    NO_CONTRACT_ITEM = "NO_CONTRACT_ITEM"
    # Any of these sends the line to review:
    LOW_CONFIDENCE_MATCH = "LOW_CONFIDENCE_MATCH"
    UNKNOWN_CONTRACT_ITEM = "UNKNOWN_CONTRACT_ITEM"
    CONTRACT_NOT_ACTIVE = "CONTRACT_NOT_ACTIVE"
    VENDOR_MISMATCH = "VENDOR_MISMATCH"
    CURRENCY_MISMATCH = "CURRENCY_MISMATCH"
    UOM_UNKNOWN = "UOM_UNKNOWN"
    UNIT_MISSING = "UNIT_MISSING"
    CONFLICTING_SPECIAL_RATES = "CONFLICTING_SPECIAL_RATES"
    LINE_TOTAL_MISMATCH = "LINE_TOTAL_MISMATCH"
    INVALID_QUANTITY = "INVALID_QUANTITY"
    INVALID_PRICE = "INVALID_PRICE"
    # Invoice level:
    INVOICE_TOTAL_MISMATCH = "INVOICE_TOTAL_MISMATCH"


REVIEW_REASONS = frozenset({
    ReasonCode.LOW_CONFIDENCE_MATCH,
    ReasonCode.UNKNOWN_CONTRACT_ITEM,
    ReasonCode.CONTRACT_NOT_ACTIVE,
    ReasonCode.VENDOR_MISMATCH,
    ReasonCode.CURRENCY_MISMATCH,
    ReasonCode.UOM_UNKNOWN,
    ReasonCode.UNIT_MISSING,
    ReasonCode.CONFLICTING_SPECIAL_RATES,
    ReasonCode.LINE_TOTAL_MISMATCH,
    ReasonCode.INVALID_QUANTITY,
    ReasonCode.INVALID_PRICE,
})


class PriceBasis(str, Enum):
    BASE = "base"
    TIER = "tier"
    DISCOUNT = "discount"
    SPECIAL = "special"


class LineResult(Strict):
    """The verdict on one invoice line. Prices and differences are per contract unit."""

    line_id: str
    description: str
    status: Status
    reasons: list[ReasonCode]
    explanation: str = ""
    match: LineMatch
    contract_item: str | None = None  # the matched item's description
    quantity: Decimal
    invoice_unit: str | None
    invoice_unit_price: Decimal
    line_total: Decimal | None = None  # as printed on the invoice
    computed_total: Decimal  # quantity x unit price
    line_amount: Decimal  # the printed total if there is one, else the computed one
    contract_unit: str | None = None
    contract_unit_price: Decimal | None = None  # negative for a credit item
    contract_credit: bool = False  # the matched item is a bill credit
    price_basis: PriceBasis | None = None
    invoice_price_in_contract_unit: Decimal | None = None
    quantity_in_contract_units: Decimal | None = None
    price_check: Status | None = None  # Match or Mismatch on price alone, even when held for review
    difference_per_unit: Decimal | None = None
    difference_pct: Decimal | None = None
    difference_total: Decimal | None = None
    evidence: list[str] = []


class InvoiceReport(Strict):
    invoice_number: str
    vendor: str
    invoice_date: date
    currency: str
    contract_id: str
    lines: list[LineResult]
    invoice_flags: list[ReasonCode] = []
    stated_total: Decimal | None = None
    computed_total: Decimal
    status_counts: dict[str, int]
    overbilled: Decimal
    underbilled: Decimal
    held_for_review: Decimal
    not_in_contract: Decimal = Decimal(0)  # charges on "No contract match" lines: no agreed price to check
