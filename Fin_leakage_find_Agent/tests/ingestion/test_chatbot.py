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
        ingest_file(self.kb, "speech.txt", b"Jobs must be our number one focus in 2010.")
        self.llm = mock.Mock()
        self.llm.invoke.return_value = SimpleNamespace(content="Jobs come first [1].")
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
        self.assertTrue(any("speech.txt" in m.value for m in at.sidebar.markdown))

    def test_question_gets_answer_with_sources(self):
        at = AppTest.from_file(APP).run()
        at.chat_input[0].set_value("What is the number one focus?").run()
        self.assertFalse(at.exception)
        self.assertEqual(at.session_state.messages[-1]["content"], "Jobs come first [1].")
        self.assertEqual(at.session_state.messages[-1]["sources"][0]["where"], "speech.txt, chunk 1")
        self.assertIn("Jobs come first [1].", [m.value for m in at.markdown])

    def test_delete_button_removes_file(self):
        at = AppTest.from_file(APP).run()
        at.sidebar.button(key="delete-speech.txt").click().run()
        self.assertEqual(self.kb.list_sources(), {})


if __name__ == "__main__":
    unittest.main()
