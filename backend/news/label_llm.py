"""Label recent news with the configured LLM (news/llm.py), in batches.

The keyword rules (news/label_rules.py) label everything first, so this only
improves what a reader will see: recent items with some relevance, in groups of
`news_llm_batch_size` per request. One request returns, per item, a one-line
summary in Hindi and English, its issues, a relevance score and how it
reflects on each party.

Free tiers are small, so the reader's own area goes first (scope 'ac', then
'state', then 'national'), at most `MAX_BATCHES` requests a run, and a rate
limit or the daily cap ends the step - the rules labels simply stay.

An LLM label records `llm_model` ('provider:model'): after switching to a paid
model, `--relabel-since` redoes labels made on the free one.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import date, timedelta

from common.config import get_settings
from common.db import query, query_one
from common.jobs import job_context
from common.logging_setup import get_logger
from news import llm

log = get_logger(__name__)

# The same list as news/label_batch.py ISSUE_ENUM and api/routers/news.py
# ISSUES (tests keep them equal). Not imported from label_batch, which pulls in
# the Anthropic client.
ISSUE_ENUM = [
    "water", "roads", "electricity", "health", "education", "employment/migration",
    "mining/coal", "Parasnath/Marang Buru", "law-and-order", "welfare-schemes",
    "corruption", "electoral-roll/SIR", "candidate/organisation", "alliance", "other",
]
PARTIES = ["JMM", "BJP", "INC", "AJSU", "JLKM", "RJD", "CPIML", "SP", "TMC", "AAP", "BSP"]

MAX_BATCHES = 4          # requests a run; about 100 items at the default size
RECENT_DAYS = 3          # only what a reader will see in today's page
MIN_RELEVANCE = 0.3      # below this the rules label is plenty
SNIPPET_CHARS = 300
LABELLED_BY = "llm"

CONTEXT = {
    "ac": ("These are local news items from constituencies in Giridih, Dhanbad and Ranchi "
           "districts of Jharkhand. relevance = how much the item matters to voters and "
           "politics in the named local area."),
    "state": ("These are Jharkhand state news items. relevance = how much the item matters "
              "to Jharkhand politics and voters."),
    "national": ("These are national Indian political news items, mostly about Parliament. "
                 "relevance = how important the item is nationally (a bill passed or a major "
                 "debate in Lok Sabha is high; a minor statement is low)."),
}

SYSTEM = """You label Indian political news for a dashboard read by ordinary
citizens and local politicians in Jharkhand.

Return ONLY JSON of this shape:
{"items": [{"id": 123,
            "summary_hi": "one plain Hindi sentence, max 25 words",
            "summary_en": "one plain English sentence, max 25 words",
            "issues": ["..."],
            "relevance": 0.0,
            "sentiment_by_party": {"BJP": -1}}]}

Rules:
- One entry per input item, same id.
- Summaries say what happened, in simple words a non-expert understands. Do not
  copy the headline; do not add facts the headline and snippet do not give.
- "issues" only from: __ISSUES__. Use "other" when none fits.
- "sentiment_by_party": parties from __PARTIES__ only, -2 (very bad for that
  party) to +2 (very good). Include a party only when the item clearly
  reflects on it; otherwise {}.
- "relevance": 0.0 to 1.0, as described below.
- Never name private individuals (victims, accused, residents) in summaries.
""".replace("__ISSUES__", ", ".join(ISSUE_ENUM)).replace("__PARTIES__", ", ".join(PARTIES))


def pending(limit: int, since: date | None = None, relabel_model: str | None = None) -> list[dict]:
    """Recent rules-labelled items worth an LLM label, the reader's area first."""
    where = ["published >= %s", "COALESCE(relevance, 0) >= %s"]
    params: list = [since or date.today() - timedelta(days=RECENT_DAYS), MIN_RELEVANCE]
    if relabel_model:
        # Redo labels made by another model (e.g. the free one used to test).
        where.append("(label_method = 'rules' OR (label_method = 'llm' "
                     "AND llm_model IS DISTINCT FROM %s))")
        params.append(relabel_model)
    else:
        where.append("label_method = 'rules'")
    return query(
        f"SELECT news_id, scope, title, body FROM news_item WHERE {' AND '.join(where)} "
        f"ORDER BY CASE scope WHEN 'ac' THEN 0 WHEN 'state' THEN 1 ELSE 2 END, "
        f"relevance DESC NULLS LAST, published DESC, news_id DESC LIMIT %s",
        params + [limit])


def _snippet(row: dict) -> str:
    body = (row.get("body") or "").strip()
    title = (row.get("title") or "").strip()
    # Google News snippets often just repeat the title.
    if not body or body.startswith(title[:40]):
        return ""
    return body[:SNIPPET_CHARS]


