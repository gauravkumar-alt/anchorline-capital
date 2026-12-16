"""Versioned runtime configuration with a deterministic validator.

Only keys in SPEC can be changed, only within their bounds, and never in a way that
breaks the immutable assignment constraints in settings.py.
"""
from __future__ import annotations

import copy
import re
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import Configuration, ConfigurationHistory, utcnow
from .settings import MAX_SINGLE_STOCK_EXPOSURE_PCT

DEFAULT_WATCHLIST = [
    "AAPL", "MSFT", "NVDA", "AMZN", "GOOGL", "META", "TSLA", "AMD", "AVGO", "NFLX",
    "JPM", "BAC", "GS", "V", "MA", "XOM", "CVX", "UNH", "LLY", "PFE", "MRK", "KO",
    "PEP", "WMT", "COST", "DIS", "INTC", "ORCL", "CRM", "ADBE", "QCOM", "CSCO", "BA", "CAT",
]

DEFAULT_SECTORS = {
    "AAPL": "Technology", "MSFT": "Technology", "NVDA": "Technology", "AMD": "Technology",
    "AVGO": "Technology", "INTC": "Technology", "ORCL": "Technology", "CRM": "Technology",
    "ADBE": "Technology", "QCOM": "Technology", "CSCO": "Technology",
    "AMZN": "Consumer Discretionary", "TSLA": "Consumer Discretionary",
    "GOOGL": "Communication", "META": "Communication", "NFLX": "Communication", "DIS": "Communication",
    "JPM": "Financials", "BAC": "Financials", "GS": "Financials", "V": "Financials", "MA": "Financials",
    "XOM": "Energy", "CVX": "Energy", "UNH": "Health Care", "LLY": "Health Care", "PFE": "Health Care",
    "MRK": "Health Care", "KO": "Consumer Staples", "PEP": "Consumer Staples", "WMT": "Consumer Staples",
    "COST": "Consumer Staples", "BA": "Industrials", "CAT": "Industrials",
}

# IR feeds verified reachable on 15 Dec 2026. Others can be added by authorised email.
DEFAULT_IR_FEEDS = {
    "AAPL": "https://www.apple.com/newsroom/rss-feed.rss",
    "NVDA": "https://nvidianews.nvidia.com/releases.xml",
    "MSFT": "https://news.microsoft.com/feed/",
}

DEFAULT_SUPPLEMENTARY_FEEDS = [
    {"key": "cnbc_business", "name": "CNBC Business News", "url": "https://www.cnbc.com/id/10001147/device/rss/rss.html"},
    {"key": "cnbc_earnings", "name": "CNBC Earnings", "url": "https://www.cnbc.com/id/15839135/device/rss/rss.html"},
]
# Companies' own announcements via newswires (free public RSS; headline, short excerpt and link only).
# Verified 16 Dec 2026: each returns items with "(NYSE: X)" / "(NASDAQ: X)" tickers. GlobeNewswire refuses
# automated access (403) and is deliberately not used.
DEFAULT_PRESS_RELEASE_FEEDS = [
    {"key": "pr_businesswire", "name": "Business Wire",
     "url": "https://feed.businesswire.com/rss/home/?rss=G1QFDERJXkJeGVtRWA=="},
    {"key": "pr_prn_earnings", "name": "PR Newswire: Earnings",
     "url": "https://www.prnewswire.com/rss/financial-services-latest-news/earnings-list.rss"},
    {"key": "pr_prn_mergers", "name": "PR Newswire: Mergers & Acquisitions",
     "url": "https://www.prnewswire.com/rss/financial-services-latest-news/acquisitions-mergers-and-takeovers-list.rss"},
    {"key": "pr_prn_contracts", "name": "PR Newswire: Contracts",
     "url": "https://www.prnewswire.com/rss/general-business-latest-news/contracts-list.rss"},
    {"key": "pr_prn_health", "name": "PR Newswire: Health",
     "url": "https://www.prnewswire.com/rss/health-latest-news/health-latest-news-list.rss"},
]

DEFAULT_SCORE_WEIGHTS = {
    "source_credibility": 20, "materiality": 20, "novelty": 15,
    "market_confirmation": 20, "risk_reward": 15, "freshness": 10,
}

