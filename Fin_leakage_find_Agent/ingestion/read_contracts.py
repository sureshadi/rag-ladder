"""Step 1 of ingestion: get the text out of contract files.

    find_files      folders and files -> the supported files they contain, sorted
    read_file       .txt / .md / .pdf -> (page number or None, text) pieces
    read_pdf_lines  a PDF -> every line in layout mode, tagged with its page number

Nothing here changes the text: cleaning is step 2 (clean_contracts.py).
"""

from __future__ import annotations

import io
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

from .config import SETTINGS

# Changeable in .env (DOCS_DIR, see config.py): the sample documents the CLI and chatbot load by default.
DOCS_DIR = SETTINGS["docs_dir"]
SUPPORTED_TYPES = (".txt", ".md", ".pdf")


@dataclass
class Line:
    page: int
    text: str  # layout text: leading spaces kept, trailing stripped


def find_files(paths: Iterable[Path]) -> list[Path]:
    """Expand files and folders into the supported files they contain, sorted."""
    found = []
    for path in paths:
        if path.is_dir():
            found += [p for p in sorted(path.rglob("*")) if p.suffix.lower() in SUPPORTED_TYPES and p.is_file()]
        elif path.is_file():
            found.append(path)
        else:
            raise ValueError(f"{path} does not exist")
    return found


def read_file(name: str, data: bytes) -> list[tuple[int | None, str]]:
    """Return (page number or None, text) pieces for a supported file.

    PDFs give one piece per page (pypdf's plain text layer). Text files give one piece,
    decoded as UTF-8 (a byte-order mark is dropped); line endings are left as they are.
    """
    suffix = Path(name).suffix.lower()
    if suffix not in SUPPORTED_TYPES:
        raise ValueError(f"{name}: unsupported file type (use {', '.join(SUPPORTED_TYPES)})")
    if suffix == ".pdf":
        from pypdf import PdfReader

        reader = PdfReader(io.BytesIO(data))
        return [(number, page.extract_text() or "") for number, page in enumerate(reader.pages, start=1)]
    try:
        return [(None, data.decode("utf-8-sig"))]
    except UnicodeDecodeError as error:
        raise ValueError(f"{name}: not UTF-8 text") from error


def read_pdf_lines(data: bytes) -> list[Line]:
    """Every line of a PDF in order, tagged with its page number, trailing spaces stripped.

    Layout mode keeps table columns apart ("Number of lines      150"), which
    clean_contracts.tidy_tables needs to turn table rows into "Label: value".
    """
    from pypdf import PdfReader

    lines = []
    for number, page in enumerate(PdfReader(io.BytesIO(data)).pages, start=1):
        for raw in (page.extract_text(extraction_mode="layout") or "").splitlines():
            lines.append(Line(number, raw.rstrip()))
    return lines
