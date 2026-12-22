"""Pinecone storage for the RAG app: load files, chunk them, upsert, search, list, delete.

Pinecone embeds the text itself (integrated embedding, llama-text-embed-v2), so
chunks are sent as plain text and questions are searched as plain text.
"""

from __future__ import annotations

import io
import os
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable

from dotenv import load_dotenv
from langchain_text_splitters import RecursiveCharacterTextSplitter

from .config import PROJECT_DIR, SETTINGS

# Changeable in .env (see config.py): docs folder, index, namespace, chunk size and overlap.
DOCS_DIR = SETTINGS["docs_dir"]
INDEX_NAME = SETTINGS["index_name"]
NAMESPACE = SETTINGS["namespace"]
CLOUD, REGION = "aws", "us-east-1"
TEXT_FIELD = "chunk_text"

CHUNK_SIZE = SETTINGS["chunk_size"]
CHUNK_OVERLAP = SETTINGS["chunk_overlap"]
# Split on line breaks first; fall back to sentences, then words, for long paragraphs.
SEPARATORS = ["\n", ". ", " ", ""]

SUPPORTED_TYPES = (".txt", ".md", ".pdf")
BATCH_SIZE = 96  # Pinecone's per-request limit for an index that embeds text
REQUIRED_KEYS = ("OPENAI_API_KEY", "PINECONE_API_KEY")


# ---------- keys ----------

def missing_keys() -> list[str]:
    """Load .env and return the names of required API keys that are not set."""
    load_dotenv(PROJECT_DIR / ".env")
    return [name for name in REQUIRED_KEYS if not os.environ.get(name)]


# ---------- reading and chunking ----------

def make_splitter() -> RecursiveCharacterTextSplitter:
    return RecursiveCharacterTextSplitter(
        chunk_size=CHUNK_SIZE,
        chunk_overlap=CHUNK_OVERLAP,
        separators=SEPARATORS,
        keep_separator="end",  # keep a sentence's ". " with that sentence
        strip_whitespace=True,
    )


def read_file(name: str, data: bytes) -> list[tuple[int | None, str]]:
    """Return (page number or None, text) pieces for a supported file."""
    suffix = Path(name).suffix.lower()
    if suffix not in SUPPORTED_TYPES:
        raise ValueError(f"{name}: unsupported file type (use {', '.join(SUPPORTED_TYPES)})")
    if suffix == ".pdf":
        from pypdf import PdfReader

        reader = PdfReader(io.BytesIO(data))
        return [(number, page.extract_text() or "") for number, page in enumerate(reader.pages, start=1)]
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError as error:
        raise ValueError(f"{name}: not UTF-8 text") from error
    return [(None, text.replace("\r\n", "\n").replace("\r", "\n"))]


def chunk_file(name: str, data: bytes) -> list[dict]:
    """Split a file into Pinecone documents.

    PDFs with numbered top-level sections ("1. Term and Renewal", ...) get one chunk per
    section (see contract_chunker.py). Everything else is split into chunks of up to
    CHUNK_SIZE characters with CHUNK_OVERLAP overlap (500 and 50 unless set in .env):
    {_id: '<file>#<n>', chunk_text, file, chunk[, page]}.
    """
    if Path(name).suffix.lower() == ".pdf":
        from .rag import contract_chunker

        records = contract_chunker.chunk_contract(name, data)
        if records is not None:
            return records

    splitter = make_splitter()
    records = []
    for page, text in read_file(name, data):
        for piece in splitter.split_text(text):
            number = len(records) + 1
            record = {"_id": f"{name}#{number}", TEXT_FIELD: piece, "file": name, "chunk": number}
            if page is not None:
                record["page"] = page
            records.append(record)
    return records


def iter_files(paths: Iterable[Path]) -> list[Path]:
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


# ---------- Pinecone ----------

@dataclass
class FileCheck:
    """Local chunking of one file compared with what Pinecone stores for it."""

    name: str
    local_ids: list[str]
    stored_ids: list[str]
    error: str | None = None  # the file could not be chunked locally

    @property
    def missing(self) -> list[str]:  # would be added by an ingest
        return sorted(set(self.local_ids) - set(self.stored_ids))

    @property
    def extra(self) -> list[str]:  # would be removed by an ingest
        return sorted(set(self.stored_ids) - set(self.local_ids))

    @property
    def ok(self) -> bool:
        return self.error is None and not self.missing and not self.extra


