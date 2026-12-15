"""Independent deterministic risk engine — the final authority on whether an order may be sent.

It reads LIVE broker state (account, positions, open orders, clock) for every decision and never relies
on a database snapshot. Gemini output cannot reach this module except as already-validated numbers.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .clients.alpaca import PaperModeError, assert_paper_url
from .models import Order, Position, SystemState, TradeDecision, utcnow
from .settings import MAX_SINGLE_STOCK_EXPOSURE_PCT, PILOT_END, PILOT_START


@dataclass
class AccountState:
    fetched_at: datetime
    paper_verified: bool
    equity: float
    last_equity: float
    cash: float
    buying_power: float
    long_market_value: float
    positions: Dict[str, Dict[str, float]]  # symbol -> {qty, market_value}
    pending_buys: Dict[str, float]           # symbol -> notional of open buy orders (unfilled part)
    pending_buy_count: int
    clock_is_open: bool
    next_close: Optional[datetime]
    raw_account: Dict[str, Any] = field(default_factory=dict)

    def snapshot_values(self) -> Dict[str, Any]:
        return {"equity": self.equity, "cash": self.cash, "buying_power": self.buying_power,
                "long_market_value": self.long_market_value, "last_equity": self.last_equity,
                "positions": self.positions, "pending_buys": self.pending_buys,
                "fetched_at": self.fetched_at.isoformat()}


def _f(x: Any) -> float:
    try:
        return float(x)
    except (TypeError, ValueError):
        return 0.0


def _iso(s: Optional[str]) -> Optional[datetime]:
    if not s:
        return None
    from .market import _ts
    return _ts(s)


def load_account_state(alpaca) -> AccountState:
    """Live read. Raises PaperModeError if paper mode cannot be verified."""
    assert_paper_url(alpaca.base_url)
    acct = alpaca.verify_paper_account()
    positions = {p["symbol"]: {"qty": _f(p["qty"]), "market_value": _f(p.get("market_value")),
                               "avg_entry_price": _f(p.get("avg_entry_price")), "current_price": _f(p.get("current_price")),
                               "unrealized_pl": _f(p.get("unrealized_pl"))}
                 for p in alpaca.positions()}
    pending: Dict[str, float] = {}
    count = 0
    for o in alpaca.open_orders():
        if o.get("side") != "buy":
            continue
        remaining = _f(o.get("qty")) - _f(o.get("filled_qty"))
        px = _f(o.get("limit_price")) or _f(o.get("notional")) or 0.0
        pending[o["symbol"]] = pending.get(o["symbol"], 0.0) + max(remaining, 0) * px
        count += 1
    clock = alpaca.clock() or {}
    return AccountState(
        fetched_at=utcnow(), paper_verified=True, equity=_f(acct.get("equity")), last_equity=_f(acct.get("last_equity")),
        cash=_f(acct.get("cash")), buying_power=_f(acct.get("buying_power")),
        long_market_value=_f(acct.get("long_market_value")), positions=positions, pending_buys=pending,
        pending_buy_count=count, clock_is_open=bool(clock.get("is_open")), next_close=_iso(clock.get("next_close")),
        raw_account={k: acct.get(k) for k in ("status", "currency", "pattern_day_trader", "multiplier")},
    )


def get_state(db: Session, key: str, default: Any = None) -> Any:
    row = db.get(SystemState, key)
    return row.value if row else default


def set_state(db: Session, key: str, value: Any) -> None:
    row = db.get(SystemState, key)
    if row:
        row.value, row.updated_at = value, utcnow()
    else:
        db.add(SystemState(key=key, value=value))
    db.flush()


@dataclass
class Proposal:
    ticker: str
    qty: float
    limit_price: float
    sector: Optional[str]
    quality_score: float
    confidence: float
    has_catalyst: bool
    cluster_id: Optional[str]
    quote_age_s: float
    asset_tradable: bool
    session_date: Optional[Any]

    @property
    def notional(self) -> float:
        return self.qty * self.limit_price


def entries_today(db: Session, session_date) -> int:
    from .models import TradeDecision as TD
    start = datetime.combine(session_date, datetime.min.time(), tzinfo=timezone.utc) - timedelta(hours=6)
    return db.execute(select(func.count(TD.id)).where(
        TD.purpose == "entry", TD.status.in_(("submitted", "filled", "partially_filled", "approved")),
        TD.created_at >= start)).scalar_one()


def evaluate_entry(db: Session, p: Proposal, st: AccountState, cfg: Dict[str, Any],
                   now: Optional[datetime] = None) -> List[Dict[str, Any]]:
    """Return every check with pass/fail and the values used. All must pass."""
    now = now or utcnow()
    checks: List[Dict[str, Any]] = []

    def chk(name: str, ok: bool, detail: str, mandatory: bool = False, **values):
        checks.append({"rule": name, "passed": bool(ok), "mandatory": mandatory, "detail": detail, "values": values})

    eq = st.equity if st.equity > 0 else float("nan")
    chk("paper_mode_verified", st.paper_verified, "Alpaca paper endpoint and ACTIVE account verified", True)
    age = (now - st.fetched_at).total_seconds()
    chk("account_state_fresh", age <= 60 and not math.isnan(eq), f"account state read {age:.0f}s ago", True, equity=st.equity)
    halted = get_state(db, "reconciliation_halt")
    chk("reconciliation_ok", not halted, "broker and internal records agree" if not halted else f"halted: {halted}", True)
    chk("emergency_halt_off", not cfg.get("emergency_halt"), "emergency halt flag")
    chk("market_open", st.clock_is_open, "Alpaca clock reports market open", True)
    if st.next_close:
        mins = (st.next_close - now).total_seconds() / 60
        chk("entry_cutoff", mins >= cfg["entry_cutoff_minutes_before_close"],
            f"{mins:.0f} min to close (cutoff {cfg['entry_cutoff_minutes_before_close']})")
    in_pilot = p.session_date is not None and PILOT_START <= p.session_date <= PILOT_END
    chk("within_pilot_window", in_pilot, f"session {p.session_date} within {PILOT_START}..{PILOT_END}", True)
    chk("quote_fresh", p.quote_age_s <= cfg["max_quote_age_seconds"],
        f"last trade {p.quote_age_s:.0f}s old (max {cfg['max_quote_age_seconds']})", True)
    chk("news_catalyst_documented", p.has_catalyst, "decision links to a news event, URL and written thesis", True)
    chk("asset_tradable", p.asset_tradable, "Alpaca asset is active and tradable", True)
    chk("not_restricted", p.ticker not in (cfg.get("restricted_tickers") or []), "restricted ticker list")
    chk("min_quantity", p.qty >= 1, f"quantity {p.qty}", True)

    # duplicates: same ticker already held / pending / same event already traded
    dup_pos = db.execute(select(Position.id).where(Position.ticker == p.ticker,
                                                   Position.status.in_(("opening", "open", "closing")))).first()
    dup_cluster = None
    if p.cluster_id:
        dup_cluster = db.execute(select(TradeDecision.id).where(
            TradeDecision.cluster_id == p.cluster_id, TradeDecision.purpose == "entry",
            TradeDecision.status.in_(("approved", "submitted", "filled", "partially_filled")))).first()
    broker_dup = p.ticker in st.positions or p.ticker in st.pending_buys
    chk("no_duplicate_order", not (dup_pos or dup_cluster or broker_dup),
        "no existing position, pending order or prior trade for this event/ticker", True,
        db_position=bool(dup_pos), same_event=bool(dup_cluster), broker=broker_dup)

    held = st.positions.get(p.ticker, {}).get("market_value", 0.0)
    pend = st.pending_buys.get(p.ticker, 0.0)
    single_pct = (held + pend + p.notional) / eq * 100
    chk("single_stock_exposure_10pct", single_pct <= MAX_SINGLE_STOCK_EXPOSURE_PCT,
        f"{p.ticker} exposure after order {single_pct:.2f}% (hard cap {MAX_SINGLE_STOCK_EXPOSURE_PCT}%)", True,
        held=held, pending=pend, proposed=p.notional, equity=st.equity)
    chk("max_position_size", single_pct <= cfg["max_position_pct"],
        f"{single_pct:.2f}% vs configured {cfg['max_position_pct']}%")

    pending_total = sum(st.pending_buys.values())
    buffer = st.equity * cfg["cash_buffer_pct"] / 100
    available = st.cash - pending_total - buffer
    chk("sufficient_cash", p.notional <= available and st.cash > 0,
        f"order ${p.notional:,.2f} vs available cash ${available:,.2f} (cash {st.cash:,.2f} - pending {pending_total:,.2f} - buffer {buffer:,.2f})",
        True, cash=st.cash, pending=pending_total, buffer=buffer, buying_power=st.buying_power)

    total_pct = (st.long_market_value + pending_total + p.notional) / eq * 100
    chk("max_total_exposure", total_pct <= cfg["max_total_exposure_pct"],
        f"portfolio exposure after order {total_pct:.2f}% (max {cfg['max_total_exposure_pct']}%)")
    n_pos = len(st.positions) + st.pending_buy_count
    chk("max_simultaneous_positions", n_pos < cfg["max_simultaneous_positions"],
        f"{n_pos} open/pending positions (max {cfg['max_simultaneous_positions']})")
    n_today = entries_today(db, p.session_date) if p.session_date else 0
    chk("max_trades_per_day", n_today < cfg["max_trades_per_day"], f"{n_today} entries today (max {cfg['max_trades_per_day']})")
    day_pl = (st.equity - st.last_equity) / st.last_equity * 100 if st.last_equity else 0.0
    chk("max_daily_loss", day_pl > -cfg["max_daily_loss_pct"], f"today's P&L {day_pl:.2f}% (limit -{cfg['max_daily_loss_pct']}%)")
    sectors = cfg.get("sectors") or {}
    sector = p.sector or sectors.get(p.ticker) or "Unknown"
    sec_val = sum(v["market_value"] for s, v in st.positions.items() if (sectors.get(s) or "Unknown") == sector)
    sec_val += sum(v for s, v in st.pending_buys.items() if (sectors.get(s) or "Unknown") == sector)
    sec_pct = (sec_val + p.notional) / eq * 100
    chk("max_sector_exposure", sec_pct <= cfg["max_sector_exposure_pct"],
        f"{sector} exposure after order {sec_pct:.2f}% (max {cfg['max_sector_exposure_pct']}%)")
    chk("min_quality_score", p.quality_score >= cfg["min_quality_score"],
        f"score {p.quality_score:.1f} vs minimum {cfg['min_quality_score']}")
    chk("min_confidence", p.confidence >= cfg["min_confidence"], f"confidence {p.confidence:.2f} vs minimum {cfg['min_confidence']}")
    return checks


def first_failure(checks: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    return next((c for c in checks if not c["passed"]), None)


def evaluate_exit(st: Optional[AccountState], ticker: str) -> List[Dict[str, Any]]:
    """Exits need far fewer checks: paper mode, market open, and a broker position to sell."""
    checks = [
        {"rule": "paper_mode_verified", "passed": bool(st and st.paper_verified), "mandatory": True, "detail": ""},
        {"rule": "market_open", "passed": bool(st and st.clock_is_open), "mandatory": True, "detail": ""},
        {"rule": "broker_position_exists", "passed": bool(st and st.positions.get(ticker, {}).get("qty", 0) > 0),
         "mandatory": True, "detail": "position present at Alpaca"},
    ]
    return checks
