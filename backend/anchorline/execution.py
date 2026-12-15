"""Alpaca paper execution, order tracking, fills, positions, exits and reconciliation.

Broker-confirmed fills are the only source of truth: nothing is 'filled' or 'closed' because we sent an order.
"""
from __future__ import annotations

import hashlib
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import market_calendar as mc
from .clients.alpaca import BrokerError, BrokerTimeout
from .market import _ts
from .models import CompletedTrade, Fill, NewsEvent, Order, Position, TradeDecision, utcnow
from .ops import record_event
from .risk import AccountState, evaluate_exit, first_failure, get_state, set_state
from .settings import MAX_HOLDING_SUBSEQUENT_SESSIONS, PILOT_END

TERMINAL = {"filled", "canceled", "expired", "rejected", "done_for_day", "replaced"}
ENTRY_ORDER_TIMEOUT_MIN = 15


def aw(d: Optional[datetime]) -> Optional[datetime]:
    if d is None:
        return None
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def client_order_id(decision_uid: str, side: str, attempt: int = 0) -> str:
    return "al-" + hashlib.sha256(f"{decision_uid}:{side}:{attempt}".encode()).hexdigest()[:28]


def _apply_broker_order(o: Order, b: Dict[str, Any]) -> None:
    o.broker_order_id = b.get("id") or o.broker_order_id
    o.status = b.get("status") or o.status
    o.filled_qty = float(b.get("filled_qty") or 0)
    o.filled_avg_price = float(b["filled_avg_price"]) if b.get("filled_avg_price") else None
    o.filled_at = _ts(b.get("filled_at")) if b.get("filled_at") else o.filled_at
    o.last_checked_at = utcnow()
    o.broker_payload = {k: b.get(k) for k in ("id", "status", "qty", "filled_qty", "filled_avg_price",
                                              "submitted_at", "filled_at", "canceled_at", "type", "limit_price")}


def submit(db: Session, alpaca, decision: TradeDecision, side: str, qty: float, order_type: str,
           limit_price: Optional[float], position: Optional[Position], attempt: int = 0) -> Order:
    """Idempotent submit. The Order row (with its client_order_id) is committed BEFORE the HTTP call,
    so a crash or timeout can be resolved by looking the id up at Alpaca rather than resubmitting."""
    coid = client_order_id(decision.decision_uid, side, attempt)
    existing = db.execute(select(Order).where(Order.client_order_id == coid)).scalar_one_or_none()
    if existing:
        return existing
    o = Order(client_order_id=coid, decision_id=decision.id, position_id=position.id if position else None,
              ticker=decision.ticker, side=side, order_type=order_type, time_in_force="day", qty=qty,
              limit_price=limit_price, status="pending_submit")
    db.add(o)
    db.commit()
    payload: Dict[str, Any] = {"symbol": decision.ticker, "qty": str(int(qty) if float(qty).is_integer() else qty),
                               "side": side, "type": order_type, "time_in_force": "day", "client_order_id": coid}
    if order_type == "limit":
        payload["limit_price"] = f"{limit_price:.2f}"
    try:
        b = alpaca.submit_order(**payload)
        o.submitted_at = utcnow()
        _apply_broker_order(o, b)
    except BrokerTimeout as e:
        o.status, o.error = "unknown", str(e)
        record_event(db, "warning", "execution", f"Submit timeout for {coid}; will reconcile by client_order_id")
    except BrokerError as e:
        o.status, o.error = "rejected", str(e)[:1000]
        record_event(db, "error", "execution", f"Order rejected by Alpaca for {decision.ticker}: {e}")
    db.commit()
    return o


def resolve_unknown(db: Session, alpaca, o: Order) -> None:
    b = alpaca.get_order_by_client_id(o.client_order_id)
    if b:
        _apply_broker_order(o, b)
        if not o.submitted_at:
            o.submitted_at = _ts(b.get("submitted_at")) or utcnow()
    elif o.status in ("pending_submit", "unknown") and aw(o.created_at) < utcnow() - timedelta(minutes=2):
        o.status, o.error = "rejected", (o.error or "") + " | not found at broker: never submitted"


