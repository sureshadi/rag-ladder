"""Step 4 of ingestion: read, clean and chunk a file, then upload its chunks to Pinecone.

    ingest_file   one file: chunk it (steps 1-3), upload, drop chunks of the previous version, wait
    verify_files  chunk files locally and compare with what Pinecone stores (reads only)
    remove_file   delete every chunk of a file
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from .chunk_contracts import chunk_file
from .vector_store import Store

Progress = Callable[[str], None]


def ingest_file(store: Store, name: str, data: bytes, progress: Progress | None = None) -> int:
    """Chunk and upsert one file, replacing any earlier version. Returns the chunk count."""
    say = progress or (lambda message: None)
    records = chunk_file(name, data)
    if not records:
        raise ValueError(f"{name}: no text found")
    say(f"Split into {len(records)} chunks")

    old_ids = set(store.file_ids(name))
    for uploaded in store.upsert(records):
        say(f"Uploaded {uploaded} of {len(records)} chunks")

    # Same IDs were overwritten above; only remove chunks the new version no longer has.
    # (Deleting everything first is unsafe: Pinecone applies deletes asynchronously.)
    stale = sorted(old_ids - {r["_id"] for r in records})
    if stale:
        store.delete(stale)
        say(f"Removed {len(stale)} chunks from the previous version")

    say("Waiting for the vector database to make the chunks searchable...")
    if not store.wait_until_searchable(records[-1]):
        say("Still indexing; the file will be searchable within a minute")
    return len(records)


def remove_file(store: Store, name: str) -> None:
    """Remove every chunk of a file."""
    store.delete(store.file_ids(name))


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


def verify_files(store: Store, files: list[tuple[str, bytes]]) -> list[FileCheck]:
    """Chunk each file locally and compare with Pinecone. Reads only; uploads nothing."""
    stored = store.stored_ids_by_file()
    checks = []
    for name, data in files:
        try:
            local_ids = [r["_id"] for r in chunk_file(name, data)]
            error = None if local_ids else "no text found"
        except ValueError as problem:
            local_ids, error = [], str(problem)
        checks.append(FileCheck(name, local_ids, stored.get(name, []), error))
    return checks
