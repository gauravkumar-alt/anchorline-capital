"""Market confirmation data from Alpaca (IEX feed on the free plan)."""
from __future__ import annotations

import math
from datetime import datetime, timedelta, timezone
from statistics import mean, pstdev
from typing import Any, Dict, Optional

from sqlalchemy.orm import Session

from .models import MarketSnapshot, utcnow


def _ts(v) -> Optional[datetime]:
    if not v:
        return None
    s = v.replace("Z", "+00:00")
    if "." in s:  # trim nanoseconds for fromisoformat on py3.9
        head, frac = s.split(".", 1)
        tz = ""
        for sep in ("+", "-"):
            if sep in frac:
                frac, tz = frac.split(sep, 1)
                tz = sep + tz
                break
        s = f"{head}.{frac[:6]}{tz}"
    d = datetime.fromisoformat(s)
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def take_snapshot(db: Session, alpaca, ticker: str, session_open: Optional[datetime] = None,
                  session_close: Optional[datetime] = None, now: Optional[datetime] = None) -> Optional[MarketSnapshot]:
    now = now or utcnow()
    snap = alpaca.snapshot(ticker)
    if not snap:
        return None
    lt = snap.get("latestTrade") or {}
    lq = snap.get("latestQuote") or {}
    daily = snap.get("dailyBar") or {}
    prev = snap.get("prevDailyBar") or {}
    price = lt.get("p") or daily.get("c")
    if not price:
        return None
    bars = alpaca.daily_bars(ticker, (now - timedelta(days=45)).date().isoformat(), limit=40)
    today = now.date()
    hist = [b for b in bars if _ts(b["t"]).date() < today]
    closes = [b["c"] for b in hist]
    vols = [b["v"] for b in hist[-20:]]
    avg_vol = mean(vols) if vols else None
    rets = [(closes[i] / closes[i - 1] - 1) * 100 for i in range(1, len(closes))][-20:]
    vol20 = round(pstdev(rets), 3) if len(rets) >= 5 else None
    trend5 = round((closes[-1] / closes[-6] - 1) * 100, 3) if len(closes) >= 6 else None
    prev_close = prev.get("c") or (closes[-1] if closes else None)
    change = round((price / prev_close - 1) * 100, 3) if prev_close else None
    volume = daily.get("v")
    rel = None
    if volume and avg_vol:
        frac = 1.0
        if session_open and session_close and session_open <= now <= session_close:
            frac = max((now - session_open) / (session_close - session_open), 0.05)
        rel = round(volume / (avg_vol * frac), 3)
    row = MarketSnapshot(
        ticker=ticker, price=float(price), bid=lq.get("bp"), ask=lq.get("ap"), prev_close=prev_close,
        change_pct=change, volume=volume, avg_volume_20d=avg_vol, relative_volume=rel,
        volatility_20d=vol20, trend_5d_pct=trend5, data_timestamp=_ts(lt.get("t")) or _ts(daily.get("t")),
        feed=getattr(alpaca, "data_feed", "iex"),
    )
    db.add(row)
    db.flush()
    return row


# The free Alpaca feed ("iex") only counts trades on the IEX exchange, which handles roughly 2-3% of US
# consolidated volume. min_avg_volume is configured in consolidated (whole-market) shares, so when a snapshot
# came from IEX the threshold is scaled down by IEX's share instead of comparing two different measures.
IEX_VOLUME_SHARE = 0.025


def volume_threshold(cfg: Dict[str, Any], feed: Optional[str]) -> float:
    base = float(cfg["min_avg_volume"])
    return base * IEX_VOLUME_SHARE if (feed or "iex") == "iex" else base


def liquidity_failure(snap: Optional[MarketSnapshot], cfg: Dict[str, Any]) -> Optional[str]:
    """None when the snapshot passes the price and volume screen, else a plain reason with the numbers."""
    if snap is None:
        return "no market data to screen liquidity"
    if (snap.price or 0) < cfg["min_price"]:
        return f"price {snap.price} below minimum {cfg['min_price']}"
    need = volume_threshold(cfg, snap.feed)
    if (snap.avg_volume_20d or 0) < need:
        feed = snap.feed or "iex"
        scaled = f" ({feed.upper()}-only volume; threshold is {cfg['min_avg_volume']:,.0f} whole-market shares x {IEX_VOLUME_SHARE})" if feed == "iex" else ""
        return f"20-day avg volume {snap.avg_volume_20d or 0:,.0f} below {need:,.0f}{scaled}"
    return None


def quote_age_seconds(snap: MarketSnapshot, now: Optional[datetime] = None) -> float:
    now = now or utcnow()
    if not snap or not snap.data_timestamp:
        return math.inf
    ts = snap.data_timestamp if snap.data_timestamp.tzinfo else snap.data_timestamp.replace(tzinfo=timezone.utc)
    return (now - ts).total_seconds()
