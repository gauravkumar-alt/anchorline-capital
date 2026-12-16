"""Source credibility learning.

Each completed trade is evaluated on SEPARATE dimensions. Only dimensions that measure the source itself
(was the report accurate; did the source report material events) move the source's credibility. Market
reaction, Gemini interpretation, timing, execution and P&L are tracked but cannot, by themselves, make a
source 'unreliable' — a source can be right about an event that the market then ignores.

Beta-Bernoulli posteriors with a Jeffreys prior; credibility is shrunk toward the source's base score and
is not changed at all until a minimum sample exists.
"""
from __future__ import annotations

import math
from typing import Any, Dict, Optional, Tuple

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import (CompletedTrade, LearningLog, NewsAnalysis, NewsEvent, NewsSource, Order, SourcePerformance,
                     TradeDecision, MarketSnapshot, Position, utcnow)

DIMENSIONS = ["source_accuracy", "materiality_accuracy", "interpretation_accuracy", "market_reaction_prediction",
              "trade_timing", "execution_quality", "realised_outcome"]
CREDIBILITY_DIMENSIONS = {"source_accuracy": 0.6, "materiality_accuracy": 0.4}
MIN_SAMPLES = 3
PRIOR_STRENGTH = 10.0
MAX_STEP = 0.05  # never move credibility more than 5 points per update


def wilson(successes: float, n: float, z: float = 1.645) -> Tuple[float, float]:
    if n <= 0:
        return 0.0, 1.0
    p = successes / n
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return max(0.0, centre - half), min(1.0, centre + half)


def evaluate_trade(db: Session, ct: CompletedTrade) -> Dict[str, Optional[bool]]:
    """Return dimension -> True (success) / False (failure) / None (not assessable)."""
    pos = db.get(Position, ct.position_id)
    dec = db.get(TradeDecision, pos.entry_decision_id) if pos else None
    ev = db.get(NewsEvent, ct.event_id) if ct.event_id else None
    an = db.get(NewsAnalysis, dec.analysis_id) if dec and dec.analysis_id else None
    a = (an.analysis or {}) if an else {}
    snap = db.get(MarketSnapshot, dec.snapshot_id) if dec and dec.snapshot_id else None
    out: Dict[str, Optional[bool]] = {d: None for d in DIMENSIONS}
    if ev is not None:
        official = ev.source_category in ("regulatory", "company_ir", "press_release", "central_bank", "economic_data")
        if official or ev.verification_status == "corroborated":
            out["source_accuracy"] = True  # the reported event is confirmed by an official/independent source
        else:
            # media report never corroborated by an official/independent source within the holding window
            out["source_accuracy"] = False
    move = ct.return_pct
    out["materiality_accuracy"] = abs(move) >= 1.0
    if a.get("expected_direction") in ("up", "down"):
        out["interpretation_accuracy"] = (move > 0) == (a["expected_direction"] == "up")
    if a.get("expected_move_pct"):
        out["market_reaction_prediction"] = move >= 0.5 * float(a["expected_move_pct"])
    if dec and ev and ev.published_at:
        entry_order = db.execute(select(Order).where(Order.decision_id == dec.id, Order.side == "buy")).scalars().first()
        if entry_order and entry_order.filled_at:
            pub = ev.published_at if ev.published_at.tzinfo else ev.published_at.replace(tzinfo=entry_order.filled_at.tzinfo)
            fa = entry_order.filled_at if entry_order.filled_at.tzinfo else entry_order.filled_at.replace(tzinfo=pub.tzinfo)
            out["trade_timing"] = (fa - pub).total_seconds() <= 4 * 3600
    if snap and snap.price:
        out["execution_quality"] = (ct.entry_price / snap.price - 1) <= 0.0025
    out["realised_outcome"] = ct.realized_pnl > 0
    return out


def _perf(db: Session, source_id: int, dim: str) -> SourcePerformance:
    row = db.execute(select(SourcePerformance).where(SourcePerformance.source_id == source_id,
                                                     SourcePerformance.dimension == dim)).scalar_one_or_none()
    if row is None:
        row = SourcePerformance(source_id=source_id, dimension=dim, alpha=0.5, beta=0.5, n=0, mean=0.5)
        db.add(row)
        db.flush()
    return row


def update_from_trade(db: Session, ct: CompletedTrade) -> Optional[LearningLog]:
    if ct.source_id is None:
        return None
    if db.execute(select(LearningLog.id).where(LearningLog.completed_trade_id == ct.id)).first():
        return None  # idempotent
    src = db.get(NewsSource, ct.source_id)
    results = evaluate_trade(db, ct)
    dims_out: Dict[str, Any] = {}
    for dim, res in results.items():
        if res is None:
            dims_out[dim] = {"result": "not assessable"}
            continue
        p = _perf(db, src.id, dim)
        p.alpha += 1.0 if res else 0.0
        p.beta += 0.0 if res else 1.0
        p.n += 1
        p.mean = p.alpha / (p.alpha + p.beta)
        succ = p.alpha - 0.5
        p.ci_low, p.ci_high = wilson(succ, p.n)
        p.updated_at = utcnow()
        dims_out[dim] = {"result": "success" if res else "failure", "n": p.n, "mean": round(p.mean, 3),
                         "ci90": [round(p.ci_low, 3), round(p.ci_high, 3)]}
    old = src.credibility
    cred_rows = {d: _perf(db, src.id, d) for d in CREDIBILITY_DIMENSIONS}
    n_min = min(r.n for r in cred_rows.values())
    if n_min < MIN_SAMPLES:
        new = old
        reason = (f"Recorded outcome for {ct.ticker} trade (P&L {ct.realized_pnl:+.2f}). Credibility unchanged: "
                  f"only {n_min} assessable sample(s), minimum is {MIN_SAMPLES}. A single trade result does not change "
                  f"source credibility.")
    else:
        observed = sum(w * cred_rows[d].mean for d, w in CREDIBILITY_DIMENSIONS.items())
        n = n_min
        target = (PRIOR_STRENGTH * src.base_credibility + n * observed) / (PRIOR_STRENGTH + n)
        new = round(old + max(-MAX_STEP, min(MAX_STEP, target - old)), 4)
        reason = (f"Credibility moved {old:.3f} -> {new:.3f} toward shrunk estimate {target:.3f} "
                  f"(base {src.base_credibility:.2f}, observed accuracy/materiality {observed:.3f}, n={n}). "
                  f"Market-reaction and P&L dimensions are recorded but do not drive source credibility.")
    src.credibility = new
    src.credibility_version = (src.credibility_version or 1) + (1 if new != old else 0)
    log = LearningLog(source_id=src.id, completed_trade_id=ct.id, old_score=old, new_score=new,
                      version=src.credibility_version, dimensions=dims_out,
                      evaluation_period=f"{ct.entry_at.date()}..{ct.exit_at.date()}", reason=reason,
                      evidence={"ticker": ct.ticker, "return_pct": ct.return_pct, "realized_pnl": ct.realized_pnl,
                                "event_id": ct.event_id, "exit_reason": ct.exit_reason})
    db.add(log)
    db.flush()
    return log
