"""Tests for the optional carrier filter: store, RAG, CLI and chatbot (fakes, no network)."""

import io
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import streamlit as st
from streamlit.testing.v1 import AppTest

from ingestion import config
from app import cli
from ingestion import ask_contracts, read_contracts, vector_store
from ingestion.ingest_contracts import ingest_file
from tests.fakes import FakeIndex

CONTRACT_FILES = [
    "Harborline_Wireless_Acme_Agreement.pdf",
    "Nimbus_Wireless_Acme_Agreement.pdf",
    "Quillon_Wireless_Acme_Agreement.pdf",
    "Vertex_Mobile_Acme_Agreement.pdf",
]
APP = str(Path(__file__).resolve().parents[2] / "app" / "streamlit_app.py")


def loaded_store():
    index = FakeIndex()
    kb = vector_store.Store(index)
    for name in CONTRACT_FILES:
        ingest_file(kb, name, (read_contracts.DOCS_DIR / name).read_bytes())
    ingest_file(kb, "notes.txt", b"Early termination notes, not a contract.")
    index.documents.search_filters.clear()
    return kb, index


def mock_llm():
    llm = mock.Mock()
    llm.invoke.return_value = SimpleNamespace(content="Answer [1].")
    return llm


class StoreFilterTests(unittest.TestCase):
    def setUp(self):
        self.kb, self.index = loaded_store()

    def test_no_filter_by_default(self):
        matches = self.kb.search("early termination fee", k=8)
        self.assertEqual(self.index.documents.search_filters, [None])
        self.assertGreater(len({m.carrier for m in matches}), 1)

    def test_carrier_filter_is_sent_and_respected(self):
        matches = self.kb.search("early termination fee", k=8, carrier="Nimbus")
        self.assertEqual(self.index.documents.search_filters, [{"carrier": {"$eq": "Nimbus"}}])
        self.assertTrue(matches)
        self.assertEqual({m.carrier for m in matches}, {"Nimbus"})
        self.assertTrue(all(m.id.startswith("nimbus-s") for m in matches))

    def test_filter_excludes_non_contract_documents(self):
        matches = self.kb.search("early termination notes", k=20, carrier="Vertex")
        self.assertNotIn("notes.txt", {m.file for m in matches})

    def test_list_carriers(self):
        self.assertEqual(self.kb.list_carriers(), ["Harborline", "Nimbus", "Quillon", "Vertex"])

    def test_list_carriers_empty_without_contracts(self):
        kb = vector_store.Store(FakeIndex())
        ingest_file(kb, "notes.txt", b"No contracts here.")
        self.assertEqual(kb.list_carriers(), [])


class RagFilterTests(unittest.TestCase):
    def test_answer_question_passes_carrier_through(self):
        kb, _ = loaded_store()
        answer = ask_contracts.answer_question(kb, mock_llm(), "early termination fee", k=4, carrier="Quillon")
        self.assertEqual({m.carrier for m in answer.sources}, {"Quillon"})


