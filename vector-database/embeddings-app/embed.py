#!/usr/bin/env python3
"""Convert text into an OpenAI embedding and show it in the terminal.

Usage:
    python embed.py "The quick brown fox"          # embed one piece of text
    python embed.py                                # interactive mode
    python embed.py "hello" --model large          # use text-embedding-3-large
    python embed.py "hello" --dimensions 256       # shorter vector
    python embed.py "hello" --full                 # print every value
    python embed.py "hello" --json > vector.json   # machine-readable output

The OpenAI API key is read from OPENAI_API_KEY, which can be set in a .env
file next to this script.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import sys
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

MODELS = {
    "small": "text-embedding-3-small",  # 1536 dimensions by default, cheapest
    "large": "text-embedding-3-large",  # 3072 dimensions by default
}
DEFAULT_MODEL = "small"
PREVIEW_COUNT = 8  # values shown from each end of the vector


@dataclass
class EmbeddingResult:
    text: str
    model: str
    vector: list[float]
    tokens: int | None


def get_embedding(client, text: str, model: str, dimensions: int | None = None) -> EmbeddingResult:
    """Call the OpenAI embeddings endpoint for a single piece of text."""
    params = {"input": text, "model": model}
    if dimensions is not None:
        params["dimensions"] = dimensions
    response = client.embeddings.create(**params)
    usage = getattr(response, "usage", None)
    return EmbeddingResult(
        text=text,
        model=model,
        vector=list(response.data[0].embedding),
        tokens=getattr(usage, "total_tokens", None),
    )


def vector_stats(vector: list[float]) -> dict[str, float]:
    """Simple summary numbers that make a vector easier to read."""
    return {
        "min": min(vector),
        "max": max(vector),
        "mean": sum(vector) / len(vector),
        "norm": math.sqrt(sum(v * v for v in vector)),
    }


def format_values(values: list[float], per_line: int = 4) -> list[str]:
    cells = [f"{v: .6f}" for v in values]
    return ["  " + "  ".join(cells[i:i + per_line]) for i in range(0, len(cells), per_line)]


def format_result(result: EmbeddingResult, full: bool = False) -> str:
    vector = result.vector
    stats = vector_stats(vector)
    shown_text = result.text if len(result.text) <= 70 else result.text[:67] + "..."
    lines = [
        f"Text:       {shown_text!r}",
        f"Model:      {result.model}",
        f"Dimensions: {len(vector)}",
    ]
    if result.tokens is not None:
        lines.append(f"Tokens:     {result.tokens}")
    lines += [
        f"Min / max:  {stats['min']:.6f} / {stats['max']:.6f}",
        f"Mean:       {stats['mean']:.6f}",
        f"Length:     {stats['norm']:.6f}  (OpenAI vectors are normalized to ~1.0)",
        "",
    ]
    if full or len(vector) <= PREVIEW_COUNT * 2:
        lines.append(f"Vector ({len(vector)} values):")
        lines += format_values(vector)
    else:
        hidden = len(vector) - PREVIEW_COUNT * 2
        lines.append(f"Vector (first and last {PREVIEW_COUNT} values; use --full to see all):")
        lines += format_values(vector[:PREVIEW_COUNT])
        lines.append(f"  ... {hidden} more values ...")
        lines += format_values(vector[-PREVIEW_COUNT:])
    return "\n".join(lines)


def format_json(result: EmbeddingResult) -> str:
    return json.dumps(
        {
            "text": result.text,
            "model": result.model,
            "dimensions": len(result.vector),
            "tokens": result.tokens,
            "embedding": result.vector,
        }
    )


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Convert text into an OpenAI embedding.")
    parser.add_argument("text", nargs="*", help="text to embed (omit for interactive mode)")
    parser.add_argument(
        "--model",
        choices=sorted(MODELS),
        default=DEFAULT_MODEL,
        help=f"embedding model (default: {DEFAULT_MODEL} = {MODELS[DEFAULT_MODEL]})",
    )
    parser.add_argument(
        "--dimensions",
        type=int,
        help="shorten the vector to this many values (e.g. 256, 512)",
    )
    parser.add_argument("--full", action="store_true", help="print every value of the vector")
    parser.add_argument("--json", action="store_true", help="print the result as JSON")
    args = parser.parse_args(argv)
    if args.dimensions is not None and args.dimensions < 1:
        parser.error("--dimensions must be a positive number")
    return args


def make_client():
    load_dotenv(Path(__file__).resolve().parent / ".env")
    if not os.environ.get("OPENAI_API_KEY"):
        raise SystemExit(
            "OPENAI_API_KEY is not set.\n"
            "Copy .env.example to .env and put your key in it, or run:\n"
            "  export OPENAI_API_KEY=sk-..."
        )
    from openai import OpenAI

    return OpenAI()


def embed_and_print(client, text: str, args: argparse.Namespace) -> bool:
    """Embed one text and print it. Returns False if the API call failed."""
    import openai

    try:
        result = get_embedding(client, text, MODELS[args.model], args.dimensions)
    except openai.OpenAIError as error:
        print(f"Error from OpenAI: {error}", file=sys.stderr)
        return False
    print(format_json(result) if args.json else format_result(result, full=args.full))
    return True


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    client = make_client()

    text = " ".join(args.text).strip()
    if text:
        return 0 if embed_and_print(client, text, args) else 1

    print(f"Interactive mode ({MODELS[args.model]}). Enter text to embed; empty line or Ctrl+D to quit.")
    while True:
        try:
            text = input("\ntext> ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return 0
        if not text:
            return 0
        embed_and_print(client, text, args)


if __name__ == "__main__":
    sys.exit(main())
