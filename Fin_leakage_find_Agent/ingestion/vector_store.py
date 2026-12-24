"""Pinecone storage for contract chunks: upsert, delete, list, search.

Pinecone embeds the text itself (integrated embedding, llama-text-embed-v2), so
chunks are sent as plain text and questions are searched as plain text.
This module only talks to Pinecone; reading, cleaning and chunking files are the
ingestion steps (read_contracts, clean_contracts, chunk_contracts, ingest_contracts).
"""

from __future__ import annotations

import os
import time
from dataclasses import dataclass
from typing import Iterable

from .config import SETTINGS, missing_keys

from .chunk_contracts import TEXT_FIELD

# Changeable in .env (see config.py): index and namespace.
INDEX_NAME = SETTINGS["index_name"]
NAMESPACE = SETTINGS["namespace"]
CLOUD, REGION = "aws", "us-east-1"
BATCH_SIZE = 96  # Pinecone's per-request limit for an index that embeds text


# ---------- Pinecone ----------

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

    def upsert(self, records: list[dict]) -> Iterable[int]:
        """Upload records in batches of BATCH_SIZE; yields the running count after each batch."""
        for start in range(0, len(records), BATCH_SIZE):
            batch = records[start:start + BATCH_SIZE]
            self.index.documents.upsert(namespace=self.namespace, documents=batch)
            yield start + len(batch)

    def delete(self, ids: list[str]) -> None:
        """Remove chunks by ID, in batches of DELETE_BATCH."""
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
                f"Vector database index '{name}' exists but has no '{TEXT_FIELD}' field with embed and "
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
