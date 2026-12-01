"""The deploy-time admin bootstrap and the sign-in it enables, against a real database."""
from __future__ import annotations

import pytest

from api.deps import hash_password

USERNAME = "deploy-admin"
PASSWORD = "deploy-admin-password"


@pytest.fixture()
def restore_admins(conn):
    """ensure_admins deactivates every other admin; put the shared database back afterwards."""
    before = conn.execute("SELECT user_id, is_active, password_hash FROM app_user WHERE role = 'admin'").fetchall()
    yield
    for row in before:
        conn.execute("UPDATE app_user SET is_active = %s, password_hash = %s WHERE user_id = %s",
                     (row["is_active"], row["password_hash"], row["user_id"]))
    conn.execute("DELETE FROM app_user WHERE username = %s", (USERNAME,))
    conn.commit()


def _run(monkeypatch, db_url, username=USERNAME, digest=None):
    monkeypatch.setenv("DATABASE_URL", db_url)
    monkeypatch.setenv("ADMIN_USERNAME", username)
    monkeypatch.setenv("ADMIN_PASSWORD_HASH", digest or hash_password(PASSWORD))
    from common.config import get_settings
    from common.db import close_pools
    get_settings.cache_clear()
    close_pools()
    from scripts import ensure_admins
    return ensure_admins.main()


def test_the_account_is_created_and_the_other_admins_are_switched_off(conn, db_url, monkeypatch, restore_admins):
    assert _run(monkeypatch, db_url) == 0
    rows = conn.execute("SELECT username, is_active FROM app_user WHERE role = 'admin' AND is_active").fetchall()
    assert [r["username"] for r in rows] == [USERNAME]


def test_running_it_again_changes_the_password_and_keeps_one_row(conn, db_url, monkeypatch, restore_admins):
    assert _run(monkeypatch, db_url) == 0
    assert _run(monkeypatch, db_url, digest=hash_password("a-new-password")) == 0
    rows = conn.execute("SELECT password_hash FROM app_user WHERE username = %s", (USERNAME,)).fetchall()
    assert len(rows) == 1
    from api.deps import verify_password
    assert verify_password("a-new-password", rows[0]["password_hash"])
    assert not verify_password(PASSWORD, rows[0]["password_hash"])


def test_it_refuses_to_run_without_a_hash(db_url, monkeypatch, restore_admins):
    assert _run(monkeypatch, db_url, digest="plain-text") == 1


def test_it_will_not_take_over_a_non_admin_username(conn, db_url, monkeypatch, restore_admins):
    conn.execute("INSERT INTO app_user (phone, username, name, role, password_hash, is_active) "
                 "VALUES ('94999999', %s, 'x', 'strategist', %s, true)", (USERNAME, hash_password("x")))
    conn.commit()
    assert _run(monkeypatch, db_url) == 1