def refresh_orders(db: Session, alpaca) -> List[Order]:
    """Poll every non-terminal order; returns orders whose state changed."""
    changed = []
    for o in db.execute(select(Order).where(Order.status.notin_(TERMINAL))).scalars().all():
        before = (o.status, o.filled_qty)
        try:
            if not o.broker_order_id:
                resolve_unknown(db, alpaca, o)
            else:
                b = alpaca.get_order(o.broker_order_id)
                if b:
                    _apply_broker_order(o, b)
        except BrokerError as e:
            record_event(db, "warning", "execution", f"Order refresh failed for {o.client_order_id}: {e}")
            continue
        # cancel stale unfilled entry limit orders
        if o.side == "buy" and o.status in ("new", "accepted", "partially_filled") and o.submitted_at \
                and aw(o.submitted_at) < utcnow() - timedelta(minutes=ENTRY_ORDER_TIMEOUT_MIN):
            try:
                alpaca.cancel_order(o.broker_order_id)
                record_event(db, "info", "execution", f"Cancelled unfilled entry {o.ticker} after {ENTRY_ORDER_TIMEOUT_MIN} min")
            except BrokerError as e:
                record_event(db, "warning", "execution", f"Cancel failed {o.client_order_id}: {e}")
        if (o.status, o.filled_qty) != before:
            changed.append(o)
    db.flush()
    return changed


def sync_fills(db: Session, alpaca, lookback_days: int = 7) -> int:
    after = (utcnow() - timedelta(days=lookback_days)).isoformat()
    by_broker = {o.broker_order_id: o for o in db.execute(select(Order).where(Order.broker_order_id.isnot(None))).scalars()}
    n = 0
    for a in alpaca.fill_activities(after):
        o = by_broker.get(a.get("order_id"))
        if not o:
            continue
        if db.execute(select(Fill.id).where(Fill.broker_fill_id == a["id"])).first():
            continue
        db.add(Fill(broker_fill_id=a["id"], order_id=o.id, ticker=a["symbol"], side=a["side"],
                    qty=float(a["qty"]), price=float(a["price"]), filled_at=_ts(a["transaction_time"])))
        n += 1
    db.flush()
    return n


def update_positions_from_orders(db: Session) -> None:
    """Advance the position lifecycle strictly from broker-reported order fills."""
    for pos in db.execute(select(Position).where(Position.status.in_(("opening", "open", "closing")))).scalars().all():
        entry_orders = db.execute(select(Order).where(Order.position_id == pos.id, Order.side == "buy")).scalars().all()
        exit_orders = db.execute(select(Order).where(Order.position_id == pos.id, Order.side == "sell")).scalars().all()
        bought = sum(o.filled_qty for o in entry_orders)
        if pos.status == "opening":
            if bought > 0:
                notional = sum(o.filled_qty * (o.filled_avg_price or 0) for o in entry_orders)
                pos.qty = bought
                pos.entry_price = notional / bought
                if all(o.status in TERMINAL for o in entry_orders):
                    first_fill = min(aw(o.filled_at) or utcnow() for o in entry_orders if o.filled_qty > 0)
                    _open_position(db, pos, first_fill)
            elif entry_orders and all(o.status in TERMINAL for o in entry_orders):
                pos.status, pos.exit_reason, pos.closed_at = "void", "entry order not filled", utcnow()
                dec = db.get(TradeDecision, pos.entry_decision_id)
                if dec:
                    dec.status = "not_filled"
            continue
        sold = sum(o.filled_qty for o in exit_orders)
        if sold > 0 and sold + 1e-9 >= pos.qty and all(o.status in TERMINAL for o in exit_orders):
            _close_position(db, pos, exit_orders)
        elif pos.status == "closing" and all(o.status in TERMINAL for o in exit_orders):
            pos.status = "open"  # exit attempt ended without completing: monitor will retry
            pos.last_exit_error = f"exit order ended with {sold}/{pos.qty} filled; retrying"


