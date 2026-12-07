"""Tests for rag.py and cli.py with a fake Pinecone index and a mock chat model."""

import io
import unittest
from contextlib import redirect_stderr, redirect_stdout
from types import SimpleNamespace
from unittest import mock

import cli
import rag
import store
from fakes import FakeIndex


def make_store():
    kb = store.Store(FakeIndex())
    kb.add_file("speech.txt", b"Jobs must be our number one focus in 2010.\nWe will double our exports over five years.")
    return kb


def mock_llm(text="Jobs come first [1]."):
    llm = mock.Mock()
    llm.invoke.return_value = SimpleNamespace(content=text)
    return llm


class AnswerTests(unittest.TestCase):
    def test_prompt_has_context_and_question(self):
        llm = mock_llm()
        answer = rag.answer_question(make_store(), llm, "What is the number one focus?", k=2)
        self.assertEqual(answer.text, "Jobs come first [1].")
        messages = llm.invoke.call_args.args[0]
        self.assertIn("using only the numbered context passages", messages[0].content)
        self.assertIn("[1] Jobs must be our number one focus", messages[0].content)
        self.assertEqual(messages[-1].content, "What is the number one focus?")

    def test_history_is_included_and_capped(self):
        history = []
        for i in range(5):
            history += [{"role": "user", "content": f"q{i}"}, {"role": "assistant", "content": f"a{i}"}]
        llm = mock_llm()
        rag.answer_question(make_store(), llm, "and exports?", history=history)
        middle = [m.content for m in llm.invoke.call_args.args[0][1:-1]]
        self.assertEqual(middle, ["q2", "a2", "q3", "a3", "q4", "a4"])  # last 3 turns only

    def test_no_matches_still_answers(self):
        llm = mock_llm("I could not find that in the documents.")
        answer = rag.answer_question(store.Store(FakeIndex()), llm, "anything?")
        self.assertEqual(answer.sources, [])
        self.assertIn("(no passages found)", llm.invoke.call_args.args[0][0].content)
        self.assertIn("(none", rag.format_answer(answer))

    def test_format_answer_lists_sources(self):
        answer = rag.answer_question(make_store(), mock_llm(), "number one focus", k=1)
        out = rag.format_answer(answer)
        self.assertIn("[1] speech.txt, chunk 1 (score", out)

    def test_describe_source_with_page(self):
        m = store.Match(id="r.pdf#3", score=0.5, text="t", source="r.pdf", chunk=3, page=2)
        self.assertEqual(rag.describe_source(m), "r.pdf, page 2, chunk 3")


class CliTests(unittest.TestCase):
    def run_cli(self, argv, kb, llm=None):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(store, "missing_keys", return_value=[]), \
             mock.patch.object(store, "connect", return_value=kb), \
             mock.patch.object(rag, "make_llm", return_value=llm or mock_llm()), \
             redirect_stdout(out), redirect_stderr(err):
            code = cli.main(argv)
        return code, out.getvalue(), err.getvalue()

    def test_ingest_default_docs_then_list(self):
        kb = store.Store(FakeIndex())
        code, out, _ = self.run_cli(["ingest"], kb)
        self.assertEqual(code, 0)
        self.assertIn("sotu_address_obama.txt:", out)
        code, out, _ = self.run_cli(["list"], kb)
        self.assertRegex(out, r"\d+ chunks  sotu_address_obama.txt")

    def test_ask(self):
        code, out, _ = self.run_cli(["ask", "number", "one", "focus?"], make_store())
        self.assertEqual(code, 0)
        self.assertIn("Jobs come first [1].", out)
        self.assertIn("Sources:", out)

    def test_delete(self):
        kb = make_store()
        code, out, _ = self.run_cli(["delete", "speech.txt"], kb)
        self.assertEqual(code, 0)
        self.assertEqual(kb.list_sources(), {})

    def test_missing_keys_message(self):
        with mock.patch.object(store, "missing_keys", return_value=["PINECONE_API_KEY"]), \
             self.assertRaises(SystemExit) as ctx:
            cli.main(["list"])
        self.assertIn("Missing PINECONE_API_KEY", str(ctx.exception))

    def test_list_only_needs_pinecone_key(self):
        kb = make_store()
        with mock.patch.object(store, "missing_keys", return_value=["OPENAI_API_KEY"]), \
             mock.patch.object(store, "connect", return_value=kb), redirect_stdout(io.StringIO()):
            self.assertEqual(cli.main(["list"]), 0)

    def test_rejects_bad_k(self):
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            cli.parse_args(["ask", "q", "--k", "0"])


if __name__ == "__main__":
    unittest.main()