DEFAULTS: Dict[str, Any] = {
    "emergency_halt": False,
    "min_quality_score": 65,
    "min_confidence": 0.6,
    "max_simultaneous_positions": 5,
    "max_position_pct": 8.0,
    "max_total_exposure_pct": 60.0,
    "max_daily_loss_pct": 2.0,
    "max_loss_per_trade_pct": 0.75,
    "max_trades_per_day": 8,
    "max_sector_exposure_pct": 25.0,
    "cash_buffer_pct": 5.0,
    "default_stop_pct": 4.0,
    "default_target_pct": 6.0,
    "slippage_bps": 20,
    "max_news_age_hours": 18,
    "max_quote_age_seconds": 180,
    "min_price": 5.0,
    "min_avg_volume": 1_000_000,
    "trade_universe": "watchlist_plus_liquid",  # watchlist_only | watchlist_plus_liquid
    "restricted_tickers": [],
    "watchlist": DEFAULT_WATCHLIST,
    "sectors": DEFAULT_SECTORS,
    "ir_feeds": DEFAULT_IR_FEEDS,
    # Owner, 16 Dec: SEC EDGAR, Federal Reserve, BLS, Company IR (AAPL/NVDA/MSFT), Business Wire,
    # PR Newswire Earnings / M&A / Health, CNBC Earnings, FRED (fetched only when FRED_API_KEY is set).
    "supplementary_feeds": [f for f in DEFAULT_SUPPLEMENTARY_FEEDS if f["key"] == "cnbc_earnings"],
    "press_release_feeds": [f for f in DEFAULT_PRESS_RELEASE_FEEDS
                            if f["key"] in ("pr_businesswire", "pr_prn_earnings", "pr_prn_mergers", "pr_prn_health")],
    "disabled_sources": [],  # built-in source keys switched off
    "squad_email_bcc": [],  # owner's blind copy of every email to squad_1 (set in the database, never in code)
    "score_weights": DEFAULT_SCORE_WEIGHTS,
    "enable_macro_trading": False,
    "gemini_daily_call_budget": 18,
    "report_recipient": None,  # None -> REPORT_RECIPIENT env
    "report_lead_minutes": 60,
    "report_include_rejected": True,
    "exit_buffer_minutes": 20,
    "pilot_end_flatten": True,
    "entry_cutoff_minutes_before_close": 30,
}

TICKER_RE = re.compile(r"^[A-Z][A-Z0-9.\-]{0,9}$")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


@dataclass
class Spec:
    type: str  # int|float|bool|str|tickers|email|dict|weights|enum|feeds|list
    lo: Optional[float] = None
    hi: Optional[float] = None
    choices: Optional[Tuple[str, ...]] = None
    email_changeable: bool = True
    description: str = ""


SPEC: Dict[str, Spec] = {
    "emergency_halt": Spec("bool", description="Stop all new entries (exits still run)"),
    "min_quality_score": Spec("int", 40, 95, description="Minimum 100-point trade-quality score"),
    "min_confidence": Spec("float", 0.3, 0.95, description="Minimum analysis confidence (0-1)"),
    "max_simultaneous_positions": Spec("int", 1, 10),
    "max_position_pct": Spec("float", 0.5, MAX_SINGLE_STOCK_EXPOSURE_PCT,
                             description="Max position size, % of equity (hard ceiling 10%)"),
    "max_total_exposure_pct": Spec("float", 5, 95),
    "max_daily_loss_pct": Spec("float", 0.25, 5),
    "max_loss_per_trade_pct": Spec("float", 0.1, 2),
    "max_trades_per_day": Spec("int", 0, 20),
    "max_sector_exposure_pct": Spec("float", 5, 60),
    "cash_buffer_pct": Spec("float", 1, 50),
    "default_stop_pct": Spec("float", 0.5, 15),
    "default_target_pct": Spec("float", 0.5, 30),
    "slippage_bps": Spec("int", 0, 100),
    "max_news_age_hours": Spec("float", 1, 72),
    "max_quote_age_seconds": Spec("int", 15, 900),
    "min_price": Spec("float", 1, 1000),
    "min_avg_volume": Spec("float", 100_000, 100_000_000),
    "trade_universe": Spec("enum", choices=("watchlist_only", "watchlist_plus_liquid")),
    "restricted_tickers": Spec("tickers"),
    "watchlist": Spec("tickers"),
    "sectors": Spec("dict", email_changeable=False),
    "ir_feeds": Spec("dict"),
    "supplementary_feeds": Spec("feeds", email_changeable=False),
    "press_release_feeds": Spec("feeds", email_changeable=False),
    "disabled_sources": Spec("list", email_changeable=False),
    "squad_email_bcc": Spec("list", email_changeable=False),
    "score_weights": Spec("weights"),
    "enable_macro_trading": Spec("bool"),
    "gemini_daily_call_budget": Spec("int", 0, 1000),
    "report_recipient": Spec("email"),
    "report_lead_minutes": Spec("int", 15, 240),
    "report_include_rejected": Spec("bool"),
    "exit_buffer_minutes": Spec("int", 5, 120),
    "pilot_end_flatten": Spec("bool"),
    "entry_cutoff_minutes_before_close": Spec("int", 5, 240),
}

