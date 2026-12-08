"""The LLM behind news labels and briefings, whichever service that is.

News code calls `complete_json(system, prompt)` and never names a provider:
which service, model and key are settings (NEWS_LLM_* in common/config.py), so
moving from the free Gemini key used for testing to a paid Grok key is an env
change, not a code change. Adapters speak plain HTTPS through httpx - no SDKs.

    gemini         Google AI Studio, generateContent in JSON mode
    grok           xAI, OpenAI-compatible chat completions
    openai_compat  any other OpenAI-style endpoint (NEWS_LLM_BASE_URL)
    off            nothing is called; the keyword labels stand

Free tiers are small, so every call is paced (`news_llm_pause_seconds`) and
counted per day in `news_llm_usage` against `news_llm_daily_cap`. A rate-limit or
quota answer raises `LLMUnavailable`: the caller stops using the LLM for the
rest of the run and the keyword labels remain - news never waits on an LLM.

Only public headlines and snippets are sent. Nothing about users, voters or
field reports goes through here.
"""

from __future__ import annotations

import json
import re
import time
from collections.abc import Callable
from typing import Any

from common.config import Settings, get_settings
from common.logging_setup import get_logger

log = get_logger(__name__)

PROVIDERS = ("gemini", "grok", "openai_compat")
GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
XAI_URL = "https://api.x.ai/v1"

_last_call = 0.0


class LLMUnavailable(RuntimeError):
    """Not configured, over today's cap, or rate-limited: stop for this run."""


class LLMBadOutput(ValueError):
    """The model answered, but not with usable JSON. Skip this request only."""


def enabled(settings: Settings | None = None) -> bool:
    s = settings or get_settings()
    return (s.news_llm_provider in PROVIDERS and bool(s.news_llm_api_key)
            and bool(s.news_llm_model)
            and (s.news_llm_provider != "openai_compat" or bool(s.news_llm_base_url)))


def model_tag(settings: Settings | None = None) -> str:
    """'provider:model', stored with everything the LLM wrote."""
    s = settings or get_settings()
    return f"{s.news_llm_provider}:{s.news_llm_model}"


def parse_json(text: str) -> Any:
    """JSON from a model answer, tolerating a ```json fence around it."""
    text = (text or "").strip()
    fenced = re.match(r"^```(?:json)?\s*(.*?)\s*```$", text, re.S)
    if fenced:
        text = fenced.group(1)
    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:
        raise LLMBadOutput(f"not JSON: {text[:200]!r}") from exc


# --- usage ----------------------------------------------------------------

def calls_today(provider: str) -> int:
    from common.db import query_one

    row = query_one("SELECT calls FROM news_llm_usage WHERE day = current_date AND provider = %s",
                    (provider,))
    return row["calls"] if row else 0


def record_call(provider: str) -> None:
    from common.db import query_one

    query_one("INSERT INTO news_llm_usage (day, provider, calls) VALUES (current_date, %s, 1) "
              "ON CONFLICT (day, provider) DO UPDATE SET calls = news_llm_usage.calls + 1 "
              "RETURNING calls", (provider,))


# --- adapters -------------------------------------------------------------
# Each takes (settings, system, prompt) and returns the answer text, raising
# LLMUnavailable for rate limits and quota, httpx errors for anything else.

def _post(url: str, headers: dict, body: dict, timeout: int) -> dict:
    import httpx

    response = httpx.post(url, headers=headers, json=body, timeout=timeout)
    if response.status_code == 429:
        raise LLMUnavailable(f"rate-limited or out of quota (429): {response.text[:300]}")
    if response.status_code in (401, 403):
        raise LLMUnavailable(f"key refused ({response.status_code}): {response.text[:300]}")
    response.raise_for_status()
    return response.json()


def _gemini(s: Settings, system: str, prompt: str) -> str:
    data = _post(
        GEMINI_URL.format(model=s.news_llm_model),
        {"x-goog-api-key": s.news_llm_api_key, "Content-Type": "application/json"},
        {
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": {"responseMimeType": "application/json", "temperature": 0.2},
        },
        s.news_llm_timeout,
    )
    candidates = data.get("candidates") or []
    if not candidates:
        raise LLMBadOutput(f"no candidates: {str(data.get('promptFeedback'))[:200]}")
    parts = (candidates[0].get("content") or {}).get("parts") or []
    return "".join(p.get("text", "") for p in parts if not p.get("thought"))


def _chat_completions(base_url: str, s: Settings, system: str, prompt: str) -> str:
    data = _post(
        f"{base_url}/chat/completions",
        {"Authorization": f"Bearer {s.news_llm_api_key}", "Content-Type": "application/json"},
        {
            "model": s.news_llm_model,
            "messages": [{"role": "system", "content": system},
                         {"role": "user", "content": prompt}],
            "response_format": {"type": "json_object"},
            "temperature": 0.2,
        },
        s.news_llm_timeout,
    )
    choices = data.get("choices") or []
    if not choices:
        raise LLMBadOutput("no choices in answer")
    return (choices[0].get("message") or {}).get("content") or ""


ADAPTERS: dict[str, Callable[[Settings, str, str], str]] = {
    "gemini": _gemini,
    "grok": lambda s, system, prompt: _chat_completions(XAI_URL, s, system, prompt),
    "openai_compat": lambda s, system, prompt: _chat_completions(
        s.news_llm_base_url, s, system, prompt),
}


# --- the one entry point --------------------------------------------------

def complete_json(system: str, prompt: str, settings: Settings | None = None) -> Any:
    """Ask the configured model; return its answer parsed as JSON.

    Raises LLMUnavailable when the LLM is off, today's cap is reached or the
    provider refuses (stop for this run), LLMBadOutput when one answer is not
    JSON (skip that request). A server error is retried once.
    """
    global _last_call
    s = settings or get_settings()
    if not enabled(s):
        raise LLMUnavailable(f"news LLM is off (provider {s.news_llm_provider!r})")
    provider = s.news_llm_provider
    used = calls_today(provider)
    if used >= s.news_llm_daily_cap:
        raise LLMUnavailable(f"daily cap reached ({used}/{s.news_llm_daily_cap} {provider} calls)")

    import httpx

    for attempt in (1, 2):
        wait = s.news_llm_pause_seconds - (time.monotonic() - _last_call)
        if wait > 0:
            time.sleep(wait)
        _last_call = time.monotonic()
        record_call(provider)
        try:
            return parse_json(ADAPTERS[provider](s, system, prompt))
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code >= 500 and attempt == 1:
                log.warning("%s server error %s; retrying once", provider,
                            exc.response.status_code)
                continue
            raise
    raise AssertionError("unreachable")