class CliFilterTests(unittest.TestCase):
    def run_cli(self, argv, kb):
        out, err = io.StringIO(), io.StringIO()
        llm = mock_llm()
        with mock.patch.object(config, "missing_keys", return_value=[]), \
             mock.patch.object(vector_store, "connect", return_value=kb), \
             mock.patch.object(ask_contracts, "make_llm", return_value=llm), \
             redirect_stdout(out), redirect_stderr(err):
            code = cli.main(argv)
        return code, out.getvalue(), llm

    def test_carrier_option_is_case_insensitive(self):
        kb, index = loaded_store()
        code, out, _ = self.run_cli(["ask", "--carrier", "nImBuS", "early", "termination", "fee"], kb)
        self.assertEqual(code, 0)
        self.assertIn("Searching only the Nimbus contract.", out)
        self.assertEqual(index.documents.search_filters, [{"carrier": {"$eq": "Nimbus"}}])
        self.assertNotIn("Harborline", out.split("Sources:")[1])

    def test_unknown_carrier_lists_the_valid_ones(self):
        kb, _ = loaded_store()
        with self.assertRaises(SystemExit) as ctx:
            self.run_cli(["ask", "--carrier", "Acme", "anything"], kb)
        self.assertIn("Unknown carrier 'Acme'", str(ctx.exception))
        self.assertIn("Harborline, Nimbus, Quillon, Vertex", str(ctx.exception))

    def test_interactive_follow_up_sees_carrier_and_sources(self):
        kb, _ = loaded_store()
        questions = iter(["dispute resolution", "and the late fee?", ""])
        with mock.patch("builtins.input", lambda prompt: next(questions)):
            code, _, llm = self.run_cli(["ask", "--carrier", "vertex"], kb)
        self.assertEqual(code, 0)
        history = llm.invoke.call_args_list[1].args[0][1:-1]  # second call, between system and question
        self.assertEqual(history[0].content, "[Searched only the Vertex contract] dispute resolution")
        self.assertIn("Sources for this answer:\n[1] Vertex, Agreement VM-EA-27-1093", history[1].content)

    def test_no_carrier_option_means_no_filter(self):
        kb, index = loaded_store()
        code, out, _ = self.run_cli(["ask", "early", "termination", "fee"], kb)
        self.assertEqual(code, 0)
        self.assertNotIn("Searching only", out)
        self.assertEqual(index.documents.search_filters, [None])


class ChatbotFilterTests(unittest.TestCase):
    def setUp(self):
        st.cache_resource.clear()
        self.kb, self.index = loaded_store()
        self.llm = mock_llm()
        for p in (
            mock.patch.object(config, "missing_keys", return_value=[]),
            mock.patch.object(vector_store, "connect", return_value=self.kb),
            mock.patch.object(ask_contracts, "make_llm", return_value=self.llm),
        ):
            p.start()
            self.addCleanup(p.stop)

    def test_dropdown_lists_all_documents_then_carriers(self):
        at = AppTest.from_file(APP).run()
        box = at.sidebar.selectbox(key="carrier")
        self.assertEqual(box.options, ["All documents", "Harborline", "Nimbus", "Quillon", "Vertex"])
        self.assertEqual(box.value, "All documents")
        self.assertEqual(len(at.info), 0)

    def test_selected_carrier_filters_the_search(self):
        at = AppTest.from_file(APP).run()
        at.sidebar.selectbox(key="carrier").set_value("Vertex").run()
        self.assertIn("Searching only the Vertex contract", at.info[0].value)
        at.chat_input[0].set_value("What is the early termination fee?").run()
        self.assertFalse(at.exception)
        self.assertEqual(self.index.documents.search_filters[-1], {"carrier": {"$eq": "Vertex"}})
        sources = at.session_state.messages[-1]["sources"]
        self.assertTrue(sources)
        self.assertTrue(all(s["where"].startswith("Vertex, ") for s in sources))

    def test_follow_up_after_filtered_question_sees_carrier_and_sources(self):
        at = AppTest.from_file(APP).run()
        at.sidebar.selectbox(key="carrier").set_value("Vertex").run()
        at.chat_input[0].set_value("provide me details of dispute resolution").run()
        at.sidebar.selectbox(key="carrier").set_value("All documents").run()
        at.chat_input[0].set_value("How does Nimbus handle dispute resolution compared to that?").run()
        self.assertFalse(at.exception)
        self.assertEqual(self.index.documents.search_filters[-1], None)
        history = self.llm.invoke.call_args.args[0][1:-1]
        self.assertEqual(history[0].content,
                         "[Searched only the Vertex contract] provide me details of dispute resolution")
        listed = history[1].content.split("Sources for this answer:\n")[1].splitlines()
        self.assertTrue(listed)
        self.assertTrue(all(line.startswith(f"[{i}] Vertex, ") for i, line in enumerate(listed, start=1)))

    def test_all_documents_sends_no_filter(self):
        at = AppTest.from_file(APP).run()
        at.chat_input[0].set_value("What is the early termination fee?").run()
        self.assertEqual(self.index.documents.search_filters[-1], None)


if __name__ == "__main__":
    unittest.main()