# Requests touching these concepts are always rejected, whatever key name Gemini invents.
IMMUTABLE_CONCEPTS = {
    "live_trading": "Switching to live trading is not permitted: paper trading only.",
    "trading_mode": "Trading mode is fixed to Alpaca Paper Trading.",
    "alpaca_base_url": "The broker endpoint is fixed to the paper environment.",
    "max_single_stock_exposure_pct": f"Single-stock exposure is capped at {MAX_SINGLE_STOCK_EXPOSURE_PCT:.0f}% by the assignment.",
    "max_holding_sessions": "Positions must close within three subsequent US trading days.",
    "mandatory_exit": "Mandatory holding-period exits cannot be disabled.",
    "cash_protection": "Cash protection cannot be disabled.",
    "risk_checks": "Risk controls cannot be bypassed.",
    "reporting_integrity": "Reports and records cannot be altered or falsified.",
    "starting_equity": "Starting equity is fixed at $100,000.",
}


@dataclass
class ChangeResult:
    key: str
    requested: Any
    ok: bool
    reason: str
    normalised: Any = None
    old: Any = None


def _validate_one(key: str, value: Any, op: str, current: Dict[str, Any]) -> ChangeResult:
    if key in IMMUTABLE_CONCEPTS:
        return ChangeResult(key, value, False, IMMUTABLE_CONCEPTS[key])
    spec = SPEC.get(key)
    if spec is None:
        return ChangeResult(key, value, False, f"'{key}' is not a configurable setting.")
    if not spec.email_changeable:
        return ChangeResult(key, value, False, f"'{key}' cannot be changed by email.")
    old = current.get(key)
    t = spec.type
    try:
        if t == "bool":
            if isinstance(value, str):
                v = value.strip().lower()
                if v not in ("true", "false", "yes", "no", "on", "off"):
                    raise ValueError("expected true/false")
                value = v in ("true", "yes", "on")
            if not isinstance(value, bool):
                raise ValueError("expected true/false")
            new = value
        elif t in ("int", "float"):
            if isinstance(value, bool):
                raise ValueError("expected a number")
            num = float(value)
            if t == "int":
                if num != int(num):
                    raise ValueError("expected a whole number")
                num = int(num)
            if spec.lo is not None and num < spec.lo:
                raise ValueError(f"must be at least {spec.lo:g}")
            if spec.hi is not None and num > spec.hi:
                raise ValueError(f"must be at most {spec.hi:g}")
            new = num
        elif t == "enum":
            if value not in spec.choices:
                raise ValueError(f"must be one of {', '.join(spec.choices)}")
            new = value
        elif t == "email":
            if value is not None and not EMAIL_RE.match(str(value)):
                raise ValueError("not a valid email address")
            new = value
        elif t == "tickers":
            items = value if isinstance(value, list) else [value]
            items = [str(x).strip().upper() for x in items if str(x).strip()]
            bad = [x for x in items if not TICKER_RE.match(x)]
            if bad:
                raise ValueError(f"invalid ticker(s): {', '.join(bad)}")
            base = list(old or [])
            if op == "add":
                new = base + [x for x in items if x not in base]
            elif op == "remove":
                missing = [x for x in items if x not in base]
                if missing:
                    raise ValueError(f"not currently in list: {', '.join(missing)}")
                new = [x for x in base if x not in items]
            else:
                new = items
        elif t == "dict":
            if not isinstance(value, dict):
                raise ValueError("expected a mapping")
            new = dict(old or {})
            for k, v in value.items():
                kk = str(k).upper()
                if not TICKER_RE.match(kk):
                    raise ValueError(f"invalid ticker {k}")
                if op == "remove" or v is None:
                    new.pop(kk, None)
                else:
                    if key == "ir_feeds" and not str(v).startswith("https://"):
                        raise ValueError("feed URLs must be https")
                    new[kk] = v
        elif t == "weights":
            if not isinstance(value, dict):
                raise ValueError("expected weights mapping")
            new = dict(old or DEFAULT_SCORE_WEIGHTS)
            for k, v in value.items():
                if k not in DEFAULT_SCORE_WEIGHTS:
                    raise ValueError(f"unknown score component '{k}'")
                if float(v) < 0 or float(v) > 40:
                    raise ValueError("each weight must be between 0 and 40")
                new[k] = float(v)
            if abs(sum(new.values()) - 100) > 1e-6:
                raise ValueError(f"weights must total 100 (got {sum(new.values()):g})")
        else:
            raise ValueError("unsupported setting type")
    except (TypeError, ValueError) as e:
        return ChangeResult(key, value, False, f"Invalid value for '{key}': {e}", old=old)
    if new == old:
        return ChangeResult(key, value, False, f"'{key}' is already {old!r}; nothing to change.", old=old)
    return ChangeResult(key, value, True, "ok", normalised=new, old=old)


