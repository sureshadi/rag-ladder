"""Tests for section-based contract chunking, run against the four real PDFs in ../vector-database/docs."""

import unittest
from unittest import mock

from ingestion import ask_contracts, chunk_contracts, clean_contracts, read_contracts, vector_store
from ingestion.ingest_contracts import ingest_file, remove_file
from tests.fakes import FakeIndex, make_pdf

# file -> (carrier, full carrier name used in the context line, agreement number)
CONTRACTS = {
    "Harborline_Wireless_Acme_Agreement.pdf": ("Harborline", "Harborline Wireless", "HW-SMB-2027-0057"),
    "Nimbus_Wireless_Acme_Agreement.pdf": ("Nimbus", "Nimbus Wireless", "NW-BSA-2027-0418"),
    "Quillon_Wireless_Acme_Agreement.pdf": ("Quillon", "Quillon Wireless", "QW-ENT-2027-0201"),
    "Vertex_Mobile_Acme_Agreement.pdf": ("Vertex", "Vertex Mobile", "VM-EA-27-1093"),
}
SCHEMA = {
    "_id", "chunk_text", "carrier", "agreement_no", "effective_date", "file",
    "section_number", "section_title", "page_start", "page_end", "text",
}
TITLES = [
    "Parties", "Term and Renewal", "Services and Pricing", "Devices", "Service Levels and Support",
    "Billing and Payment", "Early Termination", "Data Privacy and Security", "Liability", "General Terms",
]


class RealContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.records = {}
        for name in CONTRACTS:
            data = (read_contracts.DOCS_DIR / name).read_bytes()
            cls.records[name] = chunk_contracts.chunk_file(name, data)

    def each(self):
        for name, records in self.records.items():
            with self.subTest(contract=name):
                yield name, records, {r["section_number"]: r for r in records}

    def test_one_chunk_per_section_0_to_9(self):
        for name, records, _ in self.each():
            self.assertEqual([r["section_number"] for r in records], list(range(10)))
            self.assertEqual([r["section_title"] for r in records], TITLES)
            slug = CONTRACTS[name][0].lower()
            self.assertEqual([r["_id"] for r in records], [f"{slug}-s{n:02d}" for n in range(10)])

    def test_ids_are_unique_across_contracts(self):
        ids = [r["_id"] for records in self.records.values() for r in records]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertIn("nimbus-s06", ids)

    def test_ids_are_deterministic(self):
        name = "Vertex_Mobile_Acme_Agreement.pdf"
        again = chunk_contracts.chunk_file(name, (read_contracts.DOCS_DIR / name).read_bytes())
        self.assertEqual([r["_id"] for r in again], [r["_id"] for r in self.records[name]])

    def test_every_chunk_has_exactly_the_schema_fields(self):
        for _, records, _ in self.each():
            for r in records:
                self.assertEqual(set(r), SCHEMA)
                self.assertIsInstance(r["section_number"], int)
                self.assertIsInstance(r["page_start"], int)

    def test_text_is_the_section_without_the_context_line(self):
        for _, records, _ in self.each():
            for r in records:
                context, body = r["chunk_text"].split("\n", 1)
                self.assertEqual(r["text"], body)
                self.assertNotIn(" – Section", r["text"])
            self.assertTrue(records[6]["text"].startswith("6. Early Termination\n6.1 Early termination fee"))

    def test_signatures_section_is_skipped(self):
        for _, records, _ in self.each():
            text = "\n".join(r["chunk_text"] for r in records)
            self.assertNotIn("10. Signatures", text)
            self.assertNotIn("Signature: ____", text)

    def test_section_5_crosses_the_page_break(self):
        for _, _, by_section in self.each():
            s5 = by_section[5]
            self.assertEqual((s5["page_start"], s5["page_end"]), (1, 2))
            for clause in ("5.1 Invoices", "5.2 Late payment", "5.3 Disputes"):
                self.assertIn(clause, s5["chunk_text"])

    def test_pages_are_recorded(self):
        for _, _, by_section in self.each():
            for n in range(0, 5):
                self.assertEqual((by_section[n]["page_start"], by_section[n]["page_end"]), (1, 1))
            for n in range(6, 10):
                self.assertEqual((by_section[n]["page_start"], by_section[n]["page_end"]), (2, 2))

    def test_sub_clauses_stay_in_their_section(self):
        for _, records, by_section in self.each():
            self.assertIn("6.1 Early termination fee", by_section[6]["chunk_text"])
            self.assertIn("6.2 Termination for cause", by_section[6]["chunk_text"])
            for r in records:  # every "N.x" clause sits in section N
                for line in r["chunk_text"].splitlines()[1:]:
                    head = line.split(" ", 1)[0]
                    if head.count(".") == 1 and head.replace(".", "").isdigit() and not head.endswith("."):
                        self.assertEqual(int(head.split(".")[0]), r["section_number"], line)

    def test_no_page_boilerplate_in_any_chunk(self):
        for _, records, _ in self.each():
            for r in records:
                self.assertNotIn("Fictional sample contract", r["chunk_text"])
                self.assertNotIn("| Page", r["chunk_text"].replace("  ", " "))

    def test_context_line_and_metadata(self):
        for name, records, _ in self.each():
            carrier, full_name, agreement = CONTRACTS[name]
            for r in records:
                first = r["chunk_text"].splitlines()[0]
                self.assertEqual(first, f"{full_name} – Section {r['section_number']}. {r['section_title']}")
                self.assertEqual((r["carrier"], r["agreement_no"], r["file"]), (carrier, agreement, name))
                self.assertEqual(r["effective_date"], "2027-01-01")

    def test_parties_chunk_has_opening_paragraph(self):
        for name, _, by_section in self.each():
            text = by_section[0]["chunk_text"]
            self.assertIn("made between", text)
            self.assertIn("Acme Corporation", text)
            self.assertIn(CONTRACTS[name][2], text)

    def test_pricing_table_rows_stay_in_section_2(self):
        for _, records, by_section in self.each():
            text = by_section[2]["chunk_text"]
            for label in ("Rate plan:", "Number of lines:", "Price per line:", "Data:", "International:"):
                self.assertIn(label, text)
            others = "\n".join(r["chunk_text"] for r in records if r["section_number"] != 2)
            self.assertNotIn("Number of lines:", others)

    def test_wrapped_table_value_is_rejoined(self):
        text = self.records["Nimbus_Wireless_Acme_Agreement.pdf"][2]["chunk_text"]
        self.assertIn("Nimbus may raise rates by up to 5% once per year with 30 days' written notice.", text)

    def test_sections_fit_comfortably_in_the_embedding_model(self):
        for _, records, _ in self.each():
            self.assertLess(max(len(r["chunk_text"]) for r in records), 4000)


