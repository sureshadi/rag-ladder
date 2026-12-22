#!/usr/bin/env python3
"""Write the sample invoice and contract PDFs in data/ from the sample JSON files.

    python scripts/make_sample_pdfs.py          # text PDFs (identical bytes on every run)
    python scripts/make_sample_pdfs.py --scan   # also recreate the scan sample (its bytes vary per run)

Creates, from data/examples/acme/acme_invoice.json and acme_contract.json (all in data/examples/acme/):
    acme_invoice.pdf        text PDF of the 10-line invoice (L10's misprinted $105.00 included)
    acme_contract.pdf       text PDF of the price list, terms written out in sentences
    acme_invoice_scan.pdf   image-only PDF (no text layer), to test the "scanned" message
and, for every data/invoices/<name>.json, data/invoices/<name>.pdf.

The text PDFs are written byte by byte (no PDF library), so they come out identical on every run.
All companies and documents are fictional.
"""

from __future__ import annotations

import json
import sys
from datetime import date
from decimal import Decimal
from pathlib import Path

DATA = Path(__file__).resolve().parent.parent / "data"
ACME = "examples/acme"  # the design-doc example, relative to DATA
NOTE = "Fictional sample document for training use only. All companies are fictional."


# ---------- a minimal text PDF writer ----------

