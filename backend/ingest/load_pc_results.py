"""Load each Lok Sabha seat's whole-PC result and mark the real winner on its segments.

    python -m ingest.load_pc_results              # db/seed/form20/pc_ls2024_results.csv
    python -m ingest.load_pc_results --dry-run    # check everything, write nothing

An LS `election` row is one assembly segment of a PC contest (0016), and its
Form 20 counts only that segment's booths. Who was elected, and who forfeited
the deposit, is decided over the whole PC. ingest.load_form20_tables used to
mark the segment's leader as the winner, so Dumri and Tundi showed the wrong
LS-2024 winner.

For each PC in the file, in one transaction:

* `pc_candidate` gets one row per candidate with the PC-wide EVM votes
  (scripts/build_pc_results.py sums the six segment Form 20s) and the winner;
* every tracked segment's `candidate` rows point at their `pc_candidate`, and
  `candidate.is_winner` is the PC winner, not the segment leader;
* `election.segment_of_pc_id` is set.

Postal ballots are counted PC-wide and are not in any segment Form 20, so the
totals are EVM only. The winner is written only when the EVM lead is larger
than POSTAL_BOUND of the PC's EVM votes, so postal ballots could not have
changed it; otherwise the load is refused.
"""

from __future__ import annotations

import argparse
import csv
import sys
from collections import defaultdict
from pathlib import Path

from common.logging_setup import get_logger, setup_logging
from ingest import form20_tables

log = get_logger(__name__)

SEED_FILE = Path(__file__).resolve().parents[1] / "db" / "seed" / "form20" / "pc_ls2024_results.csv"
POSTAL_BOUND = 0.03


class LoadRefused(Exception):
    """A check failed; nothing was written."""


def read(path: Path) -> dict[tuple[int, str], list[dict]]:
    with path.open(encoding="utf-8") as fh:
        out: dict[tuple[int, str], list[dict]] = defaultdict(list)
        for r in csv.DictReader(fh):
            r["evm_votes"] = int(r["evm_votes"])
            out[(int(r["pc_number"]), r["election_label"])].append(r)
    return dict(out)


def winner_of(rows: list[dict]) -> dict:
    people = sorted((r for r in rows if r["party_abbr"] != "NOTA"),
                    key=lambda r: (-r["evm_votes"], r["candidate_name"]))
    if len(people) < 2:
        raise LoadRefused("fewer than two candidates")
    total = sum(r["evm_votes"] for r in rows)
    lead = people[0]["evm_votes"] - people[1]["evm_votes"]
    if lead <= POSTAL_BOUND * total:
        raise LoadRefused(f"EVM lead {lead} is within {POSTAL_BOUND:.0%} of {total} votes; "
                          "postal ballots could decide it, so the winner needs the declared result")
    return people[0]


def load_pc(cur, pc_number: int, label: str, rows: list[dict]) -> dict:
    cur.execute("SELECT pc_id FROM pc WHERE pc_number = %s", (pc_number,))
    pc = cur.fetchone()
    if pc is None:
        raise LoadRefused(f"PC {pc_number} is not in the pc table")
    cur.execute("SELECT event_id FROM election_event WHERE label = %s", (label,))
    event = cur.fetchone()
    if event is None:
        raise LoadRefused(f"no election_event {label}")
    pc_id, event_id = pc["pc_id"], event["event_id"]

    cur.execute("SELECT party_id, abbr FROM party")
    party_ids = {r["abbr"]: r["party_id"] for r in cur.fetchall()}
    unknown = sorted({r["party_abbr"] for r in rows} - party_ids.keys())
    if unknown:
        raise LoadRefused(f"parties not in the party table: {unknown}")

    winner = winner_of(rows)
    people = [r for r in rows if r["party_abbr"] != "NOTA"]

    cur.execute(
        "SELECT e.election_id, a.ac_number FROM election e JOIN ac a ON a.ac_id = e.ac_id "
        "WHERE e.event_id = %s AND a.pc_id = %s ORDER BY a.ac_number", (event_id, pc_id))
    segments = cur.fetchall()
    if not segments:
        raise LoadRefused(f"no tracked segment of PC {pc_number} has an {label} election")

    by_key = {form20_tables.name_key(r["candidate_name"]): r for r in people}
    links: list[tuple[int, str]] = []
    for seg in segments:
        cur.execute(
            "SELECT c.candidate_id, c.name_en FROM candidate c "
            "LEFT JOIN party p ON p.party_id = c.party_id "
            "WHERE c.election_id = %s AND p.abbr IS DISTINCT FROM 'NOTA'", (seg["election_id"],))
        for c in cur.fetchall():
            key = form20_tables.name_key(c["name_en"])
            if key not in by_key:
                raise LoadRefused(f"AC {seg['ac_number']} candidate {c['name_en']!r} is not in "
                                  f"the PC {pc_number} result")
            links.append((c["candidate_id"], key))

    cur.execute("UPDATE candidate SET pc_candidate_id = NULL WHERE pc_candidate_id IN "
                "(SELECT pc_candidate_id FROM pc_candidate WHERE pc_id = %s AND event_id = %s)",
                (pc_id, event_id))
    cur.execute("DELETE FROM pc_candidate WHERE pc_id = %s AND event_id = %s", (pc_id, event_id))
    ids: dict[str, int] = {}
    for r in people:
        cur.execute(
            "INSERT INTO pc_candidate (pc_id, event_id, name_en, party_id, is_winner, "
            "votes_published, source) VALUES (%s, %s, %s, %s, %s, %s, %s) "
            "RETURNING pc_candidate_id",
            (pc_id, event_id, r["candidate_name"], party_ids[r["party_abbr"]], r is winner,
             r["evm_votes"], r["source"]))
        ids[form20_tables.name_key(r["candidate_name"])] = cur.fetchone()["pc_candidate_id"]

    winner_key = form20_tables.name_key(winner["candidate_name"])
    cur.executemany(
        "UPDATE candidate SET pc_candidate_id = %s, is_winner = %s WHERE candidate_id = %s",
        [(ids[key], key == winner_key, cid) for cid, key in links])
    for seg in segments:
        cur.execute("UPDATE candidate SET is_winner = false WHERE election_id = %s "
                    "AND pc_candidate_id IS NULL", (seg["election_id"],))
        cur.execute("UPDATE election SET segment_of_pc_id = %s WHERE election_id = %s",
                    (pc_id, seg["election_id"]))
    return {"pc": pc_number, "winner": winner["candidate_name"], "candidates": len(people),
            "segments": [s["ac_number"] for s in segments], "linked": len(links)}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Load whole-PC Lok Sabha results")
    ap.add_argument("csv", nargs="?", type=Path, default=SEED_FILE)
    ap.add_argument("--dry-run", action="store_true", help="check everything, write nothing")
    args = ap.parse_args(argv)
    setup_logging()
    from common.db import connection

    try:
        with connection() as conn, conn.cursor() as cur:
            for (pc_number, label), rows in sorted(read(args.csv).items()):
                summary = load_pc(cur, pc_number, label, rows)
                log.info("PC %s %s: winner %s, %s candidates, segments %s, %s candidate rows "
                         "linked", summary["pc"], label, summary["winner"],
                         summary["candidates"], summary["segments"], summary["linked"])
            if args.dry_run:
                conn.rollback()
                log.info("dry run: nothing written")
    except LoadRefused as exc:
        log.error("refused: %s", exc)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
