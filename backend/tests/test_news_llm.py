"""news/llm.py: provider choice from env, pacing, the daily cap, and the
answers that must stop a run (429, refused key) versus skip one request.

No network and no database: adapters and the usage counter are replaced.
"""

from __future__ import annotations

import dataclasses

import httpx
import pytest

from common import config
from news import llm

ALL_KEYS = ("NEWS_LLM_PROVIDER", "NEWS_LLM_MODEL", "NEWS_LLM_API_KEY", "NEWS_LLM_BASE_URL",
            "GEMINI_API_KEY", "Gemini_API_KEY", "GOOGLE_API_KEY", "XAI_API_KEY", "GROK_API_KEY")


@pytest.fixture
def clean_env(monkeypatch):
    for k in ALL_KEYS:
        monkeypatch.delenv(k, raising=False)
    return monkeypatch


def test_off_without_any_key(clean_env):
    s = config._news_llm_settings()
    assert s["news_llm_provider"] == "off"
    assert s["news_llm_api_key"] == ""


def test_gemini_key_picks_gemini_and_its_default_model(clean_env):
    clean_env.setenv("GEMINI_API_KEY", "g-key")
    s = config._news_llm_settings()
    assert s["news_llm_provider"] == "gemini"
    assert s["news_llm_api_key"] == "g-key"
    assert s["news_llm_model"] == config.NEWS_LLM_DEFAULT_MODEL["gemini"]


def test_explicit_grok_uses_the_grok_key_and_its_default_model(clean_env):
    clean_env.setenv("GEMINI_API_KEY", "g-key")
    clean_env.setenv("XAI_API_KEY", "x-key")
    clean_env.setenv("NEWS_LLM_PROVIDER", "grok")
    s = config._news_llm_settings()
    assert s["news_llm_provider"] == "grok"
    assert s["news_llm_api_key"] == "x-key"  # the grok key, not the gemini one
    assert s["news_llm_model"] == config.NEWS_LLM_DEFAULT_MODEL["grok"]
    settings = dataclasses.replace(config.get_settings(), **s)
    assert llm.enabled(settings)
    clean_env.setenv("NEWS_LLM_MODEL", "some-grok-model")
    settings = dataclasses.replace(config.get_settings(), **config._news_llm_settings())
    assert settings.news_llm_model == "some-grok-model"


def test_generic_key_overrides_provider_key(clean_env):
    clean_env.setenv("NEWS_LLM_PROVIDER", "gemini")
    clean_env.setenv("GEMINI_API_KEY", "g-key")
    clean_env.setenv("NEWS_LLM_API_KEY", "override")
    assert config._news_llm_settings()["news_llm_api_key"] == "override"


@pytest.mark.parametrize("text", ['{"a": 1}', '```json\n{"a": 1}\n```', ' ```\n{"a": 1}``` '])
def test_parse_json_tolerates_fences(text):
    assert llm.parse_json(text) == {"a": 1}


def test_parse_json_rejects_prose():
    with pytest.raises(llm.LLMBadOutput):
        llm.parse_json("Sure! Here is the JSON you asked for.")


@pytest.fixture
def fake(monkeypatch):
    """A gemini setup with a counting fake adapter and an in-memory counter."""
    state = {"calls": 0, "answers": []}
    monkeypatch.setattr(llm, "calls_today", lambda p: state["calls"])

    def record(p):
        state["calls"] += 1
    monkeypatch.setattr(llm, "record_call", record)

    def adapter(s, system, prompt):
        answer = state["answers"].pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer
    monkeypatch.setitem(llm.ADAPTERS, "gemini", adapter)
    settings = dataclasses.replace(
        config.get_settings(), news_llm_provider="gemini", news_llm_model="m",
        news_llm_api_key="k", news_llm_pause_seconds=0, news_llm_daily_cap=3)
    return state, settings


def _status_error(code: int) -> httpx.HTTPStatusError:
    request = httpx.Request("POST", "https://example.test")
    return httpx.HTTPStatusError("err", request=request,
                                 response=httpx.Response(code, request=request))


def test_complete_json_counts_each_call(fake):
    state, s = fake
    state["answers"] = ['{"ok": true}']
    assert llm.complete_json("sys", "prompt", s) == {"ok": True}
    assert state["calls"] == 1


def test_daily_cap_stops_before_calling(fake):
    state, s = fake
    state["calls"] = 3
    state["answers"] = ['{"ok": true}']
    with pytest.raises(llm.LLMUnavailable, match="daily cap"):
        llm.complete_json("sys", "prompt", s)
    assert state["answers"] == ['{"ok": true}']  # never called


def test_rate_limit_stops_the_run(fake):
    state, s = fake
    state["answers"] = [llm.LLMUnavailable("429")]
    with pytest.raises(llm.LLMUnavailable):
        llm.complete_json("sys", "prompt", s)


def test_server_error_is_retried_once(fake):
    state, s = fake
    state["answers"] = [_status_error(503), '{"ok": 1}']
    assert llm.complete_json("sys", "prompt", s) == {"ok": 1}
    assert state["calls"] == 2


def test_client_error_is_not_retried(fake):
    state, s = fake
    state["answers"] = [_status_error(400), '{"ok": 1}']
    with pytest.raises(httpx.HTTPStatusError):
        llm.complete_json("sys", "prompt", s)
    assert state["calls"] == 1


def test_off_raises_unavailable():
    s = dataclasses.replace(config.get_settings(), news_llm_provider="off")
    with pytest.raises(llm.LLMUnavailable, match="off"):
        llm.complete_json("sys", "prompt", s)


def test_post_maps_429_and_refused_key_to_unavailable(monkeypatch):
    for code in (429, 401, 403):
        monkeypatch.setattr(httpx, "post", lambda *a, code=code, **k: httpx.Response(
            code, text="nope", request=httpx.Request("POST", "https://example.test")))
        with pytest.raises(llm.LLMUnavailable):
            llm._post("https://example.test", {}, {}, 5)


def test_gemini_answer_skips_thought_parts(monkeypatch):
    monkeypatch.setattr(llm, "_post", lambda *a, **k: {"candidates": [{"content": {"parts": [
        {"text": "thinking...", "thought": True}, {"text": '{"a": 1}'}]}}]})
    s = dataclasses.replace(config.get_settings(), news_llm_model="m", news_llm_api_key="k")
    assert llm._gemini(s, "sys", "p") == '{"a": 1}'
