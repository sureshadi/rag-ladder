"""Retrieve-then-generate: find the closest chunks in Pinecone, have OpenAI answer from them."""

from __future__ import annotations

from dataclasses import dataclass

from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.prompts import ChatPromptTemplate, MessagesPlaceholder

from store import Match, Store

CHAT_MODELS = ("gpt-6.2-sol", "gpt-6.2-astra")  # lower cost first; astra is the strongest
DEFAULT_MODEL = CHAT_MODELS[0]
DEFAULT_K = 4
HISTORY_TURNS = 3  # earlier question/answer pairs passed to the model for follow-ups

PROMPT = ChatPromptTemplate.from_messages(
    [
        (
            "system",
            "You answer questions using only the numbered context passages below, "
            "which come from the user's documents. Cite the passages you used like [1] or [2]. "
            "If the passages do not contain the answer, say you could not find it in the documents "
            "instead of guessing. Earlier conversation is included only to understand follow-up "
            "questions.\n\nContext:\n{context}",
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
    """Turn [{'role': 'user'|'assistant', 'content': ...}] into chat messages, last N turns."""
    if not history:
        return []
    recent = history[-HISTORY_TURNS * 2:]
    return [
        HumanMessage(item["content"]) if item["role"] == "user" else AIMessage(item["content"])
        for item in recent
        if item.get("content")
    ]


def answer_question(store: Store, llm, question: str, k: int = DEFAULT_K, history: list[dict] | None = None) -> Answer:
    matches = store.search(question, k=k)
    messages = PROMPT.format_messages(
        context=format_context(matches), history=history_messages(history), question=question
    )
    response = llm.invoke(messages)
    return Answer(question=question, text=str(response.content).strip(), sources=matches)


def describe_source(match: Match) -> str:
    where = f"{match.source}"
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
