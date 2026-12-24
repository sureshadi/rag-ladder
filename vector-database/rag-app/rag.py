#!/usr/bin/env python3
"""Ask questions about the text files in ../docs using RAG.

Pipeline: load .txt files -> split into 500-character chunks -> embed with
OpenAI -> store in a FAISS index -> for each question, retrieve the closest
chunks and have an OpenAI chat model answer from them.

Usage:
    python rag.py "When must overbilled amounts be disputed?"
    python rag.py                       # interactive mode
    python rag.py "..." --k 6           # retrieve 6 chunks instead of 4
    python rag.py "..." --model gpt-6.2-astra
    python rag.py --rebuild             # force the index to be rebuilt
    python rag.py --chunks              # show how the docs were chunked

The index is saved in ./faiss_index and rebuilt automatically when the docs
or the chunking settings change.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import warnings
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv
from langchain_core.documents import Document
from langchain_core.prompts import ChatPromptTemplate
from langchain_text_splitters import RecursiveCharacterTextSplitter

# langchain-community is being retired but is still where LangChain's FAISS
# integration lives; hide its import-time notice so the CLI output stays clean.
with warnings.catch_warnings():
    warnings.filterwarnings("ignore", message=".*langchain-community.*", category=DeprecationWarning)
    from langchain_community.document_loaders import TextLoader
    from langchain_community.vectorstores import FAISS

APP_DIR = Path(__file__).resolve().parent
DOCS_DIR = APP_DIR.parent / "docs"
INDEX_DIR = APP_DIR / "faiss_index"
MANIFEST_NAME = "manifest.json"

CHUNK_SIZE = 500
CHUNK_OVERLAP = 50
# Split on line breaks first (one paragraph per line in these docs). Only a
# paragraph longer than 500 characters falls back to sentences, then words.
SEPARATORS = ["\n", ". ", " ", ""]

EMBEDDING_MODEL = "text-embedding-3-small"
CHAT_MODEL = "gpt-6.2-sol"  # lower-cost GPT-6.2; use --model gpt-6.2-astra for the strongest
DEFAULT_K = 4

PROMPT = ChatPromptTemplate.from_messages(
    [
        (
            "system",
            "You answer questions using only the numbered context passages below, "
            "which come from the user's documents. Cite the passages you used like [1] or [2]. "
            "If the passages do not contain the answer, say you could not find it in the documents "
            "instead of guessing.\n\nContext:\n{context}",
        ),
        ("human", "{question}"),
    ]
)


# ---------- loading and chunking ----------

def load_documents(docs_dir: Path = DOCS_DIR) -> list[Document]:
    files = sorted(docs_dir.glob("*.txt"))
    if not files:
        raise SystemExit(f"No .txt files found in {docs_dir}")
    documents = []
    for path in files:
        # Text mode turns Windows \r\n line endings into \n.
        for doc in TextLoader(str(path), encoding="utf-8").load():
            doc.metadata["source"] = path.name
            documents.append(doc)
    return documents


def make_splitter() -> RecursiveCharacterTextSplitter:
    return RecursiveCharacterTextSplitter(
        chunk_size=CHUNK_SIZE,
        chunk_overlap=CHUNK_OVERLAP,
        separators=SEPARATORS,
        keep_separator="end",  # keep a sentence's ". " with that sentence
        strip_whitespace=True,
    )


def split_documents(documents: list[Document]) -> list[Document]:
    chunks = make_splitter().split_documents(documents)
    for number, chunk in enumerate(chunks, start=1):
        chunk.metadata["chunk"] = number
    return chunks


# ---------- index ----------

def build_manifest(docs_dir: Path = DOCS_DIR) -> dict:
    """Everything that, if changed, makes a saved index out of date."""
    files = {
        path.name: hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(docs_dir.glob("*.txt"))
    }
    return {
        "files": files,
        "chunk_size": CHUNK_SIZE,
        "chunk_overlap": CHUNK_OVERLAP,
        "separators": SEPARATORS,
        "embedding_model": EMBEDDING_MODEL,
    }


def index_is_current(index_dir: Path, manifest: dict) -> bool:
    manifest_path = index_dir / MANIFEST_NAME
    if not (index_dir / "index.faiss").exists() or not manifest_path.exists():
        return False
    try:
        return json.loads(manifest_path.read_text()) == manifest
    except json.JSONDecodeError:
        return False


def build_index(embeddings, docs_dir: Path = DOCS_DIR, index_dir: Path = INDEX_DIR) -> FAISS:
    chunks = split_documents(load_documents(docs_dir))
    print(f"Embedding {len(chunks)} chunks with {EMBEDDING_MODEL}...", file=sys.stderr)
    store = FAISS.from_documents(chunks, embeddings)
    store.save_local(str(index_dir))
    (index_dir / MANIFEST_NAME).write_text(json.dumps(build_manifest(docs_dir), indent=2))
    print(f"Saved FAISS index to {index_dir}", file=sys.stderr)
    return store


def load_or_build_index(
    embeddings, docs_dir: Path = DOCS_DIR, index_dir: Path = INDEX_DIR, rebuild: bool = False
) -> FAISS:
    if not rebuild and index_is_current(index_dir, build_manifest(docs_dir)):
        # The index is pickled; loading it is safe only because this app wrote it.
        return FAISS.load_local(str(index_dir), embeddings, allow_dangerous_deserialization=True)
    return build_index(embeddings, docs_dir, index_dir)


# ---------- retrieval and generation ----------

@dataclass
class Answer:
    question: str
    text: str
    sources: list[tuple[Document, float]]  # (chunk, L2 distance: lower = closer)


def format_context(results: list[tuple[Document, float]]) -> str:
    return "\n\n".join(f"[{i}] {doc.page_content}" for i, (doc, _) in enumerate(results, start=1))


def answer_question(store: FAISS, llm, question: str, k: int = DEFAULT_K) -> Answer:
    results = store.similarity_search_with_score(question, k=k)
    messages = PROMPT.format_messages(context=format_context(results), question=question)
    response = llm.invoke(messages)
    return Answer(question=question, text=str(response.content).strip(), sources=results)


def format_answer(answer: Answer) -> str:
    lines = [answer.text, "", "Sources:"]
    for i, (doc, distance) in enumerate(answer.sources, start=1):
        snippet = " ".join(doc.page_content.split())
        if len(snippet) > 110:
            snippet = snippet[:107] + "..."
        lines.append(
            f"  [{i}] {doc.metadata.get('source')} chunk {doc.metadata.get('chunk')} "
            f"(distance {distance:.3f}): {snippet}"
        )
    return "\n".join(lines)


def format_chunk_report(chunks: list[Document]) -> str:
    sizes = [len(c.page_content) for c in chunks]
    lines = [
        f"{len(chunks)} chunks (chunk_size={CHUNK_SIZE}, overlap={CHUNK_OVERLAP}, separators={SEPARATORS!r})",
        f"Sizes: min {min(sizes)}, max {max(sizes)}, average {sum(sizes) / len(sizes):.0f} characters",
        "",
    ]
    for chunk in chunks:
        text = " ".join(chunk.page_content.split())
        lines.append(f"[{chunk.metadata['chunk']:>3}] {len(chunk.page_content):>3} chars  {text[:90]}...")
    return "\n".join(lines)


# ---------- CLI ----------

def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Ask questions about ../docs with RAG (FAISS + OpenAI).")
    parser.add_argument("question", nargs="*", help="question to ask (omit for interactive mode)")
    parser.add_argument("--k", type=int, default=DEFAULT_K, help=f"chunks to retrieve (default {DEFAULT_K})")
    parser.add_argument("--model", default=CHAT_MODEL, help=f"OpenAI chat model (default {CHAT_MODEL})")
    parser.add_argument("--rebuild", action="store_true", help="rebuild the FAISS index")
    parser.add_argument("--chunks", action="store_true", help="show how the docs are chunked and exit")
    args = parser.parse_args(argv)
    if args.k < 1:
        parser.error("--k must be at least 1")
    return args


def require_api_key() -> None:
    load_dotenv(APP_DIR / ".env")
    if not os.environ.get("OPENAI_API_KEY"):
        raise SystemExit(
            "OPENAI_API_KEY is not set.\n"
            "Copy .env.example to .env and put your key in it, or run:\n"
            "  export OPENAI_API_KEY=sk-..."
        )


def make_models(chat_model: str):
    from langchain_openai import ChatOpenAI, OpenAIEmbeddings

    return OpenAIEmbeddings(model=EMBEDDING_MODEL), ChatOpenAI(model=chat_model)


def ask_and_print(store, llm, question: str, k: int) -> bool:
    import openai

    try:
        print(format_answer(answer_question(store, llm, question, k)))
    except openai.OpenAIError as error:
        print(f"Error from OpenAI: {error}", file=sys.stderr)
        return False
    return True


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)

    if args.chunks:  # no API call needed
        print(format_chunk_report(split_documents(load_documents())))
        return 0

    require_api_key()
    embeddings, llm = make_models(args.model)
    try:
        store = load_or_build_index(embeddings, rebuild=args.rebuild)
    except Exception as error:  # surface API/key problems during embedding clearly
        print(f"Could not build or load the index: {error}", file=sys.stderr)
        return 1

    question = " ".join(args.question).strip()
    if question:
        return 0 if ask_and_print(store, llm, question, args.k) else 1
    if args.rebuild:
        return 0

    print(f"Ask about the docs ({args.model}). Empty line or Ctrl+D to quit.")
    while True:
        try:
            question = input("\nquestion> ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return 0
        if not question:
            return 0
        ask_and_print(store, llm, question, args.k)


if __name__ == "__main__":
    sys.exit(main())