def _open_position(db: Session, pos: Position, filled_at: datetime) -> None:
    sess = mc.session_containing(db, filled_at) or mc.next_session(db, filled_at)
    pos.status = "open"
    pos.opened_at = filled_at
    if sess:
        pos.opened_session = sess.session_date
        dl = mc.exit_deadline(db, sess.session_date, MAX_HOLDING_SUBSEQUENT_SESSIONS)
        if dl:
            pos.exit_deadline_session, pos.exit_deadline_at = dl.session_date, dl.close_at
        else:
            record_event(db, "error", "execution", f"No calendar for exit deadline of {pos.ticker}; using earliest exit")
            pos.exit_deadline_session, pos.exit_deadline_at = sess.session_date, sess.close_at
    dec = db.get(TradeDecision, pos.entry_decision_id)
    if dec:
        dec.status = "filled"
        if pos.entry_price:
            stop_pct = (dec.score_breakdown or {}).get("stop_pct", 4.0)
            target_pct = (dec.score_breakdown or {}).get("target_pct", 6.0)
            pos.stop_price = round(pos.entry_price * (1 - stop_pct / 100), 2)
            pos.target_price = round(pos.entry_price * (1 + target_pct / 100), 2)


def _close_position(db: Session, pos: Position, exit_orders: List[Order]) -> CompletedTrade:
    filled = [o for o in exit_orders if o.filled_qty > 0]
    qty = sum(o.filled_qty for o in filled)
    exit_px = sum(o.filled_qty * (o.filled_avg_price or 0) for o in filled) / qty
    exit_at = max(aw(o.filled_at) or utcnow() for o in filled)
    pos.status, pos.closed_at = "closed", exit_at
    dec = db.get(TradeDecision, pos.entry_decision_id)
    ev = db.get(NewsEvent, dec.event_id) if dec and dec.event_id else None
    sessions_held = None
    if pos.opened_session:
        sessions_held = len(mc.sessions(db, start=pos.opened_session, end=exit_at.date())) - 1
    if pos.opened_at is None:  # recover entry time from broker-confirmed entry fills
        entry_fills = db.execute(select(Order).where(Order.position_id == pos.id, Order.side == "buy",
                                                     Order.filled_qty > 0)).scalars().all()
        times = [aw(o.filled_at) for o in entry_fills if o.filled_at]
        pos.opened_at = min(times) if times else aw(pos.created_at)
    ct = CompletedTrade(position_id=pos.id, ticker=pos.ticker, qty=qty, entry_price=pos.entry_price, exit_price=exit_px,
                        entry_at=pos.opened_at, exit_at=exit_at, realized_pnl=round((exit_px - pos.entry_price) * qty, 2),
                        return_pct=round((exit_px / pos.entry_price - 1) * 100, 4), holding_sessions=sessions_held,
                        exit_reason=pos.exit_reason, source_id=ev.source_id if ev else None, event_id=ev.id if ev else None)
    db.add(ct)
    db.flush()
    record_event(db, "info", "execution", f"Closed {pos.ticker}: {qty} @ {exit_px:.2f}, P&L {ct.realized_pnl:+.2f} ({pos.exit_reason})")
    return ct


def exit_reason_for(db: Session, pos: Position, price: Optional[float], now: datetime, cfg: Dict[str, Any]) -> Optional[str]:
    buf = timedelta(minutes=cfg["exit_buffer_minutes"])
    if pos.exit_deadline_at and now >= aw(pos.exit_deadline_at) - buf:
        return "mandatory_holding_deadline"
    sess = mc.session_containing(db, now)
    if cfg.get("pilot_end_flatten") and sess and sess.session_date >= PILOT_END and now >= aw(sess.close_at) - buf:
        return "pilot_end_flatten"
    if price is not None and pos.stop_price and price <= pos.stop_price:
        return "stop_loss"
    if price is not None and pos.target_price and price >= pos.target_price:
        return "take_profit"
    if (get_state(db, "invalidated_positions") or {}).get(str(pos.id)):
        return "thesis_invalidated"
    return None