@dataclass
class Match:
    id: str
    score: float
    text: str  # the embedded chunk_text (for contracts: context line + section text)
    file: str
    chunk: int | None = None
    page: int | None = None
    # Set for section-chunked contracts only.
    carrier: str | None = None
    agreement_no: str | None = None
    effective_date: str | None = None
    section_number: int | None = None
    section_title: str | None = None
    page_start: int | None = None
    page_end: int | None = None


CONTRACT_FIELDS = [
    "carrier", "agreement_no", "effective_date", "section_number", "section_title", "page_start", "page_end",
]
LEGACY_FILE_FIELD = "source"  # older chunks named their file "source"
ID_FETCH_BATCH = 100
DELETE_BATCH = 1000


def _int_or_none(value):
    return int(value) if value is not None else None


def _field(match, name: str):
    getter = getattr(match, "get", None)
    if callable(getter):
        return getter(name)
    return getattr(match, name, None)


def _iter_ids(listing) -> Iterable[str]:
    """documents.list(...) returns a paginator of records with an .id; it fetches pages as needed."""
    for record in listing:
        yield record.id


class Store:
    def __init__(self, index, namespace: str = NAMESPACE):
        self.index = index
        self.namespace = namespace

    # ----- writes -----

    def add_file(self, name: str, data: bytes, progress: Callable[[str], None] | None = None) -> int:
        """Chunk and upsert one file, replacing any earlier version. Returns the chunk count."""
        say = progress or (lambda message: None)
        records = chunk_file(name, data)
        if not records:
            raise ValueError(f"{name}: no text found")
        say(f"Split into {len(records)} chunks")

        old_ids = set(self.file_ids(name))
        for start in range(0, len(records), BATCH_SIZE):
            batch = records[start:start + BATCH_SIZE]
            self.index.documents.upsert(namespace=self.namespace, documents=batch)
            say(f"Uploaded {start + len(batch)} of {len(records)} chunks")

        # Same IDs were overwritten above; only remove chunks the new version no longer has.
        # (Deleting everything first is unsafe: Pinecone applies deletes asynchronously.)
        stale = sorted(old_ids - {r["_id"] for r in records})
        if stale:
            self.index.documents.delete(namespace=self.namespace, ids=stale)
            say(f"Removed {len(stale)} chunks from the previous version")

        say("Waiting for Pinecone to make the chunks searchable...")
        if not self.wait_until_searchable(records[-1]):
            say("Still indexing; the file will be searchable within a minute")
        return len(records)

    def delete_source(self, name: str) -> None:
        """Remove every chunk of a file."""
        ids = self.file_ids(name)
        for start in range(0, len(ids), DELETE_BATCH):
            self.index.documents.delete(namespace=self.namespace, ids=ids[start:start + DELETE_BATCH])

    # ----- reads -----

    def _scan(self) -> dict[str, dict]:
        """Chunk ID -> {'file', 'carrier'} for every chunk in the namespace.

        IDs like '<file>#<n>' carry the file name and have no carrier. Contract IDs like
        'nimbus-s06' don't carry the file name, so their fields are read by fetching them by ID.
        (A filtered fetch on 'file' would be simpler, but on the live index it returned no
        documents, so it isn't relied on.)
        """
        chunks: dict[str, dict] = {}
        unnamed = []
        for doc_id in _iter_ids(self.index.documents.list(namespace=self.namespace)):
            if doc_id and "#" in doc_id:
                chunks[doc_id] = {"file": doc_id.rsplit("#", 1)[0], "carrier": None}
            elif doc_id:
                unnamed.append(doc_id)
        for start in range(0, len(unnamed), ID_FETCH_BATCH):
            response = self.index.documents.fetch(
                namespace=self.namespace,
                ids=unnamed[start:start + ID_FETCH_BATCH],
                include_fields=["file", "carrier"],
            )
            for doc_id, doc in response.documents.items():
                chunks[doc_id] = {"file": doc.get("file") or doc_id, "carrier": doc.get("carrier")}
        return chunks

    def chunk_files(self) -> dict[str, str]:
        """Chunk ID -> file name, for every chunk in the namespace."""
        return {doc_id: info["file"] for doc_id, info in self._scan().items()}

    def list_carriers(self) -> list[str]:
        """Carriers of the stored contracts, e.g. ['Harborline', 'Nimbus', 'Quillon', 'Vertex']."""
        return sorted({info["carrier"] for info in self._scan().values() if info["carrier"]})

    def file_ids(self, name: str) -> list[str]:
        """IDs of all chunks of a file."""
        return sorted(doc_id for doc_id, file in self.chunk_files().items() if file == name)

    def stored_ids_by_file(self) -> dict[str, list[str]]:
        """File name -> sorted chunk IDs stored in Pinecone."""
        grouped: dict[str, list[str]] = {}
        for doc_id, file in self.chunk_files().items():
            grouped.setdefault(file, []).append(doc_id)
        return {file: sorted(ids) for file, ids in sorted(grouped.items())}

    def verify_files(self, files: list[tuple[str, bytes]]) -> list[FileCheck]:
        """Chunk each file locally and compare with Pinecone. Reads only; uploads nothing."""
        stored = self.stored_ids_by_file()
        checks = []
        for name, data in files:
            try:
                local_ids = [r["_id"] for r in chunk_file(name, data)]
                error = None if local_ids else "no text found"
            except ValueError as problem:
                local_ids, error = [], str(problem)
            checks.append(FileCheck(name, local_ids, stored.get(name, []), error))
        return checks

    def list_sources(self) -> dict[str, int]:
        """File name -> number of chunks stored."""
        counts: dict[str, int] = {}
        for name in self.chunk_files().values():
            counts[name] = counts.get(name, 0) + 1
        return dict(sorted(counts.items()))

    def search(self, query: str, k: int = 4, carrier: str | None = None) -> list[Match]:
        """Top-k chunks for the query. With a carrier, only that carrier's contract chunks."""
        options = {"filter": {"carrier": {"$eq": carrier}}} if carrier else {}
        response = self.index.documents.search(
            namespace=self.namespace,
            top_k=k,
            score_by=[{"type": "embed", "fields": [TEXT_FIELD], "query": query}],
            include_fields=[TEXT_FIELD, "file", LEGACY_FILE_FIELD, "chunk", "page", *CONTRACT_FIELDS],
            **options,
        )
        return [
            Match(
                id=m.id,
                score=float(m.score),
                text=_field(m, TEXT_FIELD) or "",
                file=_field(m, "file") or _field(m, LEGACY_FILE_FIELD) or m.id.rsplit("#", 1)[0],
                chunk=_int_or_none(_field(m, "chunk")),
                page=_int_or_none(_field(m, "page")),
                carrier=_field(m, "carrier"),
                agreement_no=_field(m, "agreement_no"),
                effective_date=_field(m, "effective_date"),
                section_number=_int_or_none(_field(m, "section_number")),
                section_title=_field(m, "section_title"),
                page_start=_int_or_none(_field(m, "page_start")),
                page_end=_int_or_none(_field(m, "page_end")),
            )
            for m in response.matches
        ]

    def wait_until_searchable(self, record: dict, timeout_s: float = 60, interval_s: float = 2) -> bool:
        """Pinecone indexes asynchronously; poll an exact-text search until the record shows up."""
        deadline = time.monotonic() + timeout_s
        while True:
            response = self.index.documents.search(
                namespace=self.namespace,
                top_k=10,
                score_by=[{"type": "text", "fields": [TEXT_FIELD], "query": record[TEXT_FIELD][:200]}],
                include_fields=[],
            )
            if any(m.id == record["_id"] for m in response.matches):
                return True
            if time.monotonic() >= deadline:
                return False
            time.sleep(interval_s)


