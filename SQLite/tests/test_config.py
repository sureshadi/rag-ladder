"""Settings read from SQLite/.env: defaults, overrides and clear errors for bad values."""

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import claims_sql
import config
from config import ConfigError

HERE = Path(__file__).resolve().parent.parent


class DefaultTests(unittest.TestCase):
    def test_empty_env_gives_the_previous_values(self):
        s = config.read({})
        self.assertEqual(s["chat_models"], ("gpt-6.2-sol", "gpt-6.2-astra"))
        self.assertEqual(s["default_model"], "gpt-6.2-sol")
        self.assertEqual((s["history_turns"], s["max_rows"], s["summary_rows"]), (3, 200, 50))
        self.assertEqual(s["timeout_s"], 5.0)
        self.assertEqual(s["claims_db"], (HERE / "claims.db").resolve())

    def test_blank_values_fall_back_to_defaults(self):
        self.assertEqual(config.read({"SQL_MAX_ROWS": "  ", "OPENAI_MODEL": ""})["max_rows"], 200)

    def test_claims_sql_uses_the_settings(self):
        self.assertEqual(claims_sql.CHAT_MODELS, ("gpt-6.2-sol", "gpt-6.2-astra"))
        self.assertEqual((claims_sql.MAX_ROWS, claims_sql.SUMMARY_ROWS, claims_sql.HISTORY_TURNS), (200, 50, 3))
        self.assertEqual(claims_sql.TIMEOUT_S, 5.0)
        self.assertEqual(claims_sql.DB_PATH, (HERE / "claims.db").resolve())

    def test_personal_columns_are_not_a_setting(self):
        self.assertNotIn("PERSONAL_COLUMNS", config.DEFAULTS)
        self.assertEqual(len(claims_sql.PERSONAL_COLUMNS), 4)


class OverrideTests(unittest.TestCase):
    def test_every_setting_can_be_overridden(self):
        s = config.read({
            "OPENAI_MODELS": " gpt-a , gpt-b ,", "OPENAI_MODEL": "gpt-b", "SQL_HISTORY_TURNS": "0",
            "SQL_MAX_ROWS": "500", "SQL_SUMMARY_ROWS": "20", "SQL_TIMEOUT_S": "2.5",
            "CLAIMS_DB": "/tmp/other.db",
        })
        self.assertEqual((s["chat_models"], s["default_model"]), (("gpt-a", "gpt-b"), "gpt-b"))
        self.assertEqual((s["history_turns"], s["max_rows"], s["summary_rows"]), (0, 500, 20))
        self.assertEqual(s["timeout_s"], 2.5)
        self.assertEqual(s["claims_db"], Path("/tmp/other.db").resolve())

    def test_relative_claims_db_is_relative_to_the_sqlite_folder(self):
        self.assertEqual(config.claims_db({"CLAIMS_DB": "dbs/claims.db"}), (HERE / "dbs/claims.db").resolve())

    def test_zero_history_turns_sends_no_history(self):
        with mock.patch.object(claims_sql, "HISTORY_TURNS", 0):
            self.assertEqual(claims_sql.history_messages([{"question": "q", "sql": "SELECT 1"}]), [])


class ErrorTests(unittest.TestCase):
    def check(self, env, message):
        with self.assertRaises(ConfigError) as caught:
            config.read(env)
        self.assertIn(message, str(caught.exception))

    def test_bad_numbers(self):
        self.check({"SQL_MAX_ROWS": "lots"}, "SQL_MAX_ROWS must be a whole number, got 'lots'")
        self.check({"SQL_TIMEOUT_S": "soon"}, "SQL_TIMEOUT_S must be a number, got 'soon'")
        self.check({"SQL_MAX_ROWS": "0"}, "SQL_MAX_ROWS must be at least 1")
        self.check({"SQL_HISTORY_TURNS": "-1"}, "SQL_HISTORY_TURNS must be at least 0")
        self.check({"SQL_TIMEOUT_S": "0"}, "SQL_TIMEOUT_S must be at least 0.1")

    def test_summary_rows_not_more_than_max_rows(self):
        self.check({"SQL_MAX_ROWS": "10", "SQL_SUMMARY_ROWS": "20"}, "cannot be more than SQL_MAX_ROWS")

    def test_models(self):
        self.check({"OPENAI_MODEL": "gpt-x"}, "OPENAI_MODEL 'gpt-x' is not in OPENAI_MODELS")
        self.check({"OPENAI_MODELS": " , "}, "OPENAI_MODELS must list at least one model")


class EnvFileTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.env = Path(self.tmp.name) / ".env"
        self.env.write_text('# comment\nexport CLAIMS_DB="from-file.db"\nSQL_MAX_ROWS=10\n')

    def tearDown(self):
        self.tmp.cleanup()

    def test_reader_works_without_python_dotenv(self):
        with mock.patch.dict(os.environ, {}, clear=True), mock.patch.dict(sys.modules, {"dotenv": None}):
            config.load_env(self.env)
            self.assertEqual((os.environ["CLAIMS_DB"], os.environ["SQL_MAX_ROWS"]), ("from-file.db", "10"))

    def test_shell_variables_win_over_env_file(self):
        with mock.patch.dict(os.environ, {"SQL_MAX_ROWS": "99"}, clear=True), mock.patch.dict(sys.modules, {"dotenv": None}):
            config.load_env(self.env)
            self.assertEqual(os.environ["SQL_MAX_ROWS"], "99")


class CommandLineTests(unittest.TestCase):
    def run_script(self, args, **env):
        return subprocess.run([sys.executable, *args], cwd=HERE, env={**os.environ, **env},
                              capture_output=True, text=True, timeout=60)

    def test_loader_default_db_comes_from_claims_db(self):
        result = self.run_script(["load_claims.py", "--help"], CLAIMS_DB="/tmp/elsewhere.db")
        self.assertEqual(result.returncode, 0)
        self.assertIn("/tmp/elsewhere.db", " ".join(result.stdout.split()))

    def test_loader_runs_with_plain_python_without_dotenv(self):
        code = "import sys; sys.modules['dotenv'] = None; import load_claims; print(load_claims.config.claims_db())"
        result = self.run_script(["-c", code])
        self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__":
    unittest.main()
