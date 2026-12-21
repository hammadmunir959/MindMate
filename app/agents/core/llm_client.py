"""
app/agents/core/llm_client.py
================================

Table-driven, cached LLM client chain with fallbacks (CQ-12, CQ-26):
1. Qwen (primary)
2. Groq
3. OpenRouter
4. Cerebras
"""

from functools import lru_cache
from typing import Any

from langchain_openai import ChatOpenAI

from app.agents.core.config import settings

FALLBACK_TIMEOUT_SECONDS = 30


def _provider_configs(primary_model: str) -> list[dict[str, Any]]:
    """Build clinical LLM provider allow-list (D22-12).

    Free-tier endpoints are excluded by default so clinical text is never routed
    to unapproved/training-eligible tiers.
    """
    candidates = [
        {
            "provider": "qwen",
            "model": primary_model,
            "api_key": settings.qwen_api_key,
            "base_url": settings.qwen_base_url,
            "timeout": settings.llm_timeout,
            "max_retries": settings.llm_max_retries,
        },
        {
            "provider": "groq",
            "model": settings.groq_model,
            "api_key": settings.groq_api_key,
            "base_url": settings.groq_base_url,
            "timeout": FALLBACK_TIMEOUT_SECONDS,
            "max_retries": 1,
        },
        {
            "provider": "openrouter",
            "model": settings.openrouter_model,
            "api_key": settings.openrouter_api_key,
            "base_url": settings.openrouter_base_url,
            "timeout": FALLBACK_TIMEOUT_SECONDS,
            "max_retries": 0,
        },
        {
            "provider": "cerebras",
            "model": settings.cerebras_model,
            "api_key": settings.cerebras_api_key,
            "base_url": settings.cerebras_base_url,
            "timeout": FALLBACK_TIMEOUT_SECONDS,
            "max_retries": 0,
        },
    ]
    if not settings.ALLOW_FREE_TIER_CLINICAL_LLM:
        candidates = [c for c in candidates if ":free" not in c["model"]]
    return candidates


@lru_cache(maxsize=8)
def _build_cached_chain(
    primary_model: str,
    temperature: float,
    max_tokens: int,
):
    clients = [
        ChatOpenAI(
            model=cfg["model"],
            api_key=cfg["api_key"],
            base_url=cfg["base_url"],
            temperature=temperature,
            max_tokens=max_tokens,
            timeout=cfg["timeout"],
            max_retries=cfg["max_retries"],
        )
        for cfg in _provider_configs(primary_model)
    ]
    primary, *fallbacks = clients
    return primary.with_fallbacks(fallbacks)


def get_llm(**kwargs):
    """Return the cached primary LLM with configured fallback chain."""
    primary_model = kwargs.pop("model", settings.qwen_model)
    temperature = kwargs.pop("temperature", settings.llm_temperature)
    max_tokens = kwargs.pop("max_tokens", settings.llm_max_tokens)
    if kwargs:
        # Custom per-call kwargs bypass cache safely
        clients = [
            ChatOpenAI(
                model=cfg["model"],
                api_key=cfg["api_key"],
                base_url=cfg["base_url"],
                temperature=temperature,
                max_tokens=max_tokens,
                timeout=cfg["timeout"],
                max_retries=cfg["max_retries"],
                **kwargs,
            )
            for cfg in _provider_configs(primary_model)
        ]
        primary, *fallbacks = clients
        return primary.with_fallbacks(fallbacks)
    return _build_cached_chain(primary_model, temperature, max_tokens)
