"""US market calendar from Alpaca /v2/calendar (handles holidays, early closes and DST).

Alpaca returns local New York wall-clock times; we convert to UTC with zoneinfo so
DST transitions are handled correctly. IST times are only used for display.
"""
from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
from typing import Dict, List, Optional
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import MarketCalendarDay, utcnow

NY = ZoneInfo("America/New_York")
IST = ZoneInfo("Asia/Kolkata")


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _parse_hhmm(s: str) -> time:
    s = s.strip()
    return datetime.strptime(s, "%H:%M").time() if len(s) <= 5 else datetime.strptime(s[:5], "%H:%M").time()


def sync_calendar(db: Session, alpaca, start: date, end: date) -> int:
    rows = alpaca.calendar(start.isoformat(), end.isoformat())
    return store_calendar(db, rows)


def store_calendar(db: Session, rows: List[Dict]) -> int:
    n = 0
    for r in rows:
        d = date.fromisoformat(r["date"])
        o = datetime.combine(d, _parse_hhmm(r["open"]), tzinfo=NY).astimezone(timezone.utc)
        c = datetime.combine(d, _parse_hhmm(r["close"]), tzinfo=NY).astimezone(timezone.utc)
        existing = db.get(MarketCalendarDay, d)
        if existing:
            existing.open_at, existing.close_at, existing.fetched_at = o, c, utcnow()
        else:
            db.add(MarketCalendarDay(session_date=d, open_at=o, close_at=c))
        n += 1
    db.flush()
    return n


def sessions(db: Session, start: Optional[date] = None, end: Optional[date] = None) -> List[MarketCalendarDay]:
    q = select(MarketCalendarDay).order_by(MarketCalendarDay.session_date)
    if start:
        q = q.where(MarketCalendarDay.session_date >= start)
    if end:
        q = q.where(MarketCalendarDay.session_date <= end)
    return list(db.execute(q).scalars())


def session_containing(db: Session, at: datetime) -> Optional[MarketCalendarDay]:
    at = _aware(at)
    d = at.astimezone(NY).date()
    s = db.get(MarketCalendarDay, d)
    if s and _aware(s.open_at) <= at < _aware(s.close_at):
        return s
    return None


def next_session(db: Session, after: datetime) -> Optional[MarketCalendarDay]:
    """The session that is in progress at `after`, or the next one to open."""
    after = _aware(after)
    for s in sessions(db, start=after.astimezone(NY).date()):
        if _aware(s.close_at) > after:
            return s
    return None


def nth_subsequent_session(db: Session, session_date: date, n: int) -> Optional[MarketCalendarDay]:
    later = [s for s in sessions(db, start=session_date + timedelta(days=1))]
    return later[n - 1] if len(later) >= n else None


def exit_deadline(db: Session, opened_session: date, max_subsequent: int = 3) -> Optional[MarketCalendarDay]:
    """Position opened in session S0 must be closed by the close of S3 (3rd subsequent trading session)."""
    return nth_subsequent_session(db, opened_session, max_subsequent)


def to_ist(dt: datetime) -> str:
    return _aware(dt).astimezone(IST).strftime("%d %b %Y %H:%M IST")
