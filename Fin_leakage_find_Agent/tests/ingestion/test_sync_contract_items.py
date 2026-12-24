"""Contract items in Pinecone: their own namespace, synced per contract, searched per contract."""

import unittest

from ingestion import sync_contract_items, vector_store
from tests.fakes import FakeIndex

from tests.tools.helpers import contract, item

MOUSE = item()
CHARGER = item(item_id="CHG-65W", sku="CHG-65W", description="Laptop Charger 65W")


class ItemIndexTests(unittest.TestCase):
    def setUp(self):
        self.index = FakeIndex()
        self.items = sync_contract_items.ItemIndex(self.index)

    def stored(self):
        return self.index.documents.space(sync_contract_items.ITEMS_NAMESPACE)

    def test_record_shape(self):
        record = sync_contract_items.item_record(contract(CHARGER), CHARGER)
        self.assertEqual(record["_id"], "C-1::CHG-65W")
        self.assertEqual(record["chunk_text"], "Laptop Charger 65W. SKU CHG-65W. Sold per each.")
        self.assertEqual((record["contract_id"], record["item_id"]), ("C-1", "CHG-65W"))

    def test_sync_uses_its_own_namespace(self):
        result = self.items.sync(contract(MOUSE, CHARGER))
        self.assertEqual((result.uploaded, result.removed, result.searchable), (2, [], True))
        self.assertEqual(sorted(self.stored()), ["C-1::CHG-65W", "C-1::MOUSE-01"])
        self.assertEqual(self.index.documents.docs, {})  # the documents namespace is untouched
        self.assertEqual(vector_store.Store(self.index).list_sources(), {})  # the chatbot sees nothing new

    def test_resync_removes_only_this_contracts_dropped_items(self):
        self.items.sync(contract(MOUSE, CHARGER))
        self.items.sync(contract(MOUSE, contract_id="C-2"))
        self.items.sync(contract(MOUSE))  # C-1 without the charger
        self.assertEqual(sorted(self.stored()), ["C-1::MOUSE-01", "C-2::MOUSE-01"])

    def test_search_is_limited_to_one_contract(self):
        self.items.sync(contract(MOUSE, CHARGER))
        self.items.sync(contract(item(item_id="CHG-90W", sku=None, description="Laptop Charger 90W"), contract_id="C-2"))
        found = self.items.search("C-1", "laptop charger")
        self.assertEqual([item_id for item_id, _ in found], ["CHG-65W"])
        self.assertEqual(self.index.documents.search_filters[-1], {"contract_id": {"$eq": "C-1"}})

    def test_contract_without_items(self):
        empty = contract(MOUSE).model_copy(update={"items": []})
        with self.assertRaisesRegex(ValueError, "no items"):
            self.items.sync(empty)


if __name__ == "__main__":
    unittest.main()
