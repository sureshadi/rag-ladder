"""In-memory stand-in for a Pinecone document index, used by the tests (no network)."""

from __future__ import annotations

from types import SimpleNamespace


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
        self.docs: dict[str, dict] = {}
        self.upsert_sizes: list[int] = []
        self.deleted_ids: list[str] = []
        self.search_filters: list = []

    def upsert(self, namespace, documents):
        self.upsert_sizes.append(len(documents))
        for doc in documents:
            self.docs[doc["_id"]] = dict(doc)

    def delete(self, namespace, ids=None, filter=None, delete_all=False):
        if ids is not None:
            targets = list(ids)
        elif filter is not None:
            ((field, cond),) = filter.items()
            targets = [i for i, d in self.docs.items() if d.get(field) == cond["$eq"]]
        else:
            targets = list(self.docs) if delete_all else []
        for doc_id in targets:
            self.deleted_ids.append(doc_id)
            self.docs.pop(doc_id, None)

    def fetch(self, namespace, ids=None, filter=None, include_fields=None, pagination_token=None, limit=None):
        # Like Pinecone: {id: Document}; a filtered fetch is paged (2 per page here, to exercise paging).
        if ids is not None:
            found = [self.docs[i] for i in ids if i in self.docs]
            page, next_token = found, None
        else:
            ((field, cond),) = filter.items()
            found = sorted((d for d in self.docs.values() if d.get(field) == cond["$eq"]), key=lambda d: d["_id"])
            start = int(pagination_token or 0)
            page = found[start:start + 2]
            next_token = str(start + 2) if start + 2 < len(found) else None
        fields = include_fields or []
        documents = {d["_id"]: FakeMatch(d, 0.0, fields) for d in page}
        return SimpleNamespace(documents=documents, pagination=SimpleNamespace(next=next_token))

    def list(self, namespace, prefix=None):
        # Like Pinecone's paginator: records with an .id, sorted by ID.
        ids = sorted(i for i in self.docs if prefix is None or i.startswith(prefix))
        return iter([SimpleNamespace(id=i) for i in ids])

    def search(self, namespace, top_k, score_by, include_fields, filter=None):
        self.search_filters.append(filter)
        query_words = set(score_by[0]["query"].lower().split())
        scored = []
        for doc in self.docs.values():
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