def _escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def pdf_bytes(lines: list[str], lines_per_page: int = 52) -> bytes:
    """Letter-size pages of Helvetica text. A line starting with '# ' is a bold heading."""
    pages = [lines[i:i + lines_per_page] for i in range(0, len(lines), lines_per_page)] or [[]]
    objects: list[bytes] = []

    def add(body: str | bytes) -> int:
        objects.append(body.encode("latin-1") if isinstance(body, str) else body)
        return len(objects)

    catalog = add("")  # filled in once the page tree number is known
    tree = add("")
    regular = add("<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>")
    bold = add("<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>")
    kids = []
    for page_lines in pages:
        ops = ["BT", "14 TL", "50 750 Td"]
        for text in page_lines:
            font, size = ("/F2", 12) if text.startswith("# ") else ("/F1", 10)
            ops.append(f"{font} {size} Tf ({_escape(text.removeprefix('# '))}) Tj T*")
        ops.append("ET")
        stream = "\n".join(ops).encode("latin-1")
        content = add(b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream")
        kids.append(add(
            f"<< /Type /Page /Parent {tree} 0 R /MediaBox [0 0 612 792] "
            f"/Resources << /Font << /F1 {regular} 0 R /F2 {bold} 0 R >> >> /Contents {content} 0 R >>"
        ))
    objects[catalog - 1] = f"<< /Type /Catalog /Pages {tree} 0 R >>".encode("latin-1")
    objects[tree - 1] = (f"<< /Type /Pages /Kids [{' '.join(f'{k} 0 R' for k in kids)}] /Count {len(kids)} >>").encode("latin-1")

    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % number + body + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    out += b"".join(b"%010d 00000 n \n" % offset for offset in offsets)
    out += b"trailer\n<< /Size %d /Root %d 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objects) + 1, catalog, xref)
    return bytes(out)


# ---------- document text ----------

def _money(value: str) -> str:
    return f"${Decimal(value):,.2f}"


def _date(value: str) -> str:
    d = date.fromisoformat(value)
    return f"{d:%B} {d.day}, {d.year}"


def _per(unit: str) -> str:
    return "each" if unit == "each" else f"per {unit}"


def invoice_lines(inv: dict) -> list[str]:
    rows = [
        NOTE, "",
        f"# {inv['vendor'].upper()}",
        "450 Commerce Way, Springfield, IL 62702",
        "",
        "# INVOICE",
        f"Invoice number: {inv['invoice_number']}",
        f"Invoice date: {_date(inv['invoice_date'])}",
        "Bill to: Example Buyer Corp., 1200 Industrial Parkway, Springfield, IL 62701",
        f"Currency: {inv['currency']}",
        "",
        "No. | SKU | Description | Qty | Unit | Unit price | Line total",
    ]
    for number, line in enumerate(inv["lines"], start=1):
        sku = line.get("sku") or "-"
        rows.append(f"{number} | {sku} | {line['description']} | {line['quantity']} | {line['unit']} | "
                    f"{_money(line['unit_price'])} | {_money(line['line_total'])}")
    subtotal = sum(Decimal(line["line_total"]) for line in inv["lines"])
    rows += [
        "",
        f"Subtotal: {_money(subtotal)}",
        f"Tax: {_money(inv['tax'])}",
        f"Other charges: {_money(inv['other_charges'])}",
        f"Total due: {_money(inv['total'])}",
        "",
        "Payment terms: net 30 days.",
    ]
    return rows


def item_sentence(number: int, item: dict) -> list[str]:
    unit = item["unit"]
    out = [f"{number}. {item['description']} (item ID {item['item_id']}, SKU {item['sku']}): "
           f"{_money(item['unit_price'])} {_per(unit)}."]
    for pack in item.get("pack_sizes", []):
        out.append(f"    One {pack['unit']} contains {pack['quantity']} pieces.")
    for tier in item.get("tiers", []):
        out.append(f"    For orders of {tier['min_qty']} or more, the price is {_money(tier['unit_price'])} {_per(unit)}.")
    for rate in item.get("special_rates", []):
        out.append(f"    Special rate ({rate['note']}): {_money(rate['unit_price'])} {_per(unit)} "
                   f"from {_date(rate['start'])} to {_date(rate['end'])}.")
    if item.get("discount_pct"):
        out.append(f"    A negotiated discount of {item['discount_pct']}% applies to this item.")
    return out


def contract_lines(con: dict) -> list[str]:
    rows = [
        NOTE, "",
        f"# OFFICE SUPPLY AGREEMENT {con['contract_id']}",
        f"Contract ID: {con['contract_id']}",
        f"This agreement is made between {con['vendor']} (the \"Vendor\") and Example Buyer Corp. (the \"Buyer\").",
        f"Term: from {_date(con['start_date'])} to {_date(con['end_date'])}.",
        f"All prices are in {con['currency']} and exclude tax.",
        "",
        "# 1. Agreed prices",
        "The Vendor will invoice the items below at these unit prices.",
    ]
    for number, item in enumerate(con["items"], start=1):
        rows += item_sentence(number, item)
    rows += [
        "",
        "# 2. Invoicing",
        "Invoices must show the SKU, quantity, unit and unit price for each line.",
        "Items not listed in section 1 require a separate written quote.",
    ]
    return rows


def scan_pdf(lines: list[str], path: Path) -> None:
    """An image of the first lines, saved as a PDF: no text layer, like a scanner's output."""
    from PIL import Image, ImageDraw

    image = Image.new("L", (850, 1100), color=255)
    draw = ImageDraw.Draw(image)
    for row, text in enumerate(lines[:40]):
        draw.text((40, 40 + row * 24), text.removeprefix("# "), fill=0)
    image.save(path, "PDF", resolution=100.0)


def sample_invoices() -> list[Path]:
    """The sample invoices whose PDF this script makes. An invoice marked "pdf": "supplied" in
    expected.json came with its own PDF from elsewhere, which must never be overwritten."""
    folder = DATA / "invoices"
    supplied = {name for name, spec in json.loads((folder / "expected.json").read_text()).items() if spec.get("pdf") == "supplied"}
    return sorted(p for p in folder.glob("*.json")
                  if not p.name.endswith(".matches.json") and p.stem != "expected" and p.stem not in supplied)


def build() -> dict[str, bytes]:
    """Relative path in data/ -> PDF bytes, for every text PDF."""
    inv = json.loads((DATA / ACME / "acme_invoice.json").read_text())
    con = json.loads((DATA / ACME / "acme_contract.json").read_text())
    pdfs = {f"{ACME}/acme_invoice.pdf": pdf_bytes(invoice_lines(inv)), f"{ACME}/acme_contract.pdf": pdf_bytes(contract_lines(con))}
    for path in sample_invoices():
        pdfs[f"invoices/{path.stem}.pdf"] = pdf_bytes(invoice_lines(json.loads(path.read_text())))
    return pdfs


def main() -> int:
    for name, data in build().items():
        (DATA / name).write_bytes(data)
        print(f"wrote data/{name}")
    scan = DATA / ACME / "acme_invoice_scan.pdf"
    if "--scan" in sys.argv[1:] or not scan.exists():
        inv = json.loads((DATA / ACME / "acme_invoice.json").read_text())
        scan_pdf(invoice_lines(inv), scan)
        print(f"wrote data/{ACME}/acme_invoice_scan.pdf")
    return 0


if __name__ == "__main__":
    sys.exit(main())
