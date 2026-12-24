"""Smoke tests for the Streamlit chatbot using Streamlit's AppTest, with fakes (no network)."""

import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import streamlit as st
from streamlit.testing.v1 import AppTest

from ingestion import config
from ingestion import ask_contracts, vector_store
from ingestion.ingest_contracts import ingest_file
from tests.fakes import FakeIndex

APP = str(Path(__file__).resolve().parents[2] / "app" / "streamlit_app.py")


class ChatbotTests(unittest.TestCase):
    def setUp(self):
        st.cache_resource.clear()
        self.kb = vector_store.Store(FakeIndex())
        ingest_file(self.kb, "payment_terms.txt", b"Invoices are due within 30 days of the invoice date.")
        self.llm = mock.Mock()
        self.llm.invoke.return_value = SimpleNamespace(content="Payment is due in 30 days [1].")
        patches = [
            mock.patch.object(config, "missing_keys", return_value=[]),
            mock.patch.object(vector_store, "connect", return_value=self.kb),
            mock.patch.object(ask_contracts, "make_llm", return_value=self.llm),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def test_shows_setup_message_without_keys(self):
        with mock.patch.object(config, "missing_keys", return_value=["PINECONE_API_KEY"]):
            at = AppTest.from_file(APP).run()
        self.assertIn("Missing PINECONE_API_KEY", at.error[0].value)

    def test_lists_indexed_files(self):
        at = AppTest.from_file(APP).run()
        self.assertFalse(at.exception)
        self.assertTrue(any("payment_terms.txt" in m.value for m in at.sidebar.markdown))

    def test_question_gets_answer_with_sources(self):
        at = AppTest.from_file(APP).run()
        at.chat_input[0].set_value("When are invoices due?").run()
        self.assertFalse(at.exception)
        self.assertEqual(at.session_state.messages[-1]["content"], "Payment is due in 30 days [1].")
        self.assertEqual(at.session_state.messages[-1]["sources"][0]["where"], "payment_terms.txt, chunk 1")
        self.assertIn("Payment is due in 30 days [1].", [m.value for m in at.markdown])

    def test_delete_button_removes_file(self):
        at = AppTest.from_file(APP).run()
        at.sidebar.button(key="delete-payment_terms.txt").click().run()
        self.assertEqual(self.kb.list_sources(), {})


if __name__ == "__main__":
    unittest.main()