class HeaderRuleTests(unittest.TestCase):
    def lines(self, *texts):
        return [read_contracts.Line(1, t) for t in texts]

    def test_only_sequential_top_level_headers_split(self):
        lines = self.lines(
            "Intro text.",
            "1. Term",
            "1.1 Initial term. 24 months.",
            "3. Not next in sequence",       # out of order: body text, not a header
            "2. Pricing",
            "2.1 Price. $45.",
            "5. lowercase title is ignored",  # wrong number and lowercase
            "3. Devices",
        )
        self.assertEqual([(n, t) for _, n, t in chunk_contracts.find_headers(lines)], [(1, "Term"), (2, "Pricing"), (3, "Devices")])

    def test_fewer_than_three_headers_is_not_sectioned(self):
        self.assertEqual(chunk_contracts.split_sections(self.lines("1. Only", "text", "2. Two")), [])

    def test_tidy_table_rows_and_continuations(self):
        lines = self.lines(
            " Rate plan                     Basic",
            " Price changes                 Fixed for 12 months, then",
            "                               up to 5% per year.",
            " 2.1 Adding lines. Allowed.",
        )
        self.assertEqual(
            clean_contracts.tidy_tables(lines),
            "Rate plan: Basic\nPrice changes: Fixed for 12 months, then up to 5% per year.\n2.1 Adding lines. Allowed.",
        )

    def test_details_parsing(self):
        details = chunk_contracts.contract_details(
            'Agreement No. AB-1 · Effective Date: March 3, 2027\nmade between Foo Mobile, LLC, 9 Main St ("Foo"), and Acme'
        )
        self.assertEqual(
            details,
            {"carrier_name": "Foo Mobile", "carrier": "Foo", "agreement_no": "AB-1", "effective_date": "2027-03-03"},
        )
        self.assertEqual(chunk_contracts.carrier_from_filename("Vertex_Mobile_Acme_Agreement.pdf"), "Vertex Mobile")

    def test_chunk_id(self):
        self.assertEqual(chunk_contracts.chunk_id("Nimbus", 6), "nimbus-s06")
        self.assertEqual(chunk_contracts.chunk_id("Blue Sky", 10), "blue-sky-s10")


