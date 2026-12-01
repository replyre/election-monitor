"""Authentication.

The site is public and read-only; nobody signs in to read it. An admin signs in
at /admin with the preset username and password (POST /auth/login) and gets an
app token; only that token can write. Failed attempts are throttled and locked.
"""

from __future__ import annotations

import secrets
import threading
import time

from fastapi import APIRouter, HTTPException, Request, status
from pydantic import BaseModel, Field

from api.deps import CurrentUser, hash_password, make_token, verify_password
from common.config import get_settings
from common.db import execute, query_one
from common.logging_setup import get_logger

log = get_logger(__name__)
router = APIRouter(prefix="/auth", tags=["auth"])


class PasswordLogin(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=128)


class Token(BaseModel):
    access_token: str
    token_type: str = "bearer"
    role: str
    name: str
    block_id: int | None = None


class _Throttle:
    """Failed sign-ins per key. An address is locked for 15 minutes after 5
    failures; a username after 20 from anywhere (higher, so a stranger cannot
    lock the admin out by guessing a few times). A success clears the keys. In memory, per worker: the web
    tier also rate-limits /api/auth/login, so this is the second layer."""

    LIMITS = {"ip": 5, "user": 20}
    WINDOW = 15 * 60

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._fails: dict[str, list[float]] = {}

    def _recent(self, key: str, now: float) -> list[float]:
        hits = [t for t in self._fails.get(key, []) if now - t < self.WINDOW]
        if hits:
            self._fails[key] = hits
        else:
            self._fails.pop(key, None)
        return hits

    def locked(self, *keys: str) -> bool:
        now = time.monotonic()
        with self._lock:
            return any(len(self._recent(k, now)) >= self.LIMITS[k.split(":", 1)[0]] for k in keys)

    def fail(self, *keys: str) -> None:
        now = time.monotonic()
        with self._lock:
            for k in keys:
                self._recent(k, now)
                self._fails.setdefault(k, []).append(now)
            if len(self._fails) > 5000:       # a flood of distinct keys must not grow memory
                self._fails.clear()

    def clear(self, *keys: str) -> None:
        with self._lock:
            for k in keys:
                self._fails.pop(k, None)


throttle = _Throttle()
# A hash to check against when the username is unknown, so the response time
# does not reveal whether it exists.
_DUMMY_HASH = hash_password("not-a-real-password-" + secrets.token_hex(8))


def _client(request: Request) -> str:
    # The proxy in front (Caddy, then nginx) sets X-Forwarded-For; nginx has
    # already replaced anything the visitor sent with the real address.
    fwd = request.headers.get("x-forwarded-for", "")
    return (fwd.split(",")[-1].strip() or (request.client.host if request.client else "?"))


@router.post("/login", response_model=Token)
def login(body: PasswordLogin, request: Request) -> Token:
    """Admin sign-in with the preset username and password.

    The only account that can write. Everything else (the public viewer) is
    read-only. The same generic message is returned for an unknown user, a
    wrong password and an inactive account.
    """
    username = body.username.strip()
    ip_key, user_key = f"ip:{_client(request)}", f"user:{username.lower()}"
    if throttle.locked(ip_key, user_key):
        log.warning("admin sign-in locked out")
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS,
                            "Too many failed attempts. Try again in 15 minutes.")
    # Production signs in admins only. The test suites sign in as one user per role.
    user = query_one(
        "SELECT user_id, name, role, block_id, password_hash FROM app_user "
        "WHERE username = %s AND is_active AND (role = 'admin' OR NOT %s)",
        (username, get_settings().is_production))
    ok = verify_password(body.password, user["password_hash"] if user else _DUMMY_HASH)
    if user is None or not ok:
        throttle.fail(ip_key, user_key)
        log.warning("failed admin sign-in")
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Incorrect username or password")
    throttle.clear(ip_key, user_key)
    execute("UPDATE app_user SET last_login_at = now() WHERE user_id = %s", (user["user_id"],))
    log.info("admin signed in (user_id=%s)", user["user_id"])
    return Token(access_token=make_token(user["user_id"], user["role"], get_settings().admin_token_ttl_minutes),
                 role=user["role"], name=user["name"], block_id=user["block_id"])


@router.get("/me")
def me(user: CurrentUser) -> dict:
    return {
        "user_id": user.user_id, "name": user.name, "role": user.role,
        "block_id": user.block_id, "sees_caste": user.sees_caste,
        "daily_token_budget": user.daily_token_budget,
    }
