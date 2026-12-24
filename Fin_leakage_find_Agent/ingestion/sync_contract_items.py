"""Contract line items in Pinecone, for the embedding step of invoice matching.

Items live in their own namespace (INVOICE_ITEMS_NAMESPACE, default 'contract-items') of the same
index as the documents, so they never show up in the document chatbot. One record per item:

    _id          '<contract_id>::<item_id>', e.g. 'C-2026-ACME::MOUSE-01'
    chunk_text   description, SKU and unit (Pinecone embeds this field)
    contract_id  used to search only the contract being checked
    item_id, description

sync() uploads a contract's items and removes that contract's items that are no longer in it.
It never touches other contracts' items or the documents namespace.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from .config import SETTINGS
from tools.models import Contract, ContractItem

from .chunk_contracts import TEXT_FIELD
from .vector_store import BATCH_SIZE, Store, _iter_ids

ITEMS_NAMESPACE = SETTINGS["items_namespace"]
SEPARATOR = "::"


def record_id(contract_id: str, item_id: str) -> str:
    return f"{contract_id}{SEPARATOR}{item_id}"


def item_text(item: ContractItem) -> str:
    """What gets embedded: the words an invoice line is likely to share with the item."""
    sku = f" SKU {item.sku}." if item.sku else ""
    return f"{item.description}.{sku} Sold per {item.unit}."


def item_record(contract: Contract, item: ContractItem) -> dict:
    return {
        "_id": record_id(contract.contract_id, item.item_id),
        TEXT_FIELD: item_text(item),
        "contract_id": contract.contract_id,
        "item_id": item.item_id,
        "description": item.description,
    }


@dataclass(frozen=True)
class SyncResult:
    uploaded: int
    removed: list[str]
    searchable: bool


class ItemIndex:
    def __init__(self, index, namespace: str = ITEMS_NAMESPACE):
        self.index = index
        self.namespace = namespace

    def stored_ids(self, contract_id: str) -> list[str]:
        """Record IDs of one contract's items."""
        prefix = contract_id + SEPARATOR
        ids = _iter_ids(self.index.documents.list(namespace=self.namespace))
        return sorted(i for i in ids if i and i.startswith(prefix))

    def sync(self, contract: Contract, progress: Callable[[str], None] | None = None) -> SyncResult:
        say = progress or (lambda message: None)
        records = [item_record(contract, item) for item in contract.items]
        if not records:
            raise ValueError(f"contract {contract.contract_id} has no items")
        old = set(self.stored_ids(contract.contract_id))
        for start in range(0, len(records), BATCH_SIZE):
            self.index.documents.upsert(namespace=self.namespace, documents=records[start:start + BATCH_SIZE])
        say(f"Uploaded {len(records)} items of contract {contract.contract_id}")

        stale = sorted(old - {r["_id"] for r in records})
        if stale:
            self.index.documents.delete(namespace=self.namespace, ids=stale)
            say(f"Removed {len(stale)} items no longer in the contract: {', '.join(stale)}")

        say("Waiting for the vector database to make the items searchable...")
        searchable = Store(self.index, self.namespace).wait_until_searchable(records[-1])
        if not searchable:
            say("Still indexing; the items will be searchable within a minute")
        return SyncResult(len(records), stale, searchable)

    def search(self, contract_id: str, text: str, k: int = 5) -> list[tuple[str, float]]:
        """(item_id, score) for the k items of this contract closest in meaning to text."""
        response = self.index.documents.search(
            namespace=self.namespace,
            top_k=k,
            score_by=[{"type": "embed", "fields": [TEXT_FIELD], "query": text}],
            include_fields=["item_id"],
            filter={"contract_id": {"$eq": contract_id}},
        )
        results = []
        for m in response.matches:
            item_id = m.get("item_id") if hasattr(m, "get") else None
            results.append((item_id or m.id.split(SEPARATOR, 1)[-1], float(m.score)))
        return results