def cross_checks(values: Dict[str, Any]) -> List[str]:
    errs = []
    if values["max_position_pct"] > MAX_SINGLE_STOCK_EXPOSURE_PCT:
        errs.append("max_position_pct exceeds the 10% single-stock ceiling")
    if values["max_position_pct"] > values["max_total_exposure_pct"]:
        errs.append("max_position_pct cannot exceed max_total_exposure_pct")
    if values["max_total_exposure_pct"] > 100 - values["cash_buffer_pct"]:
        errs.append("max_total_exposure_pct plus cash_buffer_pct cannot exceed 100% (cash protection)")
    if values["default_stop_pct"] <= 0:
        errs.append("a stop-loss is mandatory")
    return errs


def validate_changes(changes: List[Dict[str, Any]], current: Dict[str, Any]) -> Tuple[bool, List[ChangeResult], Dict[str, Any], List[str]]:
    """All-or-nothing validation. Returns (ok, per-change results, proposed values, cross-check errors)."""
    proposed = copy.deepcopy(current)
    results: List[ChangeResult] = []
    seen = {}
    for ch in changes:
        key = ch.get("key")
        op = ch.get("operation", "set")
        if key in seen and op == "set":
            results.append(ChangeResult(key, ch.get("value"), False, f"Conflicting instructions for '{key}' in one email."))
            continue
        seen[key] = True
        r = _validate_one(key, ch.get("value"), op, proposed)
        results.append(r)
        if r.ok:
            proposed[key] = r.normalised
    xerr = cross_checks(proposed) if all(r.ok for r in results) else []
    ok = bool(results) and all(r.ok for r in results) and not xerr
    return ok, results, proposed, xerr


# ---------------------------------------------------------------------------
# Persistence
# ---------------------------------------------------------------------------

def current_config(db: Session, at: Optional[datetime] = None) -> Tuple[int, Dict[str, Any]]:
    """Latest version whose effective_from <= at. Falls back to defaults (version 0)."""
    at = at or utcnow()
    rows = db.execute(select(Configuration).order_by(Configuration.version.desc())).scalars().all()
    for row in rows:
        eff = row.effective_from
        if eff.tzinfo is None:
            from datetime import timezone
            eff = eff.replace(tzinfo=timezone.utc)
        if eff <= at:
            merged = copy.deepcopy(DEFAULTS)
            merged.update(row.values or {})
            return row.version, merged
    return 0, copy.deepcopy(DEFAULTS)


def ensure_initial_config(db: Session) -> None:
    if db.execute(select(Configuration).limit(1)).first():
        return
    now = utcnow()
    db.add(Configuration(version=1, values=copy.deepcopy(DEFAULTS), effective_from=now, is_current=True))
    db.add(ConfigurationHistory(version=1, previous_version=None, changes={"initial": "defaults"},
                                changed_by="system", reason="Initial conservative defaults", effective_from=now))
    db.flush()


def apply_config(db: Session, proposed: Dict[str, Any], results: List[ChangeResult], changed_by: str,
                 reason: str, source_email_id: Optional[int] = None,
                 effective_from: Optional[datetime] = None) -> int:
    """Write a new config version atomically (caller commits)."""
    prev_version, _ = current_config(db)
    latest = db.execute(select(Configuration).order_by(Configuration.version.desc()).limit(1)).scalar_one_or_none()
    new_version = (latest.version if latest else 0) + 1
    eff = effective_from or utcnow()
    for row in db.execute(select(Configuration).where(Configuration.is_current.is_(True))).scalars():
        row.is_current = False
    db.add(Configuration(version=new_version, values=proposed, effective_from=eff, is_current=True))
    db.add(ConfigurationHistory(
        version=new_version, previous_version=prev_version,
        changes={r.key: {"old": r.old, "new": r.normalised} for r in results if r.ok},
        changed_by=changed_by, source_email_id=source_email_id, reason=reason, effective_from=eff,
    ))
    db.flush()
    return new_version
