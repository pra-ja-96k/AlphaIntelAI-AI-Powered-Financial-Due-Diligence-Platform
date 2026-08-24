"""Shared chat LLM — Groq OpenAI-compatible API."""

from __future__ import annotations

from langchain_openai import ChatOpenAI

from settings import get_settings


def get_chat_llm(*, temperature: float = 0.2) -> ChatOpenAI:
    s = get_settings().llm
    if not s.api_key:
        raise RuntimeError(
            "GROQ_API_KEY is not set. Add it to .env and restart the API container."
        )
    return ChatOpenAI(
        api_key=s.api_key,
        base_url=s.base_url,
        model=s.model,
        temperature=temperature,
    )
