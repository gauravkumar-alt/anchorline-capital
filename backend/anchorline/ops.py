"""System event log and operating-cost tracking."""
from __future__ import annotations

import logging
import re
from datetime import date
from typing import Any, Dict, List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import OperatingCost, SystemEvent, utcnow

log = logging.getLogger("anchorline")

# Free-tier limits used for utilisation display (verified 15 Dec 2026; see docs/ARCHITECTURE.md §11)
FREE_TIER_LIMITS = {
    ("resend", "emails_sent"): 100,       # per day, shared with received
    ("resend", "emails_received"): 100,
    ("gmail", "emails_sent"): 100,        # Apps Script consumer quota: recipients per day
    ("gemini", "requests"): None,         # set from config budget; real quota shown in AI Studio
    ("sec", "requests"): None,
    ("bls", "requests"): 500,
    ("fred", "requests"): None,
}

_SECRET_PAT = re.compile(r"(re_[A-Za-z0-9_]{8,}|AIza[0-9A-Za-z\-_]{20,}|whsec_[A-Za-z0-9+/=]{10,}|PK[A-Z0-9]{16,}"
                         r"|(?i:key)\s*[=:]\s*['\"]?[A-Za-z0-9_\-]{8,})")


def _configured_secrets() -> List[str]:
    try:
        from .settings import get_settings
        s = get_settings()
    except Exception:  # settings not loadable (e.g. during import in tools): pattern-based scrubbing still applies
        return []
    names = ("alpaca_key_id", "alpaca_secret_key", "gemini_api_key", "resend_api_key", "resend_webhook_secret",
             "fred_api_key", "bls_api_key", "auth_secret", "cron_secret", "mail_relay_secret")
    return [v for v in (getattr(s, n, None) for n in names) if isinstance(v, str) and len(v) >= 8]


def scrub(text: Any) -> str:
    """Never let secrets reach logs, the database or emails: known key formats, any "key: …" value,
    and the literal value of every configured secret."""
    out = str(text)
    for v in _configured_secrets():
        out = out.replace(v, "[redacted]")
    return _SECRET_PAT.sub("[redacted]", out)


def record_event(db: Session, severity: str, component: str, message: str,
                 context: Optional[Dict[str, Any]] = None) -> SystemEvent:
    ev = SystemEvent(severity=severity, component=component, message=scrub(message)[:4000],
                     context={k: scrub(v) if isinstance(v, str) else v for k, v in (context or {}).items()})
    db.add(ev)
    db.flush()
    getattr(log, "warning" if severity == "warning" else ("error" if severity in ("error", "critical") else "info"))(
        "[%s] %s: %s", severity, component, ev.message)
    return ev


def add_usage(db: Session, service: str, metric: str, qty: float = 1.0, estimated_cost: float = 0.0,
              actual_charge: float = 0.0, day: Optional[date] = None) -> None:
    day = day or utcnow().date()
    row = db.execute(select(OperatingCost).where(
        OperatingCost.day == day, OperatingCost.service == service, OperatingCost.metric == metric)).scalar_one_or_none()
    if row is None:
        row = OperatingCost(day=day, service=service, metric=metric, quantity=0,
                            free_tier_limit=FREE_TIER_LIMITS.get((service, metric)),
                            estimated_cost_usd=0, actual_charge_usd=0)
        db.add(row)
    row.quantity = (row.quantity or 0) + qty
    row.estimated_cost_usd = (row.estimated_cost_usd or 0) + estimated_cost
    row.actual_charge_usd = (row.actual_charge_usd or 0) + actual_charge
    row.updated_at = utcnow()
    db.flush()


def usage_today(db: Session, service: str, metric: str, day: Optional[date] = None) -> float:
    day = day or utcnow().date()
    row = db.execute(select(OperatingCost).where(
        OperatingCost.day == day, OperatingCost.service == service, OperatingCost.metric == metric)).scalar_one_or_none()
    return float(row.quantity) if row else 0.0
