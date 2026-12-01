"""Build db/seed/form20/pc_ls2024_results.csv: each Lok Sabha seat's result, whole PC.

    python scripts/build_pc_results.py            # rewrite the file
    python scripts/build_pc_results.py --check    # exit 1 if it is stale

The segment workbooks in db/seed/form20/ cover only the six assembly segments
this project tracks. A Lok Sabha seat is decided over all six segments of its
PC, so the winner and the deposit rule need the other segments too. Their
Form 20s (CEO Jharkhand, https://ceo.jharkhand.gov.in/AllForm20LS2024/<ac>.pdf,
converted with scripts/form20_pdf_to_xlsx.py) are in db/seed/form20/pc_segments/
as ac<NN>_ls2024_form20.xlsx; they are not loaded booth by booth.

Every workbook must pass form20_tables.problems(), and every segment of a PC
must list the same candidates, or nothing is written. The figures are EVM votes
summed over the six segments. Postal ballots are counted for the whole PC and
no segment Form 20 prints them, so they are not in this file.
"""

from __future__ import annotations

import argparse
import csv
import io
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from ingest import form20_tables  # noqa: E402

SEED = Path(__file__).resolve().parents[1] / "db" / "seed"
FORM20 = SEED / "form20"
SEGMENT_DIR = FORM20 / "pc_segments"
OUT = FORM20 / "pc_ls2024_results.csv"
ELECTION = "LS-2024"
HEADER = ["pc_number", "pc_name", "election_label", "candidate_name", "party_abbr",
          "evm_votes", "segments", "source"]

# Assembly segments of each PC (Delimitation Order 2008).
PCS: dict[int, tuple[str, list[int]]] = {
    5: ("Kodarma", [19, 20, 28, 29, 30, 31]),
    6: ("Giridih", [32, 33, 34, 35, 42, 43]),
    8: ("Ranchi", [50, 61, 62, 63, 64, 65]),
}
SOURCE = ("ECI Form 20 (CEO Jharkhand AllForm20LS2024), EVM votes summed over ACs {acs}; "
          "postal ballots not included")


def _tracked() -> dict[int, Path]:
    with (SEED / "ac.csv").open(encoding="utf-8") as fh:
        names = {int(r["ac_number"]): r["name_en"].lower() for r in csv.DictReader(fh)}
    out = {}
    for ac, name in names.items():
        path = FORM20 / f"{name}_ls2024_form20.xlsx"
        if path.is_file():
            out[ac] = path
    return out


def workbook(ac: int, tracked: dict[int, Path]) -> Path:
    path = tracked.get(ac) or SEGMENT_DIR / f"ac{ac:02d}_ls2024_form20.xlsx"
    if not path.is_file():
        raise SystemExit(f"AC {ac}: no LS-2024 workbook ({path})")
    return path


def parties() -> dict[str, str]:
    with (FORM20 / "candidate_parties.csv").open(encoding="utf-8") as fh:
        return {form20_tables.name_key(r["candidate"]): r["party_abbr"]
                for r in csv.DictReader(fh) if r["election"] == ELECTION}


def rows() -> list[dict]:
    tracked = _tracked()
    known = parties()
    out = []
    for pc_number, (pc_name, acs) in PCS.items():
        totals: dict[str, int] = {}
        names: dict[str, str] = {}
        nota = 0
        first_keys = None
        for ac in acs:
            path = workbook(ac, tracked)
            table = form20_tables.read(path)
            bad = form20_tables.problems(table)
            if bad:
                raise SystemExit(f"{path.name} fails its integrity checks: {bad[:5]}")
            keys = {form20_tables.name_key(c) for c in table.candidates}
            if first_keys is None:
                first_keys = keys
            elif keys != first_keys:
                raise SystemExit(f"PC {pc_number}: AC {ac} candidates differ from AC {acs[0]}: "
                                 f"{sorted(keys ^ first_keys)}")
            for name, votes in zip(table.candidates, table.evm.votes, strict=True):
                key = form20_tables.name_key(name)
                totals[key] = totals.get(key, 0) + votes
                names.setdefault(key, form20_tables.display_name(name))
            nota += table.evm.nota
        source = SOURCE.format(acs=", ".join(str(a) for a in acs))
        for key in sorted(totals, key=lambda k: (-totals[k], k)):
            out.append({"pc_number": pc_number, "pc_name": pc_name, "election_label": ELECTION,
                        "candidate_name": names[key], "party_abbr": known.get(key, "UNK"),
                        "evm_votes": totals[key], "segments": len(acs), "source": source})
        out.append({"pc_number": pc_number, "pc_name": pc_name, "election_label": ELECTION,
                    "candidate_name": "NOTA", "party_abbr": "NOTA", "evm_votes": nota,
                    "segments": len(acs), "source": source})
    return out


def render(data: list[dict]) -> str:
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=HEADER, lineterminator="\n")
    writer.writeheader()
    writer.writerows(data)
    return buf.getvalue()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--check", action="store_true", help="exit 1 if the file is stale")
    args = ap.parse_args(argv)
    text = render(rows())
    if args.check:
        current = OUT.read_text(encoding="utf-8") if OUT.is_file() else ""
        if current != text:
            print(f"{OUT.name} is stale; run python scripts/build_pc_results.py")
            return 1
        return 0
    OUT.write_text(text, encoding="utf-8")
    print(f"wrote {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
