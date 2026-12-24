"""Settings that can be changed in .env without touching the code.

Every setting is optional: when it is missing, the value in DEFAULTS is used.
Values already set in the shell win over .env (python-dotenv does not override them).
"""

from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

# This file is in Fin_leakage_find_Agent/ingestion/; .env lives in Fin_leakage_find_Agent/.
PROJECT_DIR = Path(__file__).resolve().parent.parent  # the Fin_leakage_find_Agent folder

REQUIRED_KEYS = ("OPENAI_API_KEY", "PINECONE_API_KEY")

DEFAULTS = {
    "OPENAI_MODELS": "gpt-6.2-sol,gpt-6.2-astra",  # lower cost first; astra is the strongest
    "OPENAI_MODEL": "gpt-6.2-sol",
    "RAG_TOP_K": "4",
    "RAG_HISTORY_TURNS": "3",
    "CHUNK_SIZE": "500",
    "CHUNK_OVERLAP": "50",
    "PINECONE_INDEX": "rag-docs",
    "PINECONE_NAMESPACE": "__default__",
    "INVOICE_ITEMS_NAMESPACE": "contract-items",  # contract line items for invoice matching
    "DOCS_DIR": "data/contracts",  # contract PDFs; relative paths are relative to the Fin_leakage_find_Agent folder
}

MAX_TOP_K = 10  # the chatbot's "Chunks to retrieve" slider goes up to 10


def missing_keys() -> list[str]:
    """Load .env and return the names of required API keys that are not set."""
    load_dotenv(PROJECT_DIR / ".env")
    return [name for name in REQUIRED_KEYS if not os.environ.get(name)]


class ConfigError(ValueError):
    """A setting in .env has a value the app cannot use."""


def _get(env, name: str) -> str:
    value = env.get(name, "").strip()
    return value or DEFAULTS[name]


def _int(env, name: str, minimum: int, maximum: int | None = None) -> int:
    raw = _get(env, name)
    try:
        value = int(raw)
    except ValueError:
        raise ConfigError(f"{name} must be a whole number, got {raw!r}") from None
    if value < minimum or (maximum is not None and value > maximum):
        allowed = f"at least {minimum}" if maximum is None else f"between {minimum} and {maximum}"
        raise ConfigError(f"{name} must be {allowed}, got {value}")
    return value


def read(env=None) -> dict:
    """Return the settings from env (default: os.environ after loading .env), checked."""
    if env is None:
        load_dotenv(PROJECT_DIR / ".env")
        env = os.environ

    models = tuple(m.strip() for m in _get(env, "OPENAI_MODELS").split(",") if m.strip())
    if not models:
        raise ConfigError("OPENAI_MODELS must list at least one model")
    model = _get(env, "OPENAI_MODEL")
    if model not in models:
        raise ConfigError(f"OPENAI_MODEL {model!r} is not in OPENAI_MODELS {', '.join(models)}")

    chunk_size = _int(env, "CHUNK_SIZE", minimum=1)
    chunk_overlap = _int(env, "CHUNK_OVERLAP", minimum=0)
    if chunk_overlap >= chunk_size:
        raise ConfigError(f"CHUNK_OVERLAP ({chunk_overlap}) must be smaller than CHUNK_SIZE ({chunk_size})")

    namespace = _get(env, "PINECONE_NAMESPACE")
    items_namespace = _get(env, "INVOICE_ITEMS_NAMESPACE")
    if items_namespace == namespace:
        raise ConfigError(
            f"INVOICE_ITEMS_NAMESPACE must differ from PINECONE_NAMESPACE ({namespace!r}), "
            "so contract items stay out of the document chatbot"
        )

    docs_dir = Path(_get(env, "DOCS_DIR")).expanduser()
    if not docs_dir.is_absolute():
        docs_dir = PROJECT_DIR / docs_dir

    return {
        "chat_models": models,
        "default_model": model,
        "top_k": _int(env, "RAG_TOP_K", minimum=1, maximum=MAX_TOP_K),
        "history_turns": _int(env, "RAG_HISTORY_TURNS", minimum=0),
        "chunk_size": chunk_size,
        "chunk_overlap": chunk_overlap,
        "index_name": _get(env, "PINECONE_INDEX"),
        "namespace": namespace,
        "items_namespace": items_namespace,
        "docs_dir": docs_dir.resolve(),
    }


SETTINGS = read()
