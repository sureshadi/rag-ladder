"""In-memory stand-in for a Pinecone document index, used by the tests (no network)."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

# A fictional accounts-payable policy: a long non-contract document, chunked by size.
POLICY = Path(__file__).resolve().parent / "fixtures" / "ap_invoice_review_policy.md"


class FakeMatch:
    def __init__(self, doc: dict, score: float, include_fields: list[str]):
        self.id = doc["_id"]
        self.score = score
        if include_fields == ["*"]:
            self._fields = dict(doc)
        else:
            self._fields = {f: doc[f] for f in include_fields if f in doc}

    def get(self, name):
        return self._fields.get(name)


class FakeDocuments:
    def __init__(self):
        self.spaces: dict[str, dict[str, dict]] = {}  # namespace -> {id: doc}, like Pinecone
        self.upsert_sizes: list[int] = []
        self.deleted_ids: list[str] = []
        self.search_filters: list = []

    @property
    def docs(self) -> dict[str, dict]:
        """Documents in the default namespace (the one the document store uses)."""
        return self.space("__default__")

    def space(self, namespace: str) -> dict[str, dict]:
        return self.spaces.setdefault(namespace, {})

    def upsert(self, namespace, documents):
        docs = self.space(namespace)
        self.upsert_sizes.append(len(documents))
        for doc in documents:
            docs[doc["_id"]] = dict(doc)

    def delete(self, namespace, ids=None, filter=None, delete_all=False):
        docs = self.space(namespace)
        if ids is not None:
            targets = list(ids)
        elif filter is not None:
            ((field, cond),) = filter.items()
            targets = [i for i, d in docs.items() if d.get(field) == cond["$eq"]]
        else:
            targets = list(docs) if delete_all else []
        for doc_id in targets:
            self.deleted_ids.append(doc_id)
            docs.pop(doc_id, None)

    def fetch(self, namespace, ids=None, filter=None, include_fields=None, pagination_token=None, limit=None):
        docs = self.space(namespace)
        # Like Pinecone: {id: Document}; a filtered fetch is paged (2 per page here, to exercise paging).
        if ids is not None:
            found = [docs[i] for i in ids if i in docs]
            page, next_token = found, None
        else:
            ((field, cond),) = filter.items()
            found = sorted((d for d in docs.values() if d.get(field) == cond["$eq"]), key=lambda d: d["_id"])
            start = int(pagination_token or 0)
            page = found[start:start + 2]
            next_token = str(start + 2) if start + 2 < len(found) else None
        fields = include_fields or []
        documents = {d["_id"]: FakeMatch(d, 0.0, fields) for d in page}
        return SimpleNamespace(documents=documents, pagination=SimpleNamespace(next=next_token))

    def list(self, namespace, prefix=None):
        docs = self.space(namespace)
        # Like Pinecone's paginator: records with an .id, sorted by ID.
        ids = sorted(i for i in docs if prefix is None or i.startswith(prefix))
        return iter([SimpleNamespace(id=i) for i in ids])

    def search(self, namespace, top_k, score_by, include_fields, filter=None):
        docs = self.space(namespace)
        self.search_filters.append(filter)
        query_words = set(score_by[0]["query"].lower().split())
        scored = []
        for doc in docs.values():
            if filter:  # supports {"field": {"$eq": value}}
                ((field, cond),) = filter.items()
                if doc.get(field) != cond["$eq"]:
                    continue
            words = set(doc["chunk_text"].lower().split())
            overlap = len(query_words & words)
            if overlap:
                scored.append((overlap / len(query_words), doc))
        scored.sort(key=lambda pair: (-pair[0], pair[1]["_id"]))
        return SimpleNamespace(matches=[FakeMatch(d, s, include_fields) for s, d in scored[:top_k]])


class FakeIndex:
    def __init__(self):
        self.documents = FakeDocuments()


def make_pdf(pages: list[str]) -> bytes:
    """Build a minimal valid PDF with one line of Helvetica text per page."""
    objects = ["<< /Type /Catalog /Pages 2 0 R >>"]
    kids = " ".join(f"{4 + 2 * i} 0 R" for i in range(len(pages)))
    objects.append(f"<< /Type /Pages /Kids [{kids}] /Count {len(pages)} >>")
    objects.append("<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    for i, text in enumerate(pages):
        content_id = 5 + 2 * i
        objects.append(
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            f"/Resources << /Font << /F1 3 0 R >> >> /Contents {content_id} 0 R >>"
        )
        stream = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET"
        objects.append(f"<< /Length {len(stream)} >>\nstream\n{stream}\nendstream")
    out = b"%PDF-1.4\n"
    offsets = []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += f"{number} 0 obj\n{body}\nendobj\n".encode("latin-1")
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    out += "".join(f"{o:010d} 00000 n \n" for o in offsets).encode()
    out += f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    return out
