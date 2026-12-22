"""Check a whole invoice: one LineResult per line, plus invoice-level totals and flags.

    report = check_files(invoice_json, contract_json, matches_json)
    print(format_text(report))           # or report.model_dump_json(indent=2)

Invoice and contract are JSON files or PDFs (read by extract.py through an LLM).
Matches come from a hand-written JSON list of LineMatch (repeatable, offline), or from a
matching.Matcher (SKU, fuzzy, then Pinecone and an LLM judge for the lines those cannot settle).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Callable, Mapping

from . import money
from .compare import DEFAULT_POLICY, ComparisonPolicy, evaluate_line
from .matching import Matcher
from .models import Contract, Invoice, InvoiceReport, LineMatch, MatchMethod, ReasonCode, Status


def invoice_computed_total(invoice: Invoice):
    """Sum of the lines (printed totals where present) plus tax and other charges."""
    lines = sum(
        (line.line_total if line.line_total is not None else money.money(line.quantity * line.unit_price)
         for line in invoice.lines),
        start=money.money(0),
    )
    return money.money(lines + invoice.tax + invoice.other_charges)


def build_report(
    invoice: Invoice,
    contract: Contract,
    matches: Mapping[str, LineMatch],
    policy: ComparisonPolicy = DEFAULT_POLICY,
) -> InvoiceReport:
    results = []
    for line in invoice.lines:
        match = matches.get(line.line_id) or LineMatch(
            line_id=line.line_id, method=MatchMethod.NONE, rationale="no match result was supplied"
        )
        results.append(evaluate_line(line, match, contract, invoice, policy))

    computed = invoice_computed_total(invoice)
    flags = []
    if invoice.total is not None and abs(computed - invoice.total) > policy.total_tolerance:
        flags.append(ReasonCode.INVOICE_TOTAL_MISMATCH)

    mismatched = [r.difference_total for r in results if r.status == Status.MISMATCH]
    return InvoiceReport(
        invoice_number=invoice.invoice_number,
        vendor=invoice.vendor,
        invoice_date=invoice.invoice_date,
        currency=invoice.currency,
        contract_id=contract.contract_id,
        lines=results,
        invoice_flags=flags,
        stated_total=invoice.total,
        computed_total=computed,
        status_counts={s.value: sum(r.status == s for r in results) for s in Status},
        overbilled=money.money(sum((d for d in mismatched if d > 0), start=0)),
        underbilled=money.money(-sum((d for d in mismatched if d < 0), start=0)),
        # Money in question: a held credit counts by its size, so it cannot offset a held charge.
        held_for_review=money.money(sum((abs(r.line_amount) for r in results if r.status == Status.NEEDS_REVIEW), start=0)),
        not_in_contract=money.money(sum((abs(r.line_amount) for r in results if r.status == Status.NO_CONTRACT_MATCH), start=0)),
    )


def load_matches(path: Path) -> dict[str, LineMatch]:
    """A JSON list of LineMatch objects, keyed by line_id."""
    items = json.loads(Path(path).read_text())
    if not isinstance(items, list):
        raise ValueError(f"{path}: expected a JSON list of line matches")
    matches = [LineMatch.model_validate(item) for item in items]
    ids = [m.line_id for m in matches]
    if len(ids) != len(set(ids)):
        raise ValueError(f"{path}: two matches for the same line_id")
    return {m.line_id: m for m in matches}


# extractor(path, kind) reads a PDF into an Invoice or Contract (extract.extract_pdf with a model).
Extractor = Callable[[Path, str], "Invoice | Contract"]


def _load(path: Path, kind: str, model, extractor: Extractor | None):
    path = Path(path)
    if path.suffix.lower() == ".pdf":
        if extractor is None:
            raise ValueError(f"{path.name}: reading a PDF needs an extractor (an LLM)")
        return extractor(path, kind)
    return model.model_validate_json(path.read_text())


def load_contract(path: Path, extractor: Extractor | None = None) -> Contract:
    return _load(path, "contract", Contract, extractor)


def load_invoice(path: Path, extractor: Extractor | None = None) -> Invoice:
    return _load(path, "invoice", Invoice, extractor)


def check_files(
    invoice_path: Path,
    contract_path: Path,
    matches_path: Path | None = None,
    make_matcher: Callable[[Contract], Matcher] | None = None,
    policy: ComparisonPolicy = DEFAULT_POLICY,
    extractor: Extractor | None = None,
) -> InvoiceReport:
    """With matches_path, use those matches. Otherwise run make_matcher's matcher
    (default: an offline Matcher, which uses no Pinecone and no LLM). PDFs need an extractor."""
    invoice = load_invoice(invoice_path, extractor)
    contract = load_contract(contract_path, extractor)
    if matches_path is not None:
        matches = load_matches(matches_path)
    else:
        matcher = make_matcher(contract) if make_matcher else Matcher(contract)
        matches = matcher.match_invoice(invoice)
    return build_report(invoice, contract, matches, policy)


def _difference(r) -> str:
    if r.status in (Status.MATCH, Status.MISMATCH) and r.difference_total is not None:
        return money.fmt_signed(r.difference_total)
    return "n/a"


def format_text(report: InvoiceReport) -> str:
    out = [
        f"Invoice {report.invoice_number} from {report.vendor}, {report.invoice_date}, "
        f"checked against contract {report.contract_id}",
        "",
    ]
    for r in report.lines:
        out.append(f"{r.line_id:<4} {r.description[:36]:<36} {r.status.value:<18} {_difference(r):>10}")
        if r.contract_item:
            out.append(f"     matched to {r.contract_item} ({r.match.item_id}) by {r.match.method.value}, "
                       f"confidence {r.match.confidence:.2f}")
        out.append(f"     {r.explanation}")
        out.append("")

    counts = ", ".join(f"{n} {status}" for status, n in report.status_counts.items())
    out.append(f"Summary: {counts}")
    out.append(f"Overbilled {money.fmt_amount(report.overbilled)} · "
               f"underbilled {money.fmt_amount(report.underbilled)} · "
               f"held for review {money.fmt_amount(report.held_for_review)} · "
               f"not in contract {money.fmt_amount(report.not_in_contract)}")
    if ReasonCode.INVOICE_TOTAL_MISMATCH in report.invoice_flags:
        out.append(f"Invoice total does not add up: stated {money.fmt_amount(report.stated_total)}, "
                   f"lines plus tax and charges come to {money.fmt_amount(report.computed_total)}.")
    return "\n".join(out)
