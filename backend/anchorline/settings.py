"""Process settings from environment variables, and the immutable assignment constraints.

Secrets are only ever read from the environment. Nothing here is stored in the database.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from datetime import date
from typing import Optional

# ---------------------------------------------------------------------------
# Immutable assignment constraints. No email, config row or Gemini output can change these.
# ---------------------------------------------------------------------------
PAPER_TRADING_HOST = "paper-api.alpaca.markets"
PAPER_TRADING_URL = f"https://{PAPER_TRADING_HOST}"
ALPACA_DATA_URL = "https://data.alpaca.markets"
MAX_SINGLE_STOCK_EXPOSURE_PCT = 10.0  # % of equity, hard ceiling
MAX_HOLDING_SUBSEQUENT_SESSIONS = 3  # must close by the close of the 3rd subsequent session
STARTING_EQUITY = 100_000.0
AUTHORISED_INSTRUCTION_SENDER = "squad_1@pg27.mesaschool.co"
PILOT_START = date(2026, 12, 14)
PILOT_END = date(2026, 12, 18)
COMPLETED_TRADE_TARGET = 20


@dataclass
class Settings:
    database_url: str = "sqlite:///./anchorline.db"
    alpaca_key_id: Optional[str] = None
    alpaca_secret_key: Optional[str] = None
    alpaca_base_url: str = PAPER_TRADING_URL
    alpaca_data_feed: str = "iex"
    gemini_api_key: Optional[str] = None
    gemini_model: str = "gemini-3.5-flash-lite"
    gemini_fallback_model: Optional[str] = "gemini-3.1-flash-lite"
    email_provider: str = "gmail"  # gmail (Apps Script relay) | resend
    mail_relay_secret: Optional[str] = None
    resend_api_key: Optional[str] = None
    resend_webhook_secret: Optional[str] = None
    resend_from: Optional[str] = None
    report_recipient: str = AUTHORISED_INSTRUCTION_SENDER
    alert_recipient: Optional[str] = None
    fred_api_key: Optional[str] = None
    bls_api_key: Optional[str] = None
    sec_user_agent: Optional[str] = None
    auth_secret: str = ""
    require_login: bool = False  # owner's choice (15 Dec): dashboards open without sign-in; REQUIRE_LOGIN=true restores it
    cron_secret: str = ""
    cors_origins: list = field(default_factory=lambda: ["http://localhost:3000"])
    cors_origin_regex: Optional[str] = None  # e.g. Vercel preview + production URLs
    public_base_url: str = "http://localhost:8000"
    environment: str = "development"

    @classmethod
    def from_env(cls) -> "Settings":
        e = os.environ.get
        db = e("DATABASE_URL", "sqlite:///./anchorline.db")
        if db.startswith("postgres://"):
            db = "postgresql+psycopg://" + db[len("postgres://"):]
        elif db.startswith("postgresql://"):
            db = "postgresql+psycopg://" + db[len("postgresql://"):]
        return cls(
            database_url=db,
            alpaca_key_id=e("ALPACA_API_KEY_ID"),
            alpaca_secret_key=e("ALPACA_API_SECRET_KEY"),
            alpaca_base_url=e("ALPACA_BASE_URL", PAPER_TRADING_URL),
            alpaca_data_feed=e("ALPACA_DATA_FEED", "iex"),
            gemini_api_key=e("GEMINI_API_KEY"),
            gemini_model=e("GEMINI_MODEL", "gemini-3.5-flash-lite"),
            gemini_fallback_model=e("GEMINI_FALLBACK_MODEL", "gemini-3.1-flash-lite"),
            email_provider=(e("EMAIL_PROVIDER") or "gmail").lower(),
            mail_relay_secret=e("MAIL_RELAY_SECRET"),
            resend_api_key=e("RESEND_API_KEY"),
            resend_webhook_secret=e("RESEND_WEBHOOK_SECRET"),
            resend_from=e("RESEND_FROM"),
            report_recipient=e("REPORT_RECIPIENT", AUTHORISED_INSTRUCTION_SENDER),
            alert_recipient=e("ALERT_RECIPIENT") or e("REPORT_RECIPIENT", AUTHORISED_INSTRUCTION_SENDER),
            fred_api_key=e("FRED_API_KEY"),
            bls_api_key=e("BLS_API_KEY"),
            sec_user_agent=e("SEC_USER_AGENT"),
            auth_secret=e("AUTH_SECRET", ""),
            require_login=(e("REQUIRE_LOGIN", "false").strip().lower() in ("1", "true", "yes")),
            cron_secret=e("CRON_SECRET", ""),
            cors_origins=[o.strip() for o in e("CORS_ORIGINS", "http://localhost:3000").split(",") if o.strip()],
            cors_origin_regex=e("CORS_ORIGIN_REGEX") or None,
            public_base_url=e("PUBLIC_BASE_URL", "http://localhost:8000"),
            environment=e("ENVIRONMENT", "development"),
        )


_settings: Optional[Settings] = None


def get_settings() -> Settings:
    global _settings
    if _settings is None:
        _settings = Settings.from_env()
    return _settings


def set_settings(s: Settings) -> None:
    """Used by tests."""
    global _settings
    _settings = s
