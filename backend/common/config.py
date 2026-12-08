"""Configuration loaded from environment (see .env.example).

Deliberately dependency-free: the worker image does not install
pydantic-settings, and every container reads the same variables.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path


def _env(key: str, default: str = "") -> str:
    return os.environ.get(key, default).strip()


def _env_int(key: str, default: int) -> int:
    raw = _env(key)
    try:
        return int(raw) if raw else default
    except ValueError:
        return default


def _env_float(key: str, default: float) -> float:
    raw = _env(key)
    try:
        return float(raw) if raw else default
    except ValueError:
        return default


def _env_bool(key: str, default: bool = False) -> bool:
    raw = _env(key).lower()
    if not raw:
        return default
    return raw in {"1", "true", "yes", "on"}


def _env_list(key: str, default: str = "") -> list[str]:
    raw = _env(key, default)
    return [p.strip() for p in raw.split(",") if p.strip()]


# Values .env.example ships as placeholders. A secret equal to any of these is
# treated as unset - an operator who copies the example file and misses a line
# must not get a running system (audit E1). Lower-cased for comparison.
PLACEHOLDER_SECRETS = frozenset({
    "change-me-64-random-hex",
    "change-me-strong",
    "change-me-ro",
    "change-me",
    "changeme",
    "secret",
    "password",
    "your-secret-here",
    "todo",
})


# source_doc.kind values, mirroring the CHECK constraint in
# db/migrations/0008_ops.sql. Each may have its own storage backend.
DOC_KINDS = (
    "form20",
    "roll_mother",
    "roll_supplement",
    "ps_list",
    "sec_result",
    "census",
    "other",
)


# Default model per provider when NEWS_LLM_MODEL is unset. Grok has none: pick
# the model deliberately when the paid key arrives.
NEWS_LLM_DEFAULT_MODEL = {"gemini": "gemini-3.5-flash-lite", "grok": "grok-4.20-0309-non-reasoning", "openai_compat": ""}
NEWS_LLM_KEY_VARS = {
    # Linux env names are case-sensitive; backend/.env spells this one
    # Gemini_API_KEY.
    "gemini": ("GEMINI_API_KEY", "Gemini_API_KEY", "GOOGLE_API_KEY"),
    "grok": ("XAI_API_KEY", "GROK_API_KEY", "Grok_API_KEY"),
    "openai_compat": (),
}


def _news_llm_settings() -> dict:
    """Which LLM the news jobs use. NEWS_LLM_PROVIDER picks one; unset, the
    first provider with a key wins, and with no key it is "off"."""
    provider = _env("NEWS_LLM_PROVIDER").lower()
    if not provider:
        provider = next((p for p, names in NEWS_LLM_KEY_VARS.items()
                         if any(_env(n) for n in names)), "off")
    key = _env("NEWS_LLM_API_KEY") or next(
        (_env(n) for n in NEWS_LLM_KEY_VARS.get(provider, ()) if _env(n)), "")
    return {
        "news_llm_provider": provider,
        "news_llm_model": _env("NEWS_LLM_MODEL") or NEWS_LLM_DEFAULT_MODEL.get(provider, ""),
        "news_llm_api_key": key,
        "news_llm_base_url": _env("NEWS_LLM_BASE_URL").rstrip("/"),
        "news_llm_daily_cap": _env_int("NEWS_LLM_DAILY_CAP", 150),
        "news_llm_batch_size": max(1, _env_int("NEWS_LLM_BATCH_SIZE", 25)),
        "news_llm_pause_seconds": _env_float("NEWS_LLM_PAUSE_SECONDS", 5.0),
        "news_llm_timeout": _env_int("NEWS_LLM_TIMEOUT", 60),
        "news_brief_min_relevance": _env_float("NEWS_BRIEF_MIN_RELEVANCE", 0.4),
    }


def _env_storage_by_kind() -> dict[str, str]:
    """STORAGE_BACKEND_FORM20=s3, STORAGE_BACKEND_ROLL_MOTHER=local, and so on.

    One variable per kind rather than a parsed mapping string: a typo in
    'form20:s3,roll_mother:local' is easy to make and silently drops a rule,
    whereas a misspelt variable name simply does not apply and the default
    stands. Only non-empty values are returned so an unset variable does not
    mask STORAGE_BACKEND.
    """
    resolved: dict[str, str] = {}
    for kind in DOC_KINDS:
        value = _env(f"STORAGE_BACKEND_{kind.upper()}").lower()
        if value:
            resolved[kind] = value
    return resolved


@dataclass(frozen=True)
class Prices:
    """USD per million tokens. Re-check platform.claude.com/docs before budgeting."""

    haiku_in: float = 1.00
    haiku_out: float = 5.00
    sonnet_in: float = 2.00
    sonnet_out: float = 10.00
    cache_read_multiplier: float = 0.10
    cache_write_multiplier: float = 1.25
    batch_discount: float = 0.50


@dataclass(frozen=True)
class Settings:
    # Deployment. "production" turns off the interactive API docs and the
    # OpenAPI schema, which would otherwise map every route for an attacker.
    app_env: str = "development"

    # Database
    database_url: str = ""
    db_pool_min: int = 1
    db_pool_max: int = 4
    # Constituency rows change only through migrations and seeds; production
    # keeps them in memory this long rather than reading one per request.
    ac_cache_seconds: int = 0

    # Auth
    jwt_secret: str = ""
    jwt_algorithm: str = "HS256"
    jwt_ttl_minutes: int = 720
    auth_mode: str = "password"
    app_username: str = ""
    app_password: str = ""
    # Off in production: only APP_USERNAME may sign in. The test suites turn it
    # on to sign in as one user per role.
    allow_multi_user: bool = False
    # Admins sign in through Cloudflare Access (an email one-time code at the
    # edge); /auth/access exchanges its signed assertion for an app token.
    cf_access_team_domain: str = ""
    cf_access_aud: str = ""
    admin_token_ttl_minutes: int = 120
    # Where admins sign in (the Access-protected hostname); the public header
    # links to it. Empty hides the link.
    admin_url: str = ""
    # Created or re-activated at deploy; the rest are managed in the app.
    bootstrap_admin_emails: list[str] = field(default_factory=list)
    cors_origins: list[str] = field(default_factory=list)

    # Anthropic
    anthropic_api_key: str = ""
    model_router: str = "claude-haiku-4-5"
    model_lookup: str = "claude-haiku-4-5"
    model_analysis: str = "claude-sonnet-5"
    model_label: str = "claude-haiku-4-5"
    analysis_effort: str = "low"

    # Budgets
    monthly_cap_usd: float = 120.0
    degrade_at_pct: int = 80
    default_daily_token_budget: int = 150_000
    block_role_daily_token_budget: int = 60_000
    prices: Prices = field(default_factory=Prices)

    # Embeddings
    embed_model: str = "intfloat/multilingual-e5-small"
    embed_dim: int = 384
    embed_device: str = "cpu"

    # Paths
    raw_dir: Path = Path("raw")
    ocr_dir: Path = Path("ocr")
    backup_dir: Path = Path("backups")

    # Document storage (common/storage.py). `storage_backend` is the default;
    # `storage_backend_by_kind` overrides it per source_doc.kind, which is how
    # Form 20 goes to object storage while electoral rolls stay on this host.
    # Roll kinds are refused a remote backend regardless of what is set here -
    # the invariant lives in storage.assert_local_only, not in configuration.
    storage_backend: str = "local"
    storage_backend_by_kind: dict[str, str] = field(default_factory=dict)
    s3_endpoint: str = ""
    s3_bucket: str = ""
    s3_access_key: str = ""
    s3_secret_key: str = ""
    s3_region: str = ""
    s3_prefix: str = ""

    # Ingestion
    # C13: keep the auditable original. The old default deleted the source
    # roll PDF while extract_pdf's page cache kept its full text on disk, so
    # the system destroyed the evidence and retained the personal data.
    retain_raw_rolls: bool = True
    ocr_min_confidence: int = 70
    pdf_text_min_chars: int = 40
    tesseract_langs: str = "hin+eng"
    nominatim_user_agent: str = "giridih-monitor/1.0"
    nominatim_rps: float = 1.0
    ceo_base: str = "https://ceo.jharkhand.gov.in"
    sec_base: str = "https://jharkhandsec.gov.in"

    # News
    news_user_agent: str = "giridih-monitor/1.0"
    news_timeout: int = 20
    news_max_items: int = 300

    # News LLM (news/llm.py): labels and briefings. Provider-neutral - which
    # service, model and key are settings, so moving from a free test key to a
    # paid one is an env change. "off" leaves the keyword labels in place.
    news_llm_provider: str = "off"  # gemini | grok | openai_compat | off
    news_llm_model: str = ""
    news_llm_api_key: str = ""
    news_llm_base_url: str = ""
    news_llm_daily_cap: int = 150
    news_llm_batch_size: int = 25
    news_llm_pause_seconds: float = 5.0
    news_llm_timeout: int = 60
    news_brief_min_relevance: float = 0.4

    # Ops
    log_level: str = "INFO"
    prompt_retention_days: int = 7
    backup_retention_days: int = 14
    tz: str = "Asia/Kolkata"

    @property
    def is_production(self) -> bool:
        return self.app_env == "production"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings(
        app_env=_env("APP_ENV", "development").lower(),
        database_url=_env("DATABASE_URL"),
        db_pool_min=_env_int("DB_POOL_MIN", 1),
        db_pool_max=_env_int("DB_POOL_MAX", 4),
        ac_cache_seconds=_env_int("AC_CACHE_SECONDS", 0),
        jwt_secret=_env("JWT_SECRET"),
        jwt_algorithm=_env("JWT_ALGORITHM", "HS256"),
        jwt_ttl_minutes=_env_int("JWT_TTL_MINUTES", 720),
        auth_mode=_env("AUTH_MODE", "password"),
        app_username=_env("APP_USERNAME"),
        app_password=_env("APP_PASSWORD"),
        allow_multi_user=_env_bool("ALLOW_MULTI_USER", False),
        cf_access_team_domain=_env("CF_ACCESS_TEAM_DOMAIN"),
        cf_access_aud=_env("CF_ACCESS_AUD"),
        admin_token_ttl_minutes=_env_int("ADMIN_TOKEN_TTL_MINUTES", 120),
        admin_url=_env("ADMIN_URL").rstrip("/"),
        bootstrap_admin_emails=[e.lower() for e in _env_list("BOOTSTRAP_ADMIN_EMAILS")],
        cors_origins=_env_list("API_CORS_ORIGINS", "http://localhost:5173"),
        anthropic_api_key=_env("ANTHROPIC_API_KEY"),
        model_router=_env("MODEL_ROUTER", "claude-haiku-4-5"),
        model_lookup=_env("MODEL_LOOKUP", "claude-haiku-4-5"),
        model_analysis=_env("MODEL_ANALYSIS", "claude-sonnet-5"),
        model_label=_env("MODEL_LABEL", "claude-haiku-4-5"),
        analysis_effort=_env("ANALYSIS_EFFORT", "low"),
        monthly_cap_usd=_env_float("LLM_MONTHLY_CAP_USD", 120.0),
        degrade_at_pct=_env_int("LLM_DEGRADE_AT_PCT", 80),
        default_daily_token_budget=_env_int("DEFAULT_DAILY_TOKEN_BUDGET", 150_000),
        block_role_daily_token_budget=_env_int("BLOCK_ROLE_DAILY_TOKEN_BUDGET", 60_000),
        prices=Prices(
            haiku_in=_env_float("PRICE_HAIKU_IN", 1.00),
            haiku_out=_env_float("PRICE_HAIKU_OUT", 5.00),
            sonnet_in=_env_float("PRICE_SONNET_IN", 2.00),
            sonnet_out=_env_float("PRICE_SONNET_OUT", 10.00),
            cache_read_multiplier=_env_float("CACHE_READ_MULTIPLIER", 0.10),
            batch_discount=_env_float("BATCH_DISCOUNT", 0.50),
        ),
        embed_model=_env("EMBED_MODEL", "intfloat/multilingual-e5-small"),
        embed_dim=_env_int("EMBED_DIM", 384),
        embed_device=_env("EMBED_DEVICE", "cpu"),
        raw_dir=Path(_env("RAW_DIR", "raw")),
        ocr_dir=Path(_env("OCR_DIR", "ocr")),
        backup_dir=Path(_env("BACKUP_DIR", "backups")),
        storage_backend=_env("STORAGE_BACKEND", "local").lower(),
        storage_backend_by_kind=_env_storage_by_kind(),
        s3_endpoint=_env("S3_ENDPOINT"),
        s3_bucket=_env("S3_BUCKET"),
        s3_access_key=_env("S3_ACCESS_KEY"),
        s3_secret_key=_env("S3_SECRET_KEY"),
        s3_region=_env("S3_REGION"),
        s3_prefix=_env("S3_PREFIX"),
        retain_raw_rolls=_env_bool("RETAIN_RAW_ROLLS", True),
        ocr_min_confidence=_env_int("OCR_MIN_CONFIDENCE", 70),
        pdf_text_min_chars=_env_int("PDF_TEXT_MIN_CHARS", 40),
        tesseract_langs=_env("TESSERACT_LANGS", "hin+eng"),
        nominatim_user_agent=_env("NOMINATIM_USER_AGENT", "giridih-monitor/1.0"),
        nominatim_rps=_env_float("NOMINATIM_RPS", 1.0),
        ceo_base=_env("CEO_JHARKHAND_BASE", "https://ceo.jharkhand.gov.in"),
        sec_base=_env("SEC_JHARKHAND_BASE", "https://jharkhandsec.gov.in"),
        news_user_agent=_env("NEWS_USER_AGENT", "giridih-monitor/1.0"),
        news_timeout=_env_int("NEWS_CRAWL_TIMEOUT", 20),
        news_max_items=_env_int("NEWS_MAX_ITEMS_PER_RUN", 300),
        **_news_llm_settings(),
        log_level=_env("LOG_LEVEL", "INFO"),
        prompt_retention_days=_env_int("PROMPT_RETENTION_DAYS", 7),
        backup_retention_days=_env_int("BACKUP_RETENTION_DAYS", 14),
        tz=_env("TZ", "Asia/Kolkata"),
    )