def submit_exit(db: Session, alpaca, pos: Position, st: Optional[AccountState], reason: str) -> Optional[Order]:
    checks = evaluate_exit(st, pos.ticker)
    fail = first_failure(checks)
    pos.exit_reason = reason
    if fail:
        pos.last_exit_error = f"exit blocked: {fail['rule']}"
        if fail["rule"] == "broker_position_exists" and st is not None:
            record_event(db, "critical", "execution", f"{pos.ticker} open in DB but absent at broker; halting entries",
                         {"position_id": pos.id})
            set_state(db, "reconciliation_halt", f"position {pos.ticker} missing at broker")
        return None
    broker_qty = st.positions[pos.ticker]["qty"]
    already = sum(o.filled_qty for o in db.execute(select(Order).where(Order.position_id == pos.id, Order.side == "sell")).scalars())
    qty = min(pos.qty - already, broker_qty)
    if qty <= 0:
        return None
    pos.exit_attempts = (pos.exit_attempts or 0) + 1
    dec = TradeDecision(decision_uid=str(uuid.uuid4()), event_id=None, cluster_id=None, position_id=pos.id,
                        ticker=pos.ticker, side="sell", decision="SELL", purpose="exit",
                        thesis=f"Exit {pos.ticker}: {reason.replace('_', ' ')}", exit_conditions=pos.exit_rationale,
                        risk_checks=checks, risk_result="approved", proposed_qty=qty, status="approved",
                        account_values=st.snapshot_values())
    db.add(dec)
    db.flush()
    pos.status = "closing"
    o = submit(db, alpaca, dec, "sell", qty, "market", None, pos, attempt=pos.exit_attempts)
    dec.status = "submitted" if o.status not in ("rejected",) else "failed"
    if o.status == "rejected":
        pos.status, pos.last_exit_error = "open", o.error
        record_event(db, "critical", "execution", f"Exit order for {pos.ticker} rejected: {o.error}")
    return o


def reconcile(db: Session, st: AccountState) -> Dict[str, Any]:
    """Compare broker positions with internal records. Any mismatch halts new entries (exits continue)."""
    internal: Dict[str, float] = {}
    for pos in db.execute(select(Position).where(Position.status.in_(("opening", "open", "closing")))).scalars():
        orders = db.execute(select(Order).where(Order.position_id == pos.id)).scalars().all()
        held = sum(o.filled_qty for o in orders if o.side == "buy") - sum(o.filled_qty for o in orders if o.side == "sell")
        internal[pos.ticker] = internal.get(pos.ticker, 0.0) + held
    broker = {s: v["qty"] for s, v in st.positions.items()}
    mismatches = []
    for sym in set(internal) | set(broker):
        a, b = round(internal.get(sym, 0.0), 6), round(broker.get(sym, 0.0), 6)
        if abs(a - b) > 1e-6:
            mismatches.append({"ticker": sym, "internal_qty": a, "broker_qty": b})
    prev = get_state(db, "reconciliation_halt")
    if mismatches:
        msg = "; ".join(f"{m['ticker']} internal {m['internal_qty']} vs broker {m['broker_qty']}" for m in mismatches)
        if prev != msg:
            record_event(db, "critical", "reconciliation", f"Mismatch, new entries halted: {msg}", {"mismatches": mismatches})
        set_state(db, "reconciliation_halt", msg)
    elif prev:
        record_event(db, "info", "reconciliation", "Broker and internal positions agree again; halt cleared")
        set_state(db, "reconciliation_halt", None)
    set_state(db, "last_reconciliation", {"at": utcnow().isoformat(), "ok": not mismatches, "mismatches": mismatches})
    return {"ok": not mismatches, "mismatches": mismatches}
