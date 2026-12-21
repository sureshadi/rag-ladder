"""Small builders for invoice-check tests: one contract item, one invoice line, one match."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from pathlib import Path

from fin_leakage_find_agent.compare import evaluate_line
from fin_leakage_find_agent.models import Contract, ContractItem, Invoice, InvoiceLine, LineMatch

DATA = Path(__file__).resolve().parent.parent / "data"
SAMPLE_INVOICE = DATA / "acme_invoice.json"
SAMPLE_CONTRACT = DATA / "acme_contract.json"
SAMPLE_MATCHES = DATA / "acme_matches.json"


def item(**overrides) -> ContractItem:
    fields = dict(item_id="MOUSE-01", sku="MOUSE-01", description="Wireless Mouse", unit_price="15.00", unit="each")
    fields.update(overrides)
    return ContractItem(**fields)


def contract(*items: ContractItem, **overrides) -> Contract:
    fields = dict(
        contract_id="C-1", vendor="Acme Office Supply, Inc.", currency="USD",
        start_date=date(2026, 1, 1), end_date=date(2026, 12, 31), items=list(items) or [item()],
    )
    fields.update(overrides)
    return Contract(**fields)


def line(**overrides) -> InvoiceLine:
    fields = dict(line_id="L1", description="Wireless Mouse", quantity="20", unit="each", unit_price="17.00")
    fields.update(overrides)
    return InvoiceLine(**fields)


def invoice(*lines: InvoiceLine, **overrides) -> Invoice:
    fields = dict(
        invoice_number="INV-1", vendor="ACME Office Supply LLC", invoice_date=date(2026, 12, 10),
        currency="USD", lines=list(lines) or [line()],
    )
    fields.update(overrides)
    return Invoice(**fields)


def match(item_id: str | None = "MOUSE-01", confidence: float = 1.0, contract_id: str = "C-1", method: str = "sku") -> LineMatch:
    if item_id is None:
        return LineMatch(line_id="L1", method="none")
    return LineMatch(line_id="L1", method=method, contract_id=contract_id, item_id=item_id, confidence=confidence)


def check(the_line: InvoiceLine | None = None, the_contract: Contract | None = None, the_match: LineMatch | None = None,
          policy=None, **invoice_overrides):
    """evaluate_line on one line, with sensible defaults for everything else."""
    the_line = the_line or line()
    the_contract = the_contract or contract()
    the_match = the_match or match()
    the_invoice = invoice(the_line, **invoice_overrides)
    if policy is None:
        return evaluate_line(the_line, the_match, the_contract, the_invoice)
    return evaluate_line(the_line, the_match, the_contract, the_invoice, policy)


D = Decimal
