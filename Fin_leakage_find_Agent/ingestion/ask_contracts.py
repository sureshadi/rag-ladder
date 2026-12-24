"""Retrieve-then-generate: find the closest chunks in Pinecone, have OpenAI answer from them."""

from __future__ import annotations

from dataclasses import dataclass

from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.prompts import ChatPromptTemplate, MessagesPlaceholder

from .config import SETTINGS

from .vector_store import Match, Store

# Changeable in .env (see config.py).
CHAT_MODELS = SETTINGS["chat_models"]
DEFAULT_MODEL = SETTINGS["default_model"]
DEFAULT_K = SETTINGS["top_k"]
HISTORY_TURNS = SETTINGS["history_turns"]  # earlier question/answer pairs passed to the model for follow-ups

PROMPT = ChatPromptTemplate.from_messages(
    [
        (
            "system",
            "You answer questions using only the numbered context passages below, "
            "which come from the user's documents. Cite the passages you used like [1] or [2]. "
            "If the passages do not contain the answer, say you could not find it in the documents "
            "instead of guessing. Earlier conversation is included only to understand follow-up "
            "questions. Citation numbers in earlier answers refer to the sources listed under "
            "that answer, not to the numbered context passages here.\n\nContext:\n{context}",
        ),
        MessagesPlaceholder("history"),
        ("human", "{question}"),
    ]
)


@dataclass
class Answer:
    question: str
    text: str
    sources: list[Match]


def make_llm(model: str = DEFAULT_MODEL):
    from langchain_openai import ChatOpenAI

    # GPT-6.2 models don't accept temperature, so it is left unset.
    return ChatOpenAI(model=model)


def format_context(matches: list[Match]) -> str:
    if not matches:
        return "(no passages found)"
    return "\n\n".join(f"[{i}] {m.text}" for i, m in enumerate(matches, start=1))


def history_messages(history: list[dict] | None) -> list:
    """Turn earlier turns into chat messages, last N turns only.

    Each turn is {'role': 'user'|'assistant', 'content': ...}. Optional keys give the model the
    context it needs to read the turn correctly:
    - user 'carrier': the question searched only that carrier's contract;
    - assistant 'sources': [{'where': ...}, ...], what the answer's [1], [2]... referred to.
    Without them, a follow-up could mistake an earlier answer's [2] for the new passage [2].
    """
    if not history or HISTORY_TURNS <= 0:  # history[-0:] would be the whole list
        return []
    messages = []
    for item in history[-HISTORY_TURNS * 2:]:
        content = item.get("content")
        if not content:
            continue
        if item["role"] == "user":
            if item.get("carrier"):
                content = f"[Searched only the {item['carrier']} contract] {content}"
            messages.append(HumanMessage(content))
        else:
            sources = item.get("sources") or []
            if sources:
                listed = "\n".join(f"[{i}] {s['where']}" for i, s in enumerate(sources, start=1))
                content = f"{content}\n\nSources for this answer:\n{listed}"
            messages.append(AIMessage(content))
    return messages


def history_turns(answer: Answer, carrier: str | None = None) -> list[dict]:
    """The question and answer as history entries, with the carrier and sources recorded."""
    return [
        {"role": "user", "content": answer.question, "carrier": carrier},
        {
            "role": "assistant",
            "content": answer.text,
            "sources": [{"where": describe_source(m)} for m in answer.sources],
        },
    ]


def answer_question(
    store: Store,
    llm,
    question: str,
    k: int = DEFAULT_K,
    history: list[dict] | None = None,
    carrier: str | None = None,
) -> Answer:
    """Retrieve then generate. With a carrier, only that carrier's contract is searched."""
    matches = store.search(question, k=k, carrier=carrier)
    messages = PROMPT.format_messages(
        context=format_context(matches), history=history_messages(history), question=question
    )
    response = llm.invoke(messages)
    return Answer(question=question, text=str(response.content).strip(), sources=matches)


def describe_source(match: Match) -> str:
    if match.section_number is not None:  # section-chunked contract
        parts = [match.carrier or match.file]
        if match.agreement_no:
            parts.append(f"Agreement {match.agreement_no}")
        parts.append(f"Section {match.section_number}. {match.section_title}")
        if match.page_start is not None:
            if match.page_start == match.page_end:
                parts.append(f"page {match.page_start}")
            else:
                parts.append(f"pages {match.page_start}–{match.page_end}")
        return ", ".join(parts)
    where = f"{match.file}"
    if match.page is not None:
        where += f", page {match.page}"
    if match.chunk is not None:
        where += f", chunk {match.chunk}"
    return where


def snippet(text: str, length: int = 110) -> str:
    flat = " ".join(text.split())
    return flat if len(flat) <= length else flat[: length - 3] + "..."


def format_answer(answer: Answer) -> str:
    lines = [answer.text, "", "Sources:"]
    if not answer.sources:
        lines.append("  (none: the index returned no matches)")
    for i, m in enumerate(answer.sources, start=1):
        lines.append(f"  [{i}] {describe_source(m)} (score {m.score:.3f}): {snippet(m.text)}")
    return "\n".join(lines)