class IntegrationTests(unittest.TestCase):
    def test_pdf_without_sections_uses_fixed_chunks(self):
        records = chunk_contracts.chunk_file("report.pdf", make_pdf(["Revenue grew.", "Costs fell."]))
        self.assertEqual([r["page"] for r in records], [1, 2])
        self.assertNotIn("section_number", records[0])
        self.assertEqual(records[0]["file"], "report.pdf")

    def test_speech_still_uses_500_character_chunks(self):
        path = read_contracts.DOCS_DIR / "sotu_address_obama.txt"
        records = chunk_contracts.chunk_file(path.name, path.read_bytes())
        self.assertEqual(len(records), 122)
        self.assertEqual((records[0]["_id"], records[0]["file"]), (f"{path.name}#1", path.name))

    def test_search_returns_section_citation(self):
        kb = vector_store.Store(FakeIndex())
        name = "Nimbus_Wireless_Acme_Agreement.pdf"
        self.assertEqual(ingest_file(kb, name, (read_contracts.DOCS_DIR / name).read_bytes()), 10)
        top = kb.search("Early Termination fee per line", k=1)[0]
        self.assertEqual(
            (top.id, top.file, top.carrier, top.section_number, top.section_title, top.effective_date),
            ("nimbus-s06", name, "Nimbus", 6, "Early Termination", "2027-01-01"),
        )
        self.assertEqual(
            ask_contracts.describe_source(top), "Nimbus, Agreement NW-BSA-2027-0418, Section 6. Early Termination, page 2"
        )

    def test_citation_for_section_across_pages(self):
        m = vector_store.Match(id="nimbus-s05", score=1.0, text="", file="x.pdf", carrier="Nimbus",
                        agreement_no="NW-1", section_number=5, section_title="Billing and Payment",
                        page_start=1, page_end=2)
        self.assertEqual(ask_contracts.describe_source(m), "Nimbus, Agreement NW-1, Section 5. Billing and Payment, pages 1–2")


class StoreWithContractIdsTests(unittest.TestCase):
    """Listing, re-uploading and deleting when IDs ('nimbus-s06') don't contain the file name."""

    def setUp(self):
        self.index = FakeIndex()
        self.kb = vector_store.Store(self.index)
        self.nimbus = "Nimbus_Wireless_Acme_Agreement.pdf"
        ingest_file(self.kb, self.nimbus, (read_contracts.DOCS_DIR / self.nimbus).read_bytes())
        ingest_file(self.kb, "notes.txt", b"Some notes about the contracts.")

    def test_list_groups_contract_chunks_by_file(self):
        self.assertEqual(self.kb.list_sources(), {self.nimbus: 10, "notes.txt": 1})

    def test_file_ids_find_contract_chunks_by_file_field(self):
        self.assertEqual(self.kb.file_ids(self.nimbus), [f"nimbus-s{n:02d}" for n in range(10)])
        self.assertEqual(self.kb.file_ids("notes.txt"), ["notes.txt#1"])

    def test_file_lookup_does_not_use_filtered_fetch(self):
        # A filtered fetch returned no documents on the live index; only fetch-by-ID is used.
        with mock.patch.object(self.index.documents, "fetch", wraps=self.index.documents.fetch) as fetch:
            self.kb.file_ids(self.nimbus)
        self.assertTrue(fetch.called)
        self.assertTrue(all(call.kwargs.get("filter") is None for call in fetch.call_args_list))

    def test_delete_removes_only_that_file(self):
        remove_file(self.kb, self.nimbus)
        self.assertEqual(self.kb.list_sources(), {"notes.txt": 1})

    def test_reupload_keeps_ids_and_deletes_nothing(self):
        ingest_file(self.kb, self.nimbus, (read_contracts.DOCS_DIR / self.nimbus).read_bytes())
        self.assertEqual(self.index.documents.deleted_ids, [])
        self.assertEqual(self.kb.list_sources()[self.nimbus], 10)

    def test_reupload_replaces_old_format_chunks(self):
        # chunks stored before this schema: '<file>#<n>' IDs with a 'source' field
        legacy = FakeIndex()
        kb = vector_store.Store(legacy)
        legacy.documents.upsert(vector_store.NAMESPACE, [
            {"_id": f"{self.nimbus}#{n}", "chunk_text": f"old section {n}", "source": self.nimbus} for n in range(10)
        ])
        ingest_file(kb, self.nimbus, (read_contracts.DOCS_DIR / self.nimbus).read_bytes())
        self.assertEqual(sorted(legacy.documents.docs), [f"nimbus-s{n:02d}" for n in range(10)])
        self.assertEqual(kb.list_sources(), {self.nimbus: 10})

    def test_delete_handles_old_format_chunks(self):
        legacy = FakeIndex()
        legacy.documents.upsert(vector_store.NAMESPACE, [{"_id": "old.pdf#1", "chunk_text": "x", "source": "old.pdf"}])
        remove_file(vector_store.Store(legacy), "old.pdf")
        self.assertEqual(legacy.documents.docs, {})


if __name__ == "__main__":
    unittest.main()