def build_prompt(rows: list[dict], scope: str) -> str:
    items = [{"id": r["news_id"], "headline": r["title"], "snippet": _snippet(r)} for r in rows]
    return (CONTEXT.get(scope, CONTEXT["state"]) + "\n\nItems:\n"
            + json.dumps(items, ensure_ascii=False, indent=0))


def clean(entry: dict) -> dict | None:
    """One model entry, validated; None when unusable."""
    try:
        news_id = int(entry["id"])
    except (KeyError, TypeError, ValueError):
        return None
    hi = str(entry.get("summary_hi") or "").strip()[:400] or None
    en = str(entry.get("summary_en") or "").strip()[:400] or None
    if not (hi or en):
        return None
    issues = [i for i in (entry.get("issues") or []) if i in ISSUE_ENUM] or ["other"]
    if len(issues) > 1 and "other" in issues:
        issues.remove("other")
    try:
        relevance = round(min(max(float(entry.get("relevance", 0)), 0.0), 1.0), 2)
    except (TypeError, ValueError):
        relevance = None
    tone = {}
    for party, value in (entry.get("sentiment_by_party") or {}).items():
        if party in PARTIES:
            try:
                tone[party] = max(-2, min(2, int(round(float(value)))))
            except (TypeError, ValueError):
                continue
    return {"news_id": news_id, "summary_hi": hi, "summary_en": en, "issues": issues,
            "relevance": relevance, "sentiment_by_party": tone or None}


def save(label: dict, model: str) -> bool:
    row = query_one(
        "UPDATE news_item SET summary_hi = %s, summary_en = %s, issues = %s, "
        "relevance = COALESCE(%s, relevance), sentiment_by_party = %s, "
        "label_method = 'llm', llm_model = %s, labelled_by = %s, labelled_at = now() "
        "WHERE news_id = %s RETURNING news_id",
        (label["summary_hi"], label["summary_en"], label["issues"], label["relevance"],
         json.dumps(label["sentiment_by_party"]) if label["sentiment_by_party"] else None,
         model, LABELLED_BY, label["news_id"]))
    return row is not None


def run(max_batches: int = MAX_BATCHES, since: date | None = None,
        relabel: bool = False) -> dict:
    settings = get_settings()
    stats = {"enabled": llm.enabled(settings), "requests": 0, "labelled": 0, "skipped": 0,
             "stopped": None}
    if not stats["enabled"]:
        stats["stopped"] = f"LLM off ({settings.news_llm_provider})"
        return stats
    model = llm.model_tag(settings)
    size = settings.news_llm_batch_size
    rows = pending(size * max_batches, since, model if relabel else None)

    # One request per scope group, so the relevance instruction fits.
    batches: list[tuple[str, list[dict]]] = []
    for scope in ("ac", "state", "national"):
        group = [r for r in rows if (r["scope"] or "state") == scope]
        batches += [(scope, group[i:i + size]) for i in range(0, len(group), size)]

    for scope, batch in batches[:max_batches]:
        try:
            answer = llm.complete_json(SYSTEM, build_prompt(batch, scope), settings)
        except llm.LLMUnavailable as exc:
            stats["stopped"] = str(exc)[:200]
            log.warning("LLM labelling stopped: %s", exc)
            break
        except Exception as exc:  # one bad answer or network error: next batch
            log.warning("LLM batch failed (%s): %s", scope, exc)
            stats["skipped"] += len(batch)
            continue
        finally:
            stats["requests"] += 1
        ids = {r["news_id"] for r in batch}
        entries = answer.get("items", []) if isinstance(answer, dict) else []
        done = 0
        for entry in entries:
            label = clean(entry) if isinstance(entry, dict) else None
            if label and label["news_id"] in ids and save(label, model):
                done += 1
                ids.discard(label["news_id"])
        stats["labelled"] += done
        stats["skipped"] += len(ids)
    return stats


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Label recent news with the configured LLM")
    ap.add_argument("--batches", type=int, default=MAX_BATCHES)
    ap.add_argument("--relabel-since", type=date.fromisoformat, default=None,
                    help="also redo LLM labels from another model, published since this date")
    args = ap.parse_args(argv)
    with job_context("news.label_llm") as job:
        stats = run(args.batches, args.relabel_since, relabel=args.relabel_since is not None)
        job.set(**{k: v for k, v in stats.items() if not isinstance(v, (dict, list))})
        job.log_line(str(stats))
    return 0


if __name__ == "__main__":
    sys.exit(main())
