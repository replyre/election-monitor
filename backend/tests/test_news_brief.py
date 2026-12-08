"""news/label_llm.py and news/brief.py without a network or a database:
what a model answer is allowed to put on the page, and when a briefing is
rebuilt."""

from __future__ import annotations

from datetime import date

import pytest

from api.routers.news import ISSUES
from news import brief, label_llm, llm
from news.label_batch import ISSUE_ENUM


def test_issue_lists_agree():
    assert label_llm.ISSUE_ENUM == ISSUE_ENUM == ISSUES


# --- label_llm.clean ------------------------------------------------------

def test_clean_keeps_known_issues_and_parties_only():
    got = label_llm.clean({"id": "7", "summary_hi": "हिंदी", "summary_en": "English",
                           "issues": ["water", "made-up", "other"], "relevance": 1.7,
                           "sentiment_by_party": {"BJP": -3, "Nobody": 1, "JMM": "1.4"}})
    assert got["news_id"] == 7
    assert got["issues"] == ["water"]           # unknown dropped, 'other' only alone
    assert got["relevance"] == 1.0              # clamped
    assert got["sentiment_by_party"] == {"BJP": -2, "JMM": 1}


def test_clean_rejects_entries_without_id_or_summary():
    assert label_llm.clean({"summary_en": "x"}) is None
    assert label_llm.clean({"id": 1, "summary_en": "", "summary_hi": ""}) is None


def test_clean_defaults_issue_to_other():
    assert label_llm.clean({"id": 1, "summary_en": "x", "issues": []})["issues"] == ["other"]


def test_snippet_drops_a_repeated_headline():
    assert label_llm._snippet({"title": "Big news today", "body": "Big news today - Paper"}) == ""
    assert label_llm._snippet({"title": "A", "body": "Something else"}) == "Something else"


# --- brief.clean_points ---------------------------------------------------

def test_points_must_cite_input_items():
    answer = {"points": [
        {"headline_en": "Real", "headline_hi": "असली", "news_ids": [1, 2, 99]},
        {"headline_en": "Invented", "news_ids": [99]},         # cites nothing we sent
        {"headline_en": "No source"},
    ]}
    points = brief.clean_points(answer, {1, 2, 3})
    assert [p["headline_en"] for p in points] == ["Real"]
    assert points[0]["news_ids"] == [1, 2]


def test_points_accept_a_bare_list_and_fill_the_missing_language():
    points = brief.clean_points([{"headline_en": "Only English", "news_ids": ["3"]}], {3})
    assert points == [{"headline_hi": "Only English", "headline_en": "Only English",
                       "why_hi": "", "why_en": "", "topic": "other", "news_ids": [3]}]


def test_topic_must_be_a_known_one():
    pts = brief.clean_points({"points": [
        {"headline_en": "A", "topic": "water", "news_ids": [1]},
        {"headline_en": "B", "topic": "aliens", "news_ids": [1]}]}, {1})
    assert [p["topic"] for p in pts] == ["water", "other"]


def test_at_most_six_points():
    answer = {"points": [{"headline_en": f"P{i}", "news_ids": [1]} for i in range(10)]}
    assert len(brief.clean_points(answer, {1})) == brief.MAX_POINTS


def test_input_hash_changes_with_items_and_labels():
    a = [{"news_id": 1, "labelled_at": "t1"}, {"news_id": 2, "labelled_at": "t1"}]
    assert brief.input_hash(a) == brief.input_hash(list(reversed(a)))
    assert brief.input_hash(a) != brief.input_hash(a[:1])
    assert brief.input_hash(a) != brief.input_hash([{**a[0], "labelled_at": "t2"}, a[1]])


# --- brief.build_one ------------------------------------------------------

@pytest.fixture
def world(monkeypatch):
    items = [{"news_id": i, "title": f"T{i}", "summary_en": None, "summary_hi": None,
              "source": "S", "published": date.today(), "labelled_at": "t"} for i in (1, 2, 3)]
    state = {"items": items, "latest": None, "answers": [], "inserted": [], "calls": 0}
    monkeypatch.setattr(brief, "_items", lambda *a: state["items"])
    monkeypatch.setattr(brief, "latest_hash", lambda *a: state["latest"])

    def complete(*a, **k):
        state["calls"] += 1
        answer = state["answers"].pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer
    monkeypatch.setattr(llm, "complete_json", complete)
    monkeypatch.setattr(brief, "query_one",
                        lambda sql, params: state["inserted"].append(params) or {"brief_id": 1})
    return state


def test_builds_and_stores_a_briefing(world):
    world["answers"] = [{"points": [{"headline_en": "H", "news_ids": [1, 2]}]}]
    assert brief.build_one("national") == "built"
    assert len(world["inserted"]) == 1


def test_unchanged_items_cost_no_call(world):
    world["latest"] = brief.input_hash(world["items"])
    assert brief.build_one("state") == "unchanged"
    assert world["calls"] == 0


def test_too_few_items_cost_no_call(world):
    world["items"] = world["items"][:1]
    assert brief.build_one("ac", 1, "Giridih") == "too_few_items"
    assert world["calls"] == 0


def test_an_answer_with_no_usable_point_is_retried_once(world):
    world["answers"] = [{"points": []}, {"points": [{"headline_en": "H", "news_ids": [3]}]}]
    assert brief.build_one("national") == "built"
    assert world["calls"] == 2


def test_a_rate_limit_stops_the_run(world, monkeypatch):
    world["answers"] = [llm.LLMUnavailable("429")]
    monkeypatch.setattr(brief, "query", lambda *a: [{"ac_id": 1, "name_en": "Giridih"}])
    monkeypatch.setattr(llm, "enabled", lambda *a: True)
    stats = brief.run()
    assert stats["stopped"] == "429"
    assert world["calls"] == 1  # the remaining briefings were not attempted
