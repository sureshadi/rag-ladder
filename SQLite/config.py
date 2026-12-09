"""Settings that can be changed in SQLite/.env without touching the code.

Every setting is optional: when it is missing or blank, the value in DEFAULTS is used.
Variables already set in the shell win over .env.

Hidden personal columns, the read-only rules, the prompts and the sample questions are
deliberately not settings: changing them should be a reviewed code change.
"""

from __future__ import annotations

import os
from pathlib import Path

HERE = Path(__file__).resolve().parent
ENV_FILE = HERE / ".env"

DEFAULTS = {
    "OPENAI_MODELS": "gpt-6.2-sol,gpt-6.2-astra",  # lower cost first; astra is the strongest
    "OPENAI_MODEL": "gpt-6.2-sol",
    "SQL_HISTORY_TURNS": "3",   # earlier questions (and their SQL) sent with a follow-up
    "SQL_MAX_ROWS": "200",      # rows returned to the app
    "SQL_SUMMARY_ROWS": "50",   # rows sent to the model for the written answer
    "SQL_TIMEOUT_S": "5",       # seconds before a query is stopped
    "CLAIMS_DB": "claims.db",   # relative paths are relative to the SQLite folder
}


class ConfigError(ValueError):
    """A setting in .env has a value the app cannot use."""


def load_env(path: Path = ENV_FILE) -> None:
    """Load .env into os.environ without overriding variables that are already set.

    Uses python-dotenv when it is installed (the chatbot's venv). load_claims.py must also run
    with plain python3, so without it a minimal KEY=VALUE reader is used instead.
    """
    try:
        from dotenv import load_dotenv
    except ImportError:
        if not path.is_file():
            return
        for line in path.read_text().splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            key = key.removeprefix("export ").strip()
            value = value.strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
                value = value[1:-1]
            os.environ.setdefault(key, value)
    else:
        load_dotenv(path)


def _env(env):
    if env is None:
        load_env()
        return os.environ
    return env


def _get(env, name: str) -> str:
    return env.get(name, "").strip() or DEFAULTS[name]


def _number(env, name: str, kind, minimum):
    raw = _get(env, name)
    try:
        value = kind(raw)
    except ValueError:
        what = "a whole number" if kind is int else "a number"
        raise ConfigError(f"{name} must be {what}, got {raw!r}") from None
    if value < minimum:
        raise ConfigError(f"{name} must be at least {minimum:g}, got {value:g}")
    return value


def claims_db(env=None) -> Path:
    """The database file (CLAIMS_DB). Used by both load_claims.py and the chatbot."""
    path = Path(_get(_env(env), "CLAIMS_DB")).expanduser()
    return (path if path.is_absolute() else HERE / path).resolve()


def read(env=None) -> dict:
    """All chatbot settings from env (default: os.environ after loading .env), checked."""
    env = _env(env)

    models = tuple(m.strip() for m in _get(env, "OPENAI_MODELS").split(",") if m.strip())
    if not models:
        raise ConfigError("OPENAI_MODELS must list at least one model")
    model = _get(env, "OPENAI_MODEL")
    if model not in models:
        raise ConfigError(f"OPENAI_MODEL {model!r} is not in OPENAI_MODELS {', '.join(models)}")

    max_rows = _number(env, "SQL_MAX_ROWS", int, 1)
    summary_rows = _number(env, "SQL_SUMMARY_ROWS", int, 1)
    if summary_rows > max_rows:
        raise ConfigError(f"SQL_SUMMARY_ROWS ({summary_rows}) cannot be more than SQL_MAX_ROWS ({max_rows})")
    timeout = _number(env, "SQL_TIMEOUT_S", float, 0.1)

    return {
        "chat_models": models,
        "default_model": model,
        "history_turns": _number(env, "SQL_HISTORY_TURNS", int, 0),
        "max_rows": max_rows,
        "summary_rows": summary_rows,
        "timeout_s": timeout,
        "claims_db": claims_db(env),
    }
