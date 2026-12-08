"""The "main points" briefings at the top of the News page.

Three kinds, each from a handful of recent, relevant items:

    ac        one per constituency: what is happening in the reader's area
    state     Jharkhand politics
    national  what was raised in Parliament and the main national events

The LLM (news/llm.py) turns the items into 3-6 plain-language points, each
citing the items it rests on (`news_ids`), so every point on the page links to
its sources and nothing is said that no article says. A briefing is only
rebuilt when its input items changed (`input_hash`), which keeps a free-tier
key well inside its daily limit.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import date, timedelta

from common.config import get_settings
from common.db import query, query_one
from common.jobs import job_context
from common.logging_setup import get_logger
from news import llm

log = get_logger(__name__)

MAX_ITEMS = {"ac": 25, "state": 30, "national": 40}
# One topic per point, so the page can show a picture a non-reader recognises
# (a ballot box, a water drop, Parliament). Unknown answers become "other".
TOPICS = ["election", "parliament", "party", "protest", "development", "water", "roads",
          "electricity", "health", "education", "jobs", "farming", "law", "welfare",
          "corruption", "other"]
MIN_ITEMS = 2
MAX_POINTS = 6
# A constituency's items all name one of its places already, and the keyword
# rules score most local news 0.2-0.4, so its bar is lower than the setting
# that applies to the state and national briefings.
AC_MIN_RELEVANCE = 0.2
# Days of news a briefing covers, widened once when a quiet area has too
# little: the reader still gets this week's points, dated honestly.
WINDOWS = {"ac": (3, 10), "state": (2, 5), "national": (2, 4)}

SYSTEM = """You write a short news briefing for ordinary citizens and local
politicians in Jharkhand, India. Plain, neutral language; no jargon; no
opinion; nothing the articles do not say.

Return ONLY JSON:
{"points": [{"headline_hi": "...", "headline_en": "...",
             "why_hi": "...", "why_en": "...",
             "topic": "election",
             "news_ids": [1, 2]}]}

Rules:
- 3 to 6 points, most important first. Merge items about the same event into
  one point and cite all of them in news_ids (ids from the input only).
