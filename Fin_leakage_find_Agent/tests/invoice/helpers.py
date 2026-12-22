"""Small builders for invoice-check tests: one contract item, one invoice line, one match."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from pathlib import Path

from fin_leakage_find_agent.invoice.compare import evaluate_line
from fin_leakage_find_agent.invoice.models import Contract, ContractItem, Invoice, InvoiceLine, LineMatch

PROJECT = Path(__file__).resolve().parents[2]
DATA = PROJECT / "data"
ACME = DATA / "examples" / "acme"  # the 10-line example from the design doc
SAMPLE_INVOICE = ACME / "acme_invoice.json"
SAMPLE_CONTRACT = ACME / "acme_contract.json"
SAMPLE_MATCHES = ACME / "acme_matches.json"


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


class FakeJudgeLLM:
    """Stands in for a LangChain chat model in the LLM judge: answers are looked up by line description.

    answers: {invoice line description: {"item_id": ..., "confidence": ..., "rationale": ...}}.
    A description it was not given an answer for gets item_id None.
    """

    def __init__(self, answers: dict[str, dict] | None = None, error: Exception | None = None):
        self.answers = answers or {}
        self.error = error
        self.calls: list[list] = []
        self.schema = None

    def with_structured_output(self, schema):
        self.schema = schema
        return self

    def invoke(self, messages):
        self.calls.append(messages)
        if self.error:
            raise self.error
        human = messages[-1].content
        for description, answer in self.answers.items():
            if f"Invoice line: {description!r}" in human:
                return self.schema(**answer)
        return self.schema(item_id=None, confidence=0.9, rationale="none of the candidates fits")
