"""Settings read from .env: defaults, overrides and clear errors for bad values."""

import os
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

from ingestion import config
from ingestion import ask_contracts, chunk_contracts, vector_store
from ingestion.config import ConfigError


class DefaultTests(unittest.TestCase):
    def test_empty_env_gives_todays_values(self):
        s = config.read({})
        self.assertEqual(s["chat_models"], ("gpt-6.2-sol", "gpt-6.2-astra"))
        self.assertEqual(s["default_model"], "gpt-6.2-sol")
        self.assertEqual((s["top_k"], s["history_turns"]), (4, 3))
        self.assertEqual((s["chunk_size"], s["chunk_overlap"]), (500, 50))
        self.assertEqual((s["index_name"], s["namespace"]), ("rag-docs", "__default__"))
        self.assertEqual(s["items_namespace"], "contract-items")
        self.assertEqual(s["docs_dir"], (config.PROJECT_DIR.parent / "vector-database" / "docs").resolve())

    def test_blank_values_fall_back_to_defaults(self):
        self.assertEqual(config.read({"CHUNK_SIZE": "  ", "OPENAI_MODEL": ""})["chunk_size"], 500)

    def test_modules_use_the_settings(self):
        self.assertEqual(chunk_contracts.CHUNK_SIZE, 500)
        self.assertEqual(vector_store.NAMESPACE, "__default__")
        self.assertEqual(vector_store.INDEX_NAME, "rag-docs")
        self.assertEqual(ask_contracts.DEFAULT_K, 4)
        self.assertEqual(ask_contracts.CHAT_MODELS, ("gpt-6.2-sol", "gpt-6.2-astra"))

    def test_read_loads_env_file_from_the_app_folder(self):
        with mock.patch.object(config, "load_dotenv") as load:
            config.read()
        load.assert_called_once_with(config.PROJECT_DIR / ".env")


class OverrideTests(unittest.TestCase):
    def test_every_setting_can_be_overridden(self):
        s = config.read({
            "OPENAI_MODELS": " gpt-a , gpt-b ,",
            "OPENAI_MODEL": "gpt-b",
            "RAG_TOP_K": "8",
            "RAG_HISTORY_TURNS": "0",
            "CHUNK_SIZE": "800",
            "CHUNK_OVERLAP": "100",
            "PINECONE_INDEX": "my-index",
            "PINECONE_NAMESPACE": "contracts",
            "INVOICE_ITEMS_NAMESPACE": "items",
            "DOCS_DIR": "/tmp/contracts",
        })
        self.assertEqual(s["items_namespace"], "items")
        self.assertEqual(s["chat_models"], ("gpt-a", "gpt-b"))
        self.assertEqual(s["default_model"], "gpt-b")
        self.assertEqual((s["top_k"], s["history_turns"]), (8, 0))
        self.assertEqual((s["chunk_size"], s["chunk_overlap"]), (800, 100))
        self.assertEqual((s["index_name"], s["namespace"]), ("my-index", "contracts"))
        self.assertEqual(s["docs_dir"], Path("/tmp/contracts").resolve())

    def test_relative_docs_dir_is_relative_to_the_app_folder(self):
        s = config.read({"DOCS_DIR": "my-docs"})
        self.assertEqual(s["docs_dir"], (config.PROJECT_DIR / "my-docs").resolve())

    def test_zero_history_turns_sends_no_history(self):
        history = [{"role": "user", "content": "q"}, {"role": "assistant", "content": "a"}]
        with mock.patch.object(ask_contracts, "HISTORY_TURNS", 0):
            self.assertEqual(ask_contracts.history_messages(history), [])


class ErrorTests(unittest.TestCase):
    def check(self, env, message):
        with self.assertRaises(ConfigError) as caught:
            config.read(env)
        self.assertIn(message, str(caught.exception))

    def test_non_number(self):
        self.check({"CHUNK_SIZE": "big"}, "CHUNK_SIZE must be a whole number, got 'big'")

    def test_overlap_not_smaller_than_size(self):
        self.check({"CHUNK_SIZE": "100", "CHUNK_OVERLAP": "100"}, "must be smaller than CHUNK_SIZE")

    def test_top_k_out_of_range(self):
        self.check({"RAG_TOP_K": "0"}, "RAG_TOP_K must be between 1 and 10")
        self.check({"RAG_TOP_K": "11"}, "RAG_TOP_K must be between 1 and 10")

    def test_negative_values(self):
        self.check({"RAG_HISTORY_TURNS": "-1"}, "RAG_HISTORY_TURNS must be at least 0")
        self.check({"CHUNK_OVERLAP": "-5"}, "CHUNK_OVERLAP must be at least 0")

    def test_default_model_not_in_list(self):
        self.check({"OPENAI_MODEL": "gpt-x"}, "OPENAI_MODEL 'gpt-x' is not in OPENAI_MODELS")

    def test_empty_model_list(self):
        self.check({"OPENAI_MODELS": " , "}, "OPENAI_MODELS must list at least one model")


class CliErrorTests(unittest.TestCase):
    def test_cli_prints_a_plain_message_for_a_bad_setting(self):
        env = {**os.environ, "CHUNK_SIZE": "big"}
        result = subprocess.run(
            [sys.executable, "-m", "app.cli", "list"], cwd=config.PROJECT_DIR, env=env,
            capture_output=True, text=True, timeout=60,
        )
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stderr.strip(), "Bad setting in .env: CHUNK_SIZE must be a whole number, got 'big'")


if __name__ == "__main__":
    unittest.main()