- headline: max 14 words, says what happened. Words a 12-year-old knows.
- topic: one of __TOPICS__.
- why: one sentence, max 25 words, why it matters to a voter here.
- Hindi in Devanagari, simple spoken Hindi; English simple too.
- Skip crime, accidents and routine items unless they are a real public issue.
- Never name private individuals.
""".replace("__TOPICS__", ", ".join(TOPICS))

FOCUS = {
    "ac": "Focus: what is happening in {place} - local issues, development, protests, "
          "leaders' activity and party moves there.",
    "state": "Focus: Jharkhand state politics - government decisions, assembly, parties, "
             "alliances, and issues voters across Jharkhand care about.",
    "national": "Focus: Parliament first - what was raised in Lok Sabha and Rajya Sabha, "
                "bills passed or opposed, who raised what. Then any other major national "
                "political event.",
}


def _items(portion: str, ac_id: int | None, days: int, min_rel: float) -> list[dict]:
    since = date.today() - timedelta(days=days)
    if portion == "ac":
        where, params = "ac_ids @> ARRAY[%s]::INT[]", [ac_id]
    elif portion == "state":
        where, params = "scope = 'state'", []
    else:
        where, params = "scope = 'national'", []
    return query(
        f"SELECT news_id, title, summary_en, summary_hi, source, published, labelled_at "
        f"FROM news_item WHERE {where} AND published >= %s AND labelled_at IS NOT NULL "
        f"AND COALESCE(relevance, 0) >= %s "
        f"ORDER BY relevance DESC NULLS LAST, published DESC, news_id DESC LIMIT %s",
        params + [since, min_rel, MAX_ITEMS[portion]])


def input_hash(items: list[dict]) -> str:
    """Changes when the set of items or any of their labels changes."""
    key = sorted((r["news_id"], str(r["labelled_at"])) for r in items)
    return hashlib.sha256(json.dumps(key).encode()).hexdigest()[:16]


def build_prompt(portion: str, items: list[dict], place: str | None) -> str:
    lines = [{"id": r["news_id"], "date": str(r["published"]), "source": r["source"],
              "headline": r["title"],
              "summary": r["summary_en"] or r["summary_hi"] or ""} for r in items]
    return (FOCUS[portion].format(place=place or "this area") + "\n\nItems:\n"
            + json.dumps(lines, ensure_ascii=False, indent=0))


def clean_points(answer, valid_ids: set[int]) -> list[dict]:
    if isinstance(answer, dict):
        answer = answer.get("points") or []
    points = []
    for p in (answer if isinstance(answer, list) else []):
        if not isinstance(p, dict):
            continue
        ids = []
        for i in p.get("news_ids") or []:
            try:
                if int(i) in valid_ids and int(i) not in ids:
                    ids.append(int(i))
            except (TypeError, ValueError):
                continue
        head_hi = str(p.get("headline_hi") or "").strip()[:200]
        head_en = str(p.get("headline_en") or "").strip()[:200]
        if not ids or not (head_hi or head_en):
            continue  # a point with no source is not shown
        points.append({"headline_hi": head_hi or head_en, "headline_en": head_en or head_hi,
                       "why_hi": str(p.get("why_hi") or "").strip()[:300],
                       "why_en": str(p.get("why_en") or "").strip()[:300],
                       "topic": p.get("topic") if p.get("topic") in TOPICS else "other",
                       "news_ids": ids})
    return points[:MAX_POINTS]


def latest_hash(portion: str, ac_id: int | None) -> str | None:
    row = query_one("SELECT input_hash FROM news_brief WHERE portion = %s "
                    "AND ac_id IS NOT DISTINCT FROM %s ORDER BY generated_at DESC LIMIT 1",
                    (portion, ac_id))
    return row["input_hash"] if row else None


def build_one(portion: str, ac_id: int | None = None, place: str | None = None,
              force: bool = False) -> str:
    """Build one briefing; returns what happened ('built', 'unchanged', ...).
    Raises llm.LLMUnavailable to stop the run."""
    settings = get_settings()
    short, wide = WINDOWS[portion]
    min_rel = (min(AC_MIN_RELEVANCE, settings.news_brief_min_relevance) if portion == "ac"
               else settings.news_brief_min_relevance)
    days, items = short, _items(portion, ac_id, short, min_rel)
    if len(items) < 3:
        days, items = wide, _items(portion, ac_id, wide, min_rel)
    if len(items) < MIN_ITEMS:
        return "too_few_items"
    digest = input_hash(items)
    if not force and latest_hash(portion, ac_id) == digest:
        return "unchanged"
    points: list[dict] = []
    for _attempt in (1, 2):  # an answer with no usable point is retried once
        try:
            answer = llm.complete_json(SYSTEM, build_prompt(portion, items, place), settings)
        except llm.LLMBadOutput as exc:
            log.warning("brief %s/%s: bad answer (%s)", portion, ac_id, exc)
            continue
        points = clean_points(answer, {r["news_id"] for r in items})
        if points:
            break
    if not points:
        return "no_points"
    query_one(
        "INSERT INTO news_brief (portion, ac_id, window_from, window_to, points, item_count, "
        "input_hash, model) VALUES (%s, %s, %s, %s, %s, %s, %s, %s) RETURNING brief_id",
        (portion, ac_id, date.today() - timedelta(days=days), date.today(),
         json.dumps(points, ensure_ascii=False), len(items), digest, llm.model_tag(settings)))
    return "built"


def run(force: bool = False) -> dict:
    stats: dict = {"enabled": llm.enabled(), "results": {}, "stopped": None}
    if not stats["enabled"]:
        stats["stopped"] = "LLM off"
        return stats
    # The reader's own area first: if a free-tier limit stops the run, it is
    # the wider briefings that wait for the next one.
    targets: list[tuple[str, int | None, str | None]] = [
        ("ac", r["ac_id"], r["name_en"])
        for r in query("SELECT ac_id, name_en FROM ac ORDER BY ac_number")]
    targets += [("state", None, None), ("national", None, None)]
    for portion, ac_id, place in targets:
        key = f"{portion}:{place or ''}".rstrip(":")
        try:
            stats["results"][key] = build_one(portion, ac_id, place, force)
        except llm.LLMUnavailable as exc:
            stats["stopped"] = str(exc)[:200]
            log.warning("briefings stopped: %s", exc)
            break
        except Exception as exc:
            log.warning("brief %s failed: %s", key, exc)
            stats["results"][key] = "error"
    stats["built"] = sum(v == "built" for v in stats["results"].values())
    return stats


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Build the news briefings")
    ap.add_argument("--force", action="store_true", help="rebuild even if unchanged")
    args = ap.parse_args(argv)
    with job_context("news.brief") as job:
        stats = run(args.force)
        job.set(built=stats.get("built", 0), stopped=stats["stopped"])
        job.log_line(json.dumps(stats, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
