"""Tests for ask_contracts.py and app/cli.py with a fake Pinecone index and a mock chat model."""

import io
import unittest
from contextlib import redirect_stderr, redirect_stdout
from types import SimpleNamespace
from unittest import mock

from ingestion import config
from app import cli
from ingestion import ask_contracts, vector_store
from ingestion.ingest_contracts import ingest_file
from tests.fakes import FakeIndex


def make_store():
    kb = vector_store.Store(FakeIndex())
    ingest_file(kb, "payment_terms.txt", b"Invoices are due within 30 days of the invoice date.\nDisputes must be raised in writing within 60 days.")
    return kb


def mock_llm(text="Payment is due in 30 days [1]."):
    llm = mock.Mock()
    llm.invoke.return_value = SimpleNamespace(content=text)
    return llm


class AnswerTests(unittest.TestCase):
    def test_prompt_has_context_and_question(self):
        llm = mock_llm()
        answer = ask_contracts.answer_question(make_store(), llm, "When are invoices due?", k=2)
        self.assertEqual(answer.text, "Payment is due in 30 days [1].")
        messages = llm.invoke.call_args.args[0]
        self.assertIn("using only the numbered context passages", messages[0].content)
        self.assertIn("[1] Invoices are due within 30 days", messages[0].content)
        self.assertEqual(messages[-1].content, "When are invoices due?")

    def test_history_is_included_and_capped(self):
        history = []
        for i in range(5):
            history += [{"role": "user", "content": f"q{i}"}, {"role": "assistant", "content": f"a{i}"}]
        llm = mock_llm()
        ask_contracts.answer_question(make_store(), llm, "and disputes?", history=history)
        middle = [m.content for m in llm.invoke.call_args.args[0][1:-1]]
        self.assertEqual(middle, ["q2", "a2", "q3", "a3", "q4", "a4"])  # last 3 turns only

    def test_history_records_carrier_and_sources(self):
        history = [
            {"role": "user", "content": "dispute resolution?", "carrier": "Vertex"},
            {"role": "assistant", "content": "King County courts [2].",
             "sources": [{"where": "Vertex, Section 5. Billing"}, {"where": "Vertex, Section 9. General Terms"}]},
        ]
        messages = ask_contracts.history_messages(history)
        self.assertEqual(messages[0].content, "[Searched only the Vertex contract] dispute resolution?")
        self.assertEqual(
            messages[1].content,
            "King County courts [2].\n\nSources for this answer:\n"
            "[1] Vertex, Section 5. Billing\n[2] Vertex, Section 9. General Terms",
        )

    def test_history_without_carrier_or_sources_is_unchanged(self):
        history = [
            {"role": "user", "content": "q", "carrier": None},
            {"role": "assistant", "content": "Not found.", "sources": []},
        ]
        self.assertEqual([m.content for m in ask_contracts.history_messages(history)], ["q", "Not found."])

    def test_prompt_says_old_citations_are_not_new_passages(self):
        llm = mock_llm()
        ask_contracts.answer_question(make_store(), llm, "q")
        self.assertIn("Citation numbers in earlier answers refer to the sources listed under that answer",
                      llm.invoke.call_args.args[0][0].content)

    def test_history_turns_records_question_answer_carrier_and_sources(self):
        answer = ask_contracts.answer_question(make_store(), mock_llm(), "When are invoices due?", k=1)
        user, assistant = ask_contracts.history_turns(answer, "Nimbus")
        self.assertEqual(user, {"role": "user", "content": "When are invoices due?", "carrier": "Nimbus"})
        self.assertEqual(assistant["content"], "Payment is due in 30 days [1].")
        self.assertEqual(assistant["sources"], [{"where": "payment_terms.txt, chunk 1"}])

    def test_no_matches_still_answers(self):
        llm = mock_llm("I could not find that in the documents.")
        answer = ask_contracts.answer_question(vector_store.Store(FakeIndex()), llm, "anything?")
        self.assertEqual(answer.sources, [])
        self.assertIn("(no passages found)", llm.invoke.call_args.args[0][0].content)
        self.assertIn("(none", ask_contracts.format_answer(answer))

    def test_format_answer_lists_sources(self):
        answer = ask_contracts.answer_question(make_store(), mock_llm(), "when are invoices due", k=1)
        out = ask_contracts.format_answer(answer)
        self.assertIn("[1] payment_terms.txt, chunk 1 (score", out)

    def test_describe_source_with_page(self):
        m = vector_store.Match(id="r.pdf#3", score=0.5, text="t", file="r.pdf", chunk=3, page=2)
        self.assertEqual(ask_contracts.describe_source(m), "r.pdf, page 2, chunk 3")


class CliTests(unittest.TestCase):
    def run_cli(self, argv, kb, llm=None):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(config, "missing_keys", return_value=[]), \
             mock.patch.object(vector_store, "connect", return_value=kb), \
             mock.patch.object(ask_contracts, "make_llm", return_value=llm or mock_llm()), \
             redirect_stdout(out), redirect_stderr(err):
            code = cli.main(argv)
        return code, out.getvalue(), err.getvalue()

    def test_ingest_default_docs_then_list(self):
        kb = vector_store.Store(FakeIndex())
        code, out, _ = self.run_cli(["ingest"], kb)
        self.assertEqual(code, 0)
        self.assertIn("Nimbus_Wireless_Acme_Agreement.pdf:", out)
        code, out, _ = self.run_cli(["list"], kb)
        self.assertRegex(out, r"10 chunks  Nimbus_Wireless_Acme_Agreement.pdf")

    def test_ask(self):
        code, out, _ = self.run_cli(["ask", "when", "are", "invoices", "due?"], make_store())
        self.assertEqual(code, 0)
        self.assertIn("Payment is due in 30 days [1].", out)
        self.assertIn("Sources:", out)

    def test_delete(self):
        kb = make_store()
        code, out, _ = self.run_cli(["delete", "payment_terms.txt"], kb)
        self.assertEqual(code, 0)
        self.assertEqual(kb.list_sources(), {})

    def test_missing_keys_message(self):
        with mock.patch.object(config, "missing_keys", return_value=["PINECONE_API_KEY"]), \
             self.assertRaises(SystemExit) as ctx:
            cli.main(["list"])
        self.assertIn("Missing PINECONE_API_KEY", str(ctx.exception))

    def test_list_only_needs_pinecone_key(self):
        kb = make_store()
        with mock.patch.object(config, "missing_keys", return_value=["OPENAI_API_KEY"]), \
             mock.patch.object(vector_store, "connect", return_value=kb), redirect_stdout(io.StringIO()):
            self.assertEqual(cli.main(["list"]), 0)

    def test_rejects_bad_k(self):
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            cli.parse_args(["ask", "q", "--k", "0"])


if __name__ == "__main__":
    unittest.main()
