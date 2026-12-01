"""Make sure the one admin account exists, is active and has the configured password (run at deploy).

    ADMIN_USERNAME=... ADMIN_PASSWORD_HASH='$2b$...' python -m scripts.ensure_admins

Only a bcrypt hash is configured, never the password. Every other admin row
(the earlier email-era admins, the original password admin) is deactivated, so
this account is the only one that can sign in and write. Rows are never deleted:
their audit trail keeps its name.
"""

from __future__ import annotations

import sys

from common.config import get_settings
from common.db import cursor
from common.logging_setup import get_logger, setup_logging

log = get_logger(__name__)


def main() -> int:
    setup_logging()
    s = get_settings()
    username, digest = s.admin_username, s.admin_password_hash
    if not username or not digest.startswith("$2"):
        log.error("ADMIN_USERNAME and a bcrypt ADMIN_PASSWORD_HASH are required; "
                  "refusing to leave the site without an admin")
        return 1
    with cursor() as cur:
        cur.execute("SELECT user_id, role FROM app_user WHERE username = %s", (username,))
        row = cur.fetchone()
        if row is None:
            cur.execute(
                "INSERT INTO app_user (phone, username, name, role, password_hash, is_active, "
                "daily_token_budget) VALUES (%s, %s, %s, 'admin', %s, true, 0) RETURNING user_id",
                (f"user:{username}", username, "Admin", digest))
            keep = cur.fetchone()["user_id"]
            log.info("admin created")
        elif row["role"] != "admin":
            log.error("ADMIN_USERNAME belongs to a %s account", row["role"])
            return 1
        else:
            keep = row["user_id"]
            cur.execute("UPDATE app_user SET password_hash = %s, is_active = true WHERE user_id = %s",
                        (digest, keep))
        cur.execute("UPDATE app_user SET is_active = false "
                    "WHERE role = 'admin' AND is_active AND user_id <> %s", (keep,))
        if cur.rowcount:
            log.info("deactivated %d other admin account(s)", cur.rowcount)
    log.info("admin ready")
    return 0


if __name__ == "__main__":
    sys.exit(main())
