"""Step 3 of ingestion: split the cleaned text into Pinecone records (chunks).

chunk_file(name, data) is the entry point. It picks one of two ways to chunk:

1. Section chunking, for contract PDFs with numbered top-level sections (chunk_contract):
   one chunk per top-level section ("1. Term and Renewal", "6. Early Termination", ...),
   including all its sub-clauses (6.1, 6.2, ...) and any table inside it.
   - Split only at top-level headers: a number, a full stop, a space, then a capitalised
     title, and the number must be the next one in sequence (1, 2, 3, ...).
   - Read the whole document first, so a section that crosses a page break stays whole;
     record the pages each section starts and ends on.
   - The per-page boilerplate line is removed before splitting (clean_contracts.py).
   - The text before section 1 becomes section 0 "Parties". "Signatures" is skipped.
   - Each chunk's text starts with a context line such as
     "Nimbus Wireless – Section 6. Early Termination".
   - Chunk IDs are deterministic, from carrier and section number: "nimbus-s06".

2. Size chunking, for everything else (chunk_text_file): pieces of up to CHUNK_SIZE
   characters with CHUNK_OVERLAP overlap (500 and 50 unless set in .env), IDs '<file>#<n>'.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from langchain_text_splitters import RecursiveCharacterTextSplitter

from .config import SETTINGS

from .clean_contracts import normalise_newlines, remove_boilerplate, tidy_tables
from .read_contracts import Line, read_file, read_pdf_lines

TEXT_FIELD = "chunk_text"  # the field Pinecone embeds

# ---------- section chunking (contracts) ----------

HEADER = re.compile(r"^(\d{1,2})\. ([A-Z].*?\S)\s*$")
LEGAL_SUFFIX = re.compile(r",?\s+(Inc|LLC|Co|Corp|Corporation|Ltd|L\.L\.C)\.?$")
MIN_SECTIONS = 3  # fewer sequential headers than this: not a sectioned document
SKIP_TITLES = {"Signatures"}


@dataclass
class Section:
    number: int
    title: str
    lines: list[Line] = field(default_factory=list)

    @property
    def page_start(self) -> int:
        return self.lines[0].page

    @property
    def page_end(self) -> int:
        return self.lines[-1].page


def find_headers(lines: list[Line]) -> list[tuple[int, int, str]]:
    """(line index, section number, title) for each top-level header, in sequence."""
    headers, expected = [], 1
    for index, line in enumerate(lines):
        match = HEADER.match(line.text.strip())
        if match and int(match.group(1)) == expected:
            headers.append((index, expected, match.group(2)))
            expected += 1
    return headers


def split_sections(lines: list[Line]) -> list[Section]:
    """Section 0 (everything before '1.') plus one Section per top-level header."""
    headers = find_headers(lines)
    if len(headers) < MIN_SECTIONS:
        return []
    sections = []
    if headers[0][0] > 0:
        sections.append(Section(0, "Parties", lines[: headers[0][0]]))
    for position, (start, number, title) in enumerate(headers):
        end = headers[position + 1][0] if position + 1 < len(headers) else len(lines)
        sections.append(Section(number, title, lines[start:end]))
    return sections


def contract_details(text: str) -> dict[str, str]:
    """From the contract's opening: carrier_name ("Nimbus Wireless"), carrier ("Nimbus",
    the short name the contract defines), agreement_no, and effective_date (ISO date)."""
    details = {}
    parties = re.search(r"made between\s+(.+?),\s+\d", text, re.S)
    if parties:
        full_name = " ".join(parties.group(1).split())
        details["carrier_name"] = LEGAL_SUFFIX.sub("", full_name).strip()
    alias = re.search(r'\("([A-Z][A-Za-z]+)"\)', text)  # ... 75201 ("Nimbus"), and Acme ...
    if alias:
        details["carrier"] = alias.group(1)
    number = re.search(r"Agreement No\.\s*([A-Z0-9-]+)", text)
    if number:
        details["agreement_no"] = number.group(1)
    date = re.search(r"Effective Date:\s*([A-Z][a-z]+ \d{1,2}, \d{4})", text)
    if date:
        details["effective_date"] = datetime.strptime(date.group(1), "%B %d, %Y").date().isoformat()
    return details


def carrier_from_filename(name: str) -> str:
    stem = name.rsplit(".", 1)[0]
    return " ".join(stem.split("_Acme")[0].split("_"))


def chunk_id(carrier: str, section_number: int) -> str:
    """Deterministic ID from carrier and section, e.g. 'nimbus-s06'."""
    slug = re.sub(r"[^a-z0-9]+", "-", carrier.lower()).strip("-")
    return f"{slug}-s{section_number:02d}"


def chunk_contract(name: str, data: bytes) -> list[dict] | None:
    """Pinecone records, one per section; None if the PDF has no numbered section structure.

    Metadata on every chunk: carrier, agreement_no, effective_date, file, section_number,
    section_title, page_start, page_end, text. The embedded field chunk_text is the
    context line plus the section text.
    """
    sections = split_sections(remove_boilerplate(read_pdf_lines(data)))
    if not sections:
        return None
    opening = tidy_tables(sections[0].lines) if sections[0].number == 0 else ""
    details = contract_details(opening)
    carrier_name = details.get("carrier_name") or carrier_from_filename(name)
    carrier = details.get("carrier") or carrier_name.split()[0]

    records = []
    for section in sections:
        if section.title in SKIP_TITLES:
            continue
        text = tidy_tables(section.lines)
        record = {
            "_id": chunk_id(carrier, section.number),
            TEXT_FIELD: f"{carrier_name} – Section {section.number}. {section.title}\n{text}",
            "carrier": carrier,
            "file": name,
            "section_number": section.number,
            "section_title": section.title,
            "page_start": section.page_start,
            "page_end": section.page_end,
            "text": text,
        }
        for key in ("agreement_no", "effective_date"):
            if key in details:
                record[key] = details[key]
        records.append(record)
    return records


# ---------- size chunking (everything else) ----------

# Changeable in .env (see config.py).
CHUNK_SIZE = SETTINGS["chunk_size"]
CHUNK_OVERLAP = SETTINGS["chunk_overlap"]
# Split on line breaks first; fall back to sentences, then words, for long paragraphs.
SEPARATORS = ["\n", ". ", " ", ""]


def make_splitter() -> RecursiveCharacterTextSplitter:
    return RecursiveCharacterTextSplitter(
        chunk_size=CHUNK_SIZE,
        chunk_overlap=CHUNK_OVERLAP,
        separators=SEPARATORS,
        keep_separator="end",  # keep a sentence's ". " with that sentence
        strip_whitespace=True,
    )


def chunk_text_file(name: str, data: bytes) -> list[dict]:
    """Chunks of up to CHUNK_SIZE characters: {_id: '<file>#<n>', chunk_text, file, chunk[, page]}."""
    splitter = make_splitter()
    records = []
    for page, text in read_file(name, data):
        for piece in splitter.split_text(normalise_newlines(text)):
            number = len(records) + 1
            record = {"_id": f"{name}#{number}", TEXT_FIELD: piece, "file": name, "chunk": number}
            if page is not None:
                record["page"] = page
            records.append(record)
    return records


# ---------- entry point ----------


def chunk_file(name: str, data: bytes) -> list[dict]:
    """Split a file into Pinecone records: by section for sectioned contract PDFs, else by size."""
    if Path(name).suffix.lower() == ".pdf":
        records = chunk_contract(name, data)
        if records is not None:
            return records
    return chunk_text_file(name, data)