def ensure_index(pc, name: str = INDEX_NAME) -> None:
    """Create the index on first use; reuse it if it already has the right schema."""
    if pc.indexes.exists(name=name):
        schema = pc.indexes.describe(name=name).schema
        field = schema.fields.get(TEXT_FIELD) if schema else None
        if not (getattr(field, "embed", None) and getattr(field, "full_text_search", None)):
            raise RuntimeError(
                f"Pinecone index '{name}' exists but has no '{TEXT_FIELD}' field with embed and "
                "full_text_search. Set PINECONE_INDEX in .env to a different name."
            )
        return
    from pinecone import SchemaBuilder

    schema = SchemaBuilder().add_string_field(TEXT_FIELD, full_text_search={"language": "en"}, embed={}).build()
    # Waits until the index is ready.
    pc.indexes.create(
        name=name,
        schema=schema,
        deployment={"deployment_type": "managed", "cloud": CLOUD, "region": REGION},
    )


def connect(name: str = INDEX_NAME) -> Store:
    """Connect to Pinecone (key from .env or the environment) and return a Store."""
    missing = missing_keys()
    if "PINECONE_API_KEY" in missing:
        raise RuntimeError("PINECONE_API_KEY is not set")
    from pinecone import Pinecone

    pc = Pinecone(api_key=os.environ["PINECONE_API_KEY"])
    ensure_index(pc, name)
    return Store(pc.index(name=name))
