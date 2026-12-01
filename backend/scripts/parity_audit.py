"""Compare what the site serves with what the database holds (read-only).

    python -m scripts.parity_audit --env-file deploy/env/api.env [--ac 32] [--json out.json]

Runs the real API in-process against the database the env file names and calls every
GET route as the anonymous public viewer and as an admin. For each route it prints the
status and the response size for both, so the differences can be checked against the
intended ones (admin pages, the caste estimate, ground reports). It also lists every
table and materialized view with its row count and flags the empty ones, because an empty
table is the usual reason a page shows nothing.

Nothing is written: only GET requests are sent, and the database connection is the
API's own role. The env file is read, never printed.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path

# A route that exists only in an admin's hands. A public 401/403 on these is the design.
ADMIN_ONLY = re.compile(r"/admin|/caste|/transfer|/scenario|/ground-reports")


def load_env(path: Path) -> None:
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        os.environ[key.strip()] = value


def walk(obj, prefix: str = ""):
    """Every APIRoute under an app, with its mounted prefix. `app.routes` is not flat: an included
    router is wrapped, so the obvious loop finds only the routes defined on the app itself."""
    from fastapi.routing import APIRoute

    for route in getattr(obj, "routes", []):
        if isinstance(route, APIRoute):
            yield prefix + route.path, route
            continue
        original = getattr(route, "original_router", None)
        if original is not None:
            context = getattr(route, "include_context", None)
            yield from walk(original, prefix + (getattr(context, "prefix", "") or ""))


def differing(a, b) -> str:
    """Top-level keys whose values differ between two JSON bodies (public vs admin)."""
    if isinstance(a, dict) and isinstance(b, dict):
        keys = sorted(k for k in set(a) | set(b) if a.get(k) != b.get(k))
        return ", ".join(keys[:6])
    return "body" if a != b else ""


def size(body) -> str:
    if isinstance(body, list):
        return f"{len(body)} rows"
    if isinstance(body, dict):
        lists = {k: len(v) for k, v in body.items() if isinstance(v, list)}
        if lists:
            return ", ".join(f"{k}={n}" for k, n in sorted(lists.items())[:4])
        return f"{len(body)} keys"
    return type(body).__name__


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--env-file", type=Path, required=True)
    ap.add_argument("--ac", type=int, action="append", help="AC number (default: every AC in /config)")
    ap.add_argument("--json", type=Path)
    args = ap.parse_args()
    load_env(args.env_file)
    os.environ["APP_ENV"] = "production"

    from fastapi.testclient import TestClient

    from api.deps import make_token
    from api.main import app
    from common.db import query, query_one

    admin = query_one("SELECT user_id, role FROM app_user WHERE role = 'admin' AND is_active ORDER BY user_id LIMIT 1")
    if admin is None:
        print("no active admin row: cannot audit the admin view", file=sys.stderr)
        return 1
    headers = {"Authorization": "Bearer " + make_token(admin["user_id"], "admin")}
    client = TestClient(app)

    print("== Tables and materialized views (empty ones are flagged) ==")
    rels = query(
        "SELECT c.relname AS name, c.relkind AS kind FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
        "WHERE n.nspname = 'public' AND c.relkind IN ('r', 'm') ORDER BY c.relkind, c.relname")
    empty = []
    for rel in rels:
        try:
            n = query_one(f'SELECT count(*) AS n FROM public."{rel["name"]}"')["n"]
        except Exception as exc:  # a relation this role cannot read is a finding, not a crash
            print(f"  {rel['name']:<40} unreadable ({type(exc).__name__})")
            continue
        flag = "  <-- EMPTY" if n == 0 else ""
        if n == 0:
            empty.append(rel["name"])
        print(f"  {'view ' if rel['kind'] == 'm' else 'table'} {rel['name']:<40} {n:>9}{flag}")

    cfg = client.get("/config").json()
    acs = args.ac or [a["ac_number"] for a in cfg["acs"]]
    rows, bad = [], []
    for ac in acs:
        params = {"ac_number": ac}
        # The election with the most booth results: the latest row by id is a municipal election with none.
        el = query_one("SELECT e.label FROM election e JOIN ac a USING (ac_id) "
                       "LEFT JOIN result_booth r ON r.election_id = e.election_id WHERE a.ac_number = %s "
                       "GROUP BY e.election_id, e.label ORDER BY count(r.*) DESC, e.election_id DESC LIMIT 1", (ac,))
        bo = query_one("SELECT b.booth_uid FROM booth b JOIN area ar ON ar.area_id = b.area_id "
                       "JOIN block bl ON bl.block_id = ar.block_id JOIN ac a ON a.ac_id = bl.ac_id "
                       "WHERE a.ac_number = %s ORDER BY b.booth_uid LIMIT 1", (ac,))
        ar = query_one("SELECT ar.area_id FROM area ar JOIN block bl ON bl.block_id = ar.block_id "
                       "JOIN ac a ON a.ac_id = bl.ac_id WHERE a.ac_number = %s ORDER BY ar.area_id LIMIT 1", (ac,))
        params.update(election_label=el["label"] if el else None, booth_uid=bo["booth_uid"] if bo else None,
                      area_id=ar["area_id"] if ar else None)
        for path, route in walk(app):
            if "GET" not in route.methods:
                continue
            if path in ("/docs", "/redoc", "/openapi.json") or path.startswith("/legacy"):
                continue
            names = re.findall(r"{(\w+)(?::\w+)?}", path)
            if any(n not in params or params[n] is None for n in names):
                if names and not all(n in params for n in names):
                    continue                      # a parameter we have no sample for
                rows.append((ac, path, "-", "-", "no sample data for a path parameter", ""))
                continue
            if not names and ac != acs[0] and "ac_number" not in path:
                continue                          # global routes once, not per AC
            url = path
            for n in names:
                url = re.sub(r"{" + n + r"(?::\w+)?}", str(params[n]), url)
            pub, adm = client.get(url), client.get(url, headers=headers)
            ps = size(pub.json()) if pub.headers.get("content-type", "").startswith("application/json") else f"{len(pub.content)} B"
            as_ = size(adm.json()) if adm.headers.get("content-type", "").startswith("application/json") else f"{len(adm.content)} B"
            expected_gap = bool(ADMIN_ONLY.search(path))
            same = pub.status_code == adm.status_code and pub.content == adm.content
            note = ""
            if pub.status_code >= 500 or adm.status_code >= 500:
                note = "SERVER ERROR"
                bad.append((ac, path, note))
            elif not expected_gap and not same:
                diff = differing(pub.json(), adm.json())
                note = f"differs in: {diff}"
                # Only the community estimate may differ between the two views.
                if not re.fullmatch(r"(caste\w*|modelled_layers|layers|sees_caste|role|name|user_id|daily_token_budget|, )*", diff):
                    bad.append((ac, path, note))
            elif expected_gap and pub.status_code == 200:
                note = "ADMIN-ONLY ROUTE SERVED TO THE PUBLIC"
                bad.append((ac, path, note))
            elif adm.status_code == 200 and ps in ("0 rows", "0 keys") and as_ == ps:
                note = "empty for everyone"
            rows.append((ac, path, pub.status_code, adm.status_code, f"{ps} | {as_}", note))

    print("\n== GET routes: public vs admin ==")
    print(f"{'AC':<4}{'route':<52}{'public':<8}{'admin':<7}size (public | admin)   note")
    for ac, path, p, a, sz, note in rows:
        print(f"{ac:<4}{path:<52}{p!s:<8}{a!s:<7}{sz}   {note}")
    print(f"\n{len(rows)} route calls, {len(empty)} empty relations, {len(bad)} problems")
    for item in bad:
        print("  PROBLEM:", item)
    if args.json:
        args.json.write_text(json.dumps({"empty": empty, "rows": rows, "problems": bad}, default=str, indent=2))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
