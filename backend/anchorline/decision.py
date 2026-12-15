"""Trade decision engine: turns a validated analysis + market data + score into a documented decision,
then hands it to the independent risk engine. Long-only."""
from __future__ import annotations

import math
import uuid
from datetime import datetime
from typing import Any, Dict, Optional

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from . import market_calendar as mc
from .market import quote_age_seconds
from .models import MarketSnapshot, NewsAnalysis, NewsEvent, Position, TradeDecision, utcnow
from .risk import AccountState, Proposal, evaluate_entry, first_failure, get_state, set_state
from .scoring import score_trade


def _decision(ev: NewsEvent, an: Optional[NewsAnalysis], snap: Optional[MarketSnapshot], cfg_version: int,
              decision: str, status: str, **kw) -> TradeDecision:
    return TradeDecision(decision_uid=str(uuid.uuid4()), event_id=ev.id, cluster_id=ev.cluster_id,
                         analysis_id=an.id if an and an.id else None, snapshot_id=snap.id if snap else None,
                         ticker=ev.ticker or "N/A", side="buy", decision=decision, purpose="entry",
                         status=status, config_version=cfg_version, **kw)


def decide(db: Session, ev: NewsEvent, an: Optional[NewsAnalysis], snap: Optional[MarketSnapshot],
           st: Optional[AccountState], cfg: Dict[str, Any], cfg_version: int, asset_tradable: bool,
           now: Optional[datetime] = None) -> Optional[TradeDecision]:
    now = now or utcnow()
    a = (an.analysis if an and an.status == "ok" else None) or None
    score = score_trade(ev, ev.source, a, snap, cfg, now)
    score["target_pct"] = max(float(cfg["default_target_pct"]), float(a.get("expected_move_pct", 0)) if a else 0.0)
    common = dict(quality_score=score["total"], score_breakdown=score,
                  confidence=a.get("confidence") if a else None,
                  thesis=_thesis(ev, a) if a else None,
                  entry_conditions=a.get("entry_rationale") if a else None,
                  exit_conditions=_exit_text(a, score, cfg) if a else None,
                  invalidation_conditions=a.get("invalidation_conditions") if a else None,
                  expected_holding_sessions=3)

    rec = a.get("recommended_decision") if a else None
    reason = None
    if a is None:
        reason = f"analysis {an.status if an else 'missing'}: never trade without a validated analysis"
    elif rec == "SELL":
        # Negative news: if we hold the ticker, flag the position for a thesis-invalidation exit. Never short.
        held = db.execute(select(Position).where(Position.ticker == ev.ticker, Position.status == "open")).scalars().all()
        inv = dict(get_state(db, "invalidated_positions") or {})
        for p in held:
            inv[str(p.id)] = ev.url
        if held:
            set_state(db, "invalidated_positions", inv)
        reason = "SELL recommendation: long-only strategy" + (" — existing position flagged for exit" if held else " — no position to sell")
        decision_label = "SELL" if held else "NO_TRADE"
        d = _decision(ev, an, snap, cfg_version, decision_label, "no_trade", rejection_reason=reason, **common)
        return _save(db, d)
    elif rec in ("HOLD", "NO_TRADE"):
        reason = f"analysis recommends {rec}"
    elif a.get("contradictory_evidence") and a.get("confidence", 0) < 0.75:
        reason = "material contradictory evidence with confidence below 0.75"
    elif a.get("expected_direction") != "up":
        reason = "expected direction is not up"
    elif score["total"] < cfg["min_quality_score"]:
        reason = f"quality score {score['total']:.1f} below minimum {cfg['min_quality_score']}"
    elif a.get("confidence", 0) < cfg["min_confidence"]:
        reason = f"confidence {a.get('confidence'):.2f} below minimum {cfg['min_confidence']}"
    elif snap is None:
        reason = "market data unavailable"
    elif cfg.get("trade_universe") == "watchlist_plus_liquid" and ev.ticker not in (cfg.get("watchlist") or []) and (
            (snap.price or 0) < cfg["min_price"] or (snap.avg_volume_20d or 0) < cfg["min_avg_volume"]):
        reason = f"outside watchlist and fails liquidity filter (price {snap.price}, avg volume {snap.avg_volume_20d})"
    if reason:
        return _save(db, _decision(ev, an, snap, cfg_version, "NO_TRADE", "no_trade", rejection_reason=reason, **common))

    # ---- size the BUY: risk-based, capped by position limit ----
    assert st is not None and snap is not None
    ref = snap.ask or snap.price
    limit_price = round(ref * (1 + cfg["slippage_bps"] / 10_000), 2)
    stop_pct = score["stop_pct"]
    risk_budget = st.equity * cfg["max_loss_per_trade_pct"] / 100
    notional = min(risk_budget / (stop_pct / 100), st.equity * min(cfg["max_position_pct"], 10.0) / 100 * 0.98)
    qty = math.floor(notional / limit_price) if limit_price > 0 else 0
    sess = mc.session_containing(db, now)
    p = Proposal(ticker=ev.ticker, qty=qty, limit_price=limit_price, sector=(cfg.get("sectors") or {}).get(ev.ticker) or a.get("sector"),
                 quality_score=score["total"], confidence=float(a.get("confidence", 0)),
                 has_catalyst=bool(ev.url and common["thesis"]), cluster_id=ev.cluster_id,
                 quote_age_s=quote_age_seconds(snap, now), asset_tradable=asset_tradable,
                 session_date=sess.session_date if sess else None)
    checks = evaluate_entry(db, p, st, cfg, now)
    fail = first_failure(checks)
    d = _decision(ev, an, snap, cfg_version, "BUY", "rejected" if fail else "approved",
                  proposed_qty=qty, proposed_notional=round(qty * limit_price, 2), limit_price=limit_price,
                  stop_price=round(limit_price * (1 - stop_pct / 100), 2),
                  target_price=round(limit_price * (1 + score["target_pct"] / 100), 2),
                  risk_checks=checks, risk_result="rejected" if fail else "approved",
                  rejection_rule=fail["rule"] if fail else None, rejection_reason=fail["detail"] if fail else None,
                  account_values=st.snapshot_values(), **common)
    return _save(db, d)


def record_no_trade(db: Session, ev: NewsEvent, an: Optional[NewsAnalysis], cfg_version: int,
                    reason: str) -> Optional[TradeDecision]:
    return _save(db, _decision(ev, an, None, cfg_version, "NO_TRADE", "no_trade", rejection_reason=reason))


def _save(db: Session, d: TradeDecision) -> Optional[TradeDecision]:
    try:
        with db.begin_nested():
            db.add(d)
            db.flush()
    except IntegrityError:
        return None  # a decision already exists for this underlying event: duplicate prevented
    return d


def _thesis(ev: NewsEvent, a: Dict[str, Any]) -> str:
    return (f"{a['event_summary']} Catalyst: \"{ev.headline}\" ({ev.source.name}, {ev.url}). "
            f"Expected impact: {a['expected_market_impact']} Bull case: {a['bull_case']} Bear case: {a['bear_case']} "
            f"Market expectations: {a['market_expectations']}. Priced-in view: {a['priced_in_assessment']}")


def _exit_text(a: Dict[str, Any], score: Dict[str, Any], cfg: Dict[str, Any]) -> str:
    return (f"{a['exit_rationale']} Stop-loss {score['stop_pct']:.2f}% below entry; take-profit {score['target_pct']:.2f}% above; "
            f"mandatory exit before the close of the 3rd subsequent US session (minus {cfg['exit_buffer_minutes']} min).")
