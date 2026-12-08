"""Tests for embed.py. They use a fake OpenAI client, so no API key or network is needed.

Run with:  python -m unittest -v
"""

import io
import json
import math
import os
import unittest
from contextlib import redirect_stderr, redirect_stdout
from types import SimpleNamespace
from unittest import mock

import openai

import embed


class FakeEmbeddings:
    def __init__(self, vector, tokens=5, error=None):
        self.vector = vector
        self.tokens = tokens
        self.error = error
        self.calls = []

    def create(self, **params):
        self.calls.append(params)
        if self.error:
            raise self.error
        return SimpleNamespace(
            data=[SimpleNamespace(embedding=self.vector)],
            usage=SimpleNamespace(total_tokens=self.tokens),
        )


def fake_client(vector, **kwargs):
    return SimpleNamespace(embeddings=FakeEmbeddings(vector, **kwargs))


class GetEmbeddingTests(unittest.TestCase):
    def test_sends_text_and_model(self):
        client = fake_client([0.1, 0.2])
        result = embed.get_embedding(client, "hello", "text-embedding-3-small")
        self.assertEqual(client.embeddings.calls, [{"input": "hello", "model": "text-embedding-3-small"}])
        self.assertEqual(result.vector, [0.1, 0.2])
        self.assertEqual(result.tokens, 5)

    def test_passes_dimensions_only_when_given(self):
        client = fake_client([0.1])
        embed.get_embedding(client, "hi", "text-embedding-3-large", dimensions=256)
        self.assertEqual(client.embeddings.calls[0]["dimensions"], 256)


class FormattingTests(unittest.TestCase):
    def test_stats(self):
        stats = embed.vector_stats([3.0, -4.0])
        self.assertEqual(stats["min"], -4.0)
        self.assertEqual(stats["max"], 3.0)
        self.assertEqual(stats["mean"], -0.5)
        self.assertTrue(math.isclose(stats["norm"], 5.0))

    def test_long_vector_is_previewed(self):
        vector = [i / 1000 for i in range(1536)]
        out = embed.format_result(embed.EmbeddingResult("hi", "m", vector, 1))
        self.assertIn("Dimensions: 1536", out)
        self.assertIn("1520 more values", out)
        self.assertNotIn("0.700000", out)  # a middle value stays hidden

    def test_full_shows_every_value(self):
        vector = [i / 1000 for i in range(100)]
        out = embed.format_result(embed.EmbeddingResult("hi", "m", vector, 1), full=True)
        self.assertNotIn("more values", out)
        self.assertIn("0.050000", out)

    def test_long_text_is_shortened(self):
        out = embed.format_result(embed.EmbeddingResult("x" * 200, "m", [1.0], None))
        self.assertIn("...", out.splitlines()[0])
        self.assertNotIn("Tokens:", out)

    def test_json_output(self):
        data = json.loads(embed.format_json(embed.EmbeddingResult("hi", "m", [0.5, 0.25], 2)))
        self.assertEqual(data, {"text": "hi", "model": "m", "dimensions": 2, "tokens": 2, "embedding": [0.5, 0.25]})


class CliTests(unittest.TestCase):
    def run_main(self, argv, client, stdin=""):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(embed, "make_client", return_value=client), \
             mock.patch("sys.stdin", io.StringIO(stdin)), \
             redirect_stdout(out), redirect_stderr(err):
            code = embed.main(argv)
        return code, out.getvalue(), err.getvalue()

    def test_text_argument(self):
        client = fake_client([0.6, 0.8])
        code, out, _ = self.run_main(["hello", "world"], client)
        self.assertEqual(code, 0)
        self.assertEqual(client.embeddings.calls[0]["input"], "hello world")
        self.assertIn("Model:      text-embedding-3-small", out)
        self.assertIn("Length:     1.000000", out)

    def test_large_model_flag(self):
        client = fake_client([1.0])
        self.run_main(["hi", "--model", "large"], client)
        self.assertEqual(client.embeddings.calls[0]["model"], "text-embedding-3-large")

    def test_interactive_mode(self):
        client = fake_client([1.0])
        code, out, _ = self.run_main([], client, stdin="first\nsecond\n\n")
        self.assertEqual(code, 0)
        self.assertEqual([c["input"] for c in client.embeddings.calls], ["first", "second"])
        self.assertIn("Interactive mode", out)

    def test_api_error_is_reported(self):
        client = fake_client([1.0], error=openai.OpenAIError("bad key"))
        code, _, err = self.run_main(["hi"], client)
        self.assertEqual(code, 1)
        self.assertIn("Error from OpenAI: bad key", err)

    def test_rejects_non_positive_dimensions(self):
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            embed.parse_args(["hi", "--dimensions", "0"])

    def test_missing_api_key(self):
        with mock.patch.dict(os.environ, {}, clear=True), \
             mock.patch.object(embed, "load_dotenv"), \
             self.assertRaises(SystemExit) as ctx:
            embed.make_client()
        self.assertIn("OPENAI_API_KEY is not set", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
