"""POST /auth/login: the preset admin signs in; everyone else, and every wrong guess, is refused."""
from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from api import deps
from api.routers import auth

PASSWORD = "a-test-password"
ADMIN = {"user_id": 7, "name": "Admin", "role": "admin", "block_id": None,
         "password_hash": deps.hash_password(PASSWORD)}


@pytest.fixture()
def client(monkeypatch):
    monkeypatch.setenv("JWT_SECRET", "unit-test-secret-" + "k" * 32)
    from common.config import get_settings
    get_settings.cache_clear()
    seen: list[tuple] = []

    def fake_query_one(sql, params=()):
        seen.append(params)
        return ADMIN if params and params[0] == "admin-user" else None

    monkeypatch.setattr(auth, "query_one", fake_query_one)
    monkeypatch.setattr(auth, "execute", lambda *a, **k: None)
    auth.throttle._fails.clear()
    app = FastAPI()
    app.include_router(auth.router)
    yield TestClient(app)
    get_settings.cache_clear()


def _login(c, user="admin-user", pw=PASSWORD, ip="1.1.1.1"):
    return c.post("/auth/login", json={"username": user, "password": pw},
                  headers={"X-Forwarded-For": ip})


def test_the_admin_gets_a_token_that_names_the_admin_role(client):
    r = _login(client)
    assert r.status_code == 200 and r.json()["role"] == "admin"
    import jwt

    from common.config import get_settings
    claims = jwt.decode(r.json()["access_token"], get_settings().jwt_secret, algorithms=["HS256"])
    assert claims["sub"] == "7" and claims["role"] == "admin"


def test_a_wrong_password_and_an_unknown_user_get_the_same_answer(client):
    a, b = _login(client, pw="wrong"), _login(client, user="nobody")
    assert a.status_code == b.status_code == 401 and a.json() == b.json()


def test_five_failures_lock_the_address_even_for_the_right_password(client):
    for _ in range(5):
        assert _login(client, pw="wrong", ip="9.9.9.9").status_code == 401
    assert _login(client, ip="9.9.9.9").status_code == 429
    assert _login(client, ip="8.8.8.8").status_code == 200   # another address is unaffected


def test_a_stranger_guessing_from_many_addresses_hits_the_username_cap(client):
    for i in range(20):
        assert _login(client, pw="wrong", ip=f"10.0.0.{i}").status_code == 401
    assert _login(client, ip="10.0.9.9").status_code == 429


def test_a_success_clears_earlier_failures(client):
    for _ in range(3):
        _login(client, pw="wrong")
    assert _login(client).status_code == 200
    for _ in range(3):
        _login(client, pw="wrong")
    assert _login(client).status_code == 200


def test_the_production_lookup_is_limited_to_admins(client, monkeypatch):
    monkeypatch.setenv("APP_ENV", "production")
    from common.config import get_settings
    get_settings.cache_clear()
    captured = {}
    monkeypatch.setattr(auth, "query_one", lambda sql, params=(): captured.update(p=params))
    _login(client)
    assert captured["p"][1] is True
