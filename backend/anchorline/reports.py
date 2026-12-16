"""Daily pre-market report. All figures come from the broker or the database; Gemini may only add a
short narrative that is clearly labelled, and the report is still sent if Gemini is unavailable."""
from __future__ import annotations

import html
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import market_calendar as mc
from .clients.gemini import GeminiClient, GeminiUnavailable, GeminiInvalidResponse
from .models import (CompletedTrade, ConfigurationHistory, EmailReport, LearningLog, NewsAnalysis, NewsEvent,
                     NewsSource, OperatingCost, Order, Position, SchedulerRun, SystemEvent, TradeDecision, utcnow)
from .risk import AccountState, get_state
from .settings import COMPLETED_TRADE_TARGET, MAX_SINGLE_STOCK_EXPOSURE_PCT, STARTING_EQUITY

QUIET = "No trade executed today."


def aw(d):
    return d if d is None or d.tzinfo else d.replace(tzinfo=timezone.utc)


def collect(db: Session, st: Optional[AccountState], since: datetime, cfg: Dict[str, Any], now: Optional[datetime] = None) -> Dict[str, Any]:
    now = now or utcnow()
    fills = db.execute(select(Order).where(Order.filled_qty > 0, Order.filled_at >= since)).scalars().all()
    bought = [o for o in fills if o.side == "buy"]
    sold = [o for o in fills if o.side == "sell"]
    trade_rows = []
    for o in bought + sold:
        dec = db.get(TradeDecision, o.decision_id)
        pos = db.get(Position, o.position_id) if o.position_id else None
        entry_dec = db.get(TradeDecision, pos.entry_decision_id) if pos else dec
        ev = db.get(NewsEvent, entry_dec.event_id) if entry_dec and entry_dec.event_id else None
        ct = db.execute(select(CompletedTrade).where(CompletedTrade.position_id == pos.id)).scalar_one_or_none() if pos else None
        trade_rows.append({
            "side": o.side, "ticker": o.ticker, "qty": o.filled_qty, "price": o.filled_avg_price,
            "filled_at": o.filled_at.isoformat() if o.filled_at else None,
            "news": ev.headline if ev else None, "source": ev.source.name if ev else None, "url": ev.url if ev else None,
            "thesis": entry_dec.thesis if entry_dec else None, "score": entry_dec.quality_score if entry_dec else None,
            "exit_rationale": entry_dec.exit_conditions if entry_dec else None,
            "exit_reason": pos.exit_reason if (pos and o.side == "sell") else None,
            "entry_price": pos.entry_price if pos else None,
            "realized_pnl": ct.realized_pnl if (ct and o.side == "sell") else None,
            "risk_checks_passed": sum(1 for c in (entry_dec.risk_checks or []) if c.get("passed")) if entry_dec else None,
        })
    decisions = db.execute(select(TradeDecision).where(TradeDecision.created_at >= since, TradeDecision.purpose == "entry")).scalars().all()
    rejected = [d for d in decisions if d.status == "rejected"]
    no_trade_reasons = Counter((d.rejection_reason or "").split(":")[0][:80] for d in decisions if d.status == "no_trade")
    events = db.execute(select(NewsEvent).where(NewsEvent.ingested_at >= since)).scalars().all()
    skip_reasons = Counter((e.prefilter_reason or "")[:60] for e in events if e.prefilter_status == "skipped")
    analyses = db.execute(select(func.count(NewsAnalysis.id)).where(NewsAnalysis.created_at >= since)).scalar_one()
    open_pos = db.execute(select(Position).where(Position.status.in_(("open", "closing", "opening")))).scalars().all()
    completed = db.execute(select(CompletedTrade).order_by(CompletedTrade.exit_at.desc())).scalars().all()
    learning = db.execute(select(LearningLog).where(LearningLog.created_at >= since)).scalars().all()
    from .views import _active_sources
    sources = _active_sources(db)
    cfg_changes = db.execute(select(ConfigurationHistory).where(ConfigurationHistory.created_at >= since)).scalars().all()
    warnings = db.execute(select(SystemEvent).where(SystemEvent.created_at >= since,
                                                    SystemEvent.severity.in_(("warning", "error", "critical")))
                          .order_by(SystemEvent.created_at.desc()).limit(25)).scalars().all()
    costs = db.execute(select(OperatingCost.service, OperatingCost.metric, func.sum(OperatingCost.quantity),
                              func.sum(OperatingCost.actual_charge_usd), func.sum(OperatingCost.estimated_cost_usd))
                       .group_by(OperatingCost.service, OperatingCost.metric)).all()
    last_tick = db.execute(select(SchedulerRun).where(SchedulerRun.job == "tick").order_by(SchedulerRun.started_at.desc()).limit(1)).scalar_one_or_none()
    exposure = []
    if st:
        for sym, p in st.positions.items():
            exposure.append({"ticker": sym, "market_value": p["market_value"], "pct": p["market_value"] / st.equity * 100 if st.equity else None,
                             "unrealized_pl": p.get("unrealized_pl")})
    realized_total = sum(c.realized_pnl for c in completed)
    return {
        "generated_at": now.isoformat(), "period_start": since.isoformat(), "quiet": not fills,
        "account": st.snapshot_values() if st else None, "starting_equity": STARTING_EQUITY,
        "realized_pnl_total": round(realized_total, 2),
        "unrealized_pnl_total": round(sum(e["unrealized_pl"] or 0 for e in exposure), 2) if st else None,
        "trades": trade_rows, "bought": sorted({o.ticker for o in bought}), "sold": sorted({o.ticker for o in sold}),
        "rejected": [{"ticker": d.ticker, "rule": d.rejection_rule, "reason": d.rejection_reason, "score": d.quality_score}
                     for d in rejected],
        "no_trade_reasons": no_trade_reasons.most_common(8), "prefilter_skips": skip_reasons.most_common(8),
        "events_ingested": len(events), "analyses": analyses, "decisions": len(decisions),
        "open_positions": [{"ticker": p.ticker, "qty": p.qty, "entry_price": p.entry_price, "status": p.status,
                            "stop": p.stop_price, "target": p.target_price,
                            "deadline_session": p.exit_deadline_session.isoformat() if p.exit_deadline_session else None,
                            "deadline_ist": mc.to_ist(p.exit_deadline_at) if p.exit_deadline_at else None} for p in open_pos],
        "earlier_outcomes": [{"ticker": c.ticker, "return_pct": c.return_pct, "pnl": c.realized_pnl, "exit_reason": c.exit_reason,
                              "exit_at": c.exit_at.isoformat()} for c in completed[:10]],
        "completed_count": len(completed), "target": COMPLETED_TRADE_TARGET,
        "learning": [{"source": db.get(NewsSource, l.source_id).name, "old": l.old_score, "new": l.new_score, "reason": l.reason}
                     for l in learning],
        "sources": [{"name": s.name, "credibility": s.credibility, "available": s.available, "last_error": s.last_error}
                    for s in sources],
        "exposure": exposure, "config_changes": [{"version": c.version, "changes": c.changes, "by": c.changed_by} for c in cfg_changes],
        "risk_limits": {"single_stock_cap_pct": MAX_SINGLE_STOCK_EXPOSURE_PCT, "max_total_exposure_pct": cfg["max_total_exposure_pct"],
                        "max_daily_loss_pct": cfg["max_daily_loss_pct"], "max_positions": cfg["max_simultaneous_positions"]},
        "total_exposure_pct": (st.long_market_value / st.equity * 100) if st and st.equity else None,
        "daily_pl_pct": ((st.equity - st.last_equity) / st.last_equity * 100) if st and st.last_equity else None,
        "warnings": [{"at": w.created_at.isoformat(), "severity": w.severity, "component": w.component, "message": w.message} for w in warnings],
        "costs": [{"service": c[0], "metric": c[1], "quantity": c[2], "actual_usd": c[3], "estimated_usd": c[4]} for c in costs],
        "actual_cost_usd": round(sum((c[3] or 0) for c in costs), 2),
        "reconciliation": get_state(db, "last_reconciliation"), "halt": get_state(db, "reconciliation_halt"),
        "emergency_halt": cfg.get("emergency_halt"),
        "last_tick": last_tick.started_at.isoformat() if last_tick else None,
    }


def quiet_explanation(d: Dict[str, Any]) -> str:
    parts = [f"{d['events_ingested']} news events were ingested, {d['analyses']} were analysed by Gemini and "
             f"{d['decisions']} trade decisions were evaluated; none resulted in a filled order."]
    if d["prefilter_skips"]:
        parts.append("Most common reasons events were not analysed: " + "; ".join(f"{r} ({n})" for r, n in d["prefilter_skips"][:4]) + ".")
    if d["no_trade_reasons"]:
        parts.append("Analysed events rejected by the investment criteria: " + "; ".join(f"{r} ({n})" for r, n in d["no_trade_reasons"][:4]) + ".")
    if d["rejected"]:
        parts.append("Trades blocked by the risk engine: " + "; ".join(f"{r['ticker']} — {r['rule']}" for r in d["rejected"][:5]) + ".")
    return " ".join(parts)


class Narrative(BaseModel):
    summary: str


def narrative(db: Session, gem: GeminiClient, d: Dict[str, Any], budget: int) -> str:
    prompt = ("Write a 3-4 sentence factual summary for the investment head using ONLY these figures. "
              "Do not add numbers that are not present. If quiet is true, say no trade was executed.\n" +
              str({k: d[k] for k in ("quiet", "account", "trades", "rejected", "open_positions", "completed_count", "halt")})[:6000])
    try:
        res, _ = gem.generate_json(db, prompt, {"type": "OBJECT", "properties": {"summary": {"type": "STRING"}},
                                                "required": ["summary"]}, Narrative, budget)
        return res.summary
    except (GeminiUnavailable, GeminiInvalidResponse) as e:
        return f"(AI narrative unavailable: {str(e)[:120]})"


def _money(x: Optional[float]) -> str:
    return "n/a" if x is None else f"${x:,.2f}"


def render(d: Dict[str, Any], session_label: str, ai_text: str) -> Dict[str, str]:
    e = html.escape
    a = d["account"] or {}
    L: List[str] = [f"Anchorline Capital — Daily pre-market report for the {session_label} session",
                    f"Generated {d['generated_at']} UTC. Paper trading (Alpaca Paper); no real money.", ""]
    L += ["PORTFOLIO", f"Starting equity {_money(d['starting_equity'])} | Current equity {_money(a.get('equity'))} | "
          f"Cash {_money(a.get('cash'))} | Buying power {_money(a.get('buying_power'))}",
          f"Realised P&L (all completed trades) {_money(d['realized_pnl_total'])} | Unrealised P&L {_money(d['unrealized_pnl_total'])} | "
          f"Exposure {d['total_exposure_pct']:.2f}%" if d["total_exposure_pct"] is not None else "Broker account unavailable — figures not shown.", ""]
    L.append("TRADING ACTIVITY (since previous report)")
    if d["quiet"]:
        L += [QUIET, quiet_explanation(d)]
    else:
        L.append(f"Bought: {', '.join(d['bought']) or 'none'} | Sold: {', '.join(d['sold']) or 'none'}")
        for t in d["trades"]:
            L.append(f"- {t['side'].upper()} {t['qty']:g} {t['ticker']} @ {_money(t['price'])} ({t['filled_at']})"
                     + (f" | exit reason {t['exit_reason']} | entry {_money(t['entry_price'])} | realised {_money(t['realized_pnl'])}" if t["side"] == "sell" else ""))
            L.append(f"  News: {t['news']} — {t['source']} — {t['url']}")
            L.append(f"  Score {t['score']} | risk checks passed {t['risk_checks_passed']} | Thesis: {(t['thesis'] or '')[:600]}")
            L.append(f"  Exit plan: {(t['exit_rationale'] or '')[:300]}")
    if d["rejected"]:
        L.append("Rejected by risk engine:")
        L += [f"- {r['ticker']}: {r['rule']} — {r['reason']}" for r in d["rejected"][:10]]
    L += ["", f"COMPLETED TRADES: {d['completed_count']} of {d['target']} target (tracked honestly; never forced)"]
    L += [f"- {c['ticker']} {c['return_pct']:+.2f}% ({_money(c['pnl'])}) exit {c['exit_reason']} {c['exit_at']}" for c in d["earlier_outcomes"]]
    L += ["", "OPEN POSITIONS AND UPCOMING MANDATORY EXITS"]
    L += [f"- {p['ticker']} {p['qty']:g} @ {_money(p['entry_price'])} stop {p['stop']} target {p['target']} — must close by {p['deadline_ist'] or 'n/a'}"
          for p in d["open_positions"]] or ["- none"]
    L += ["", "RISK", f"Single-stock hard cap {d['risk_limits']['single_stock_cap_pct']}% — current:"]
    L += [f"- {x['ticker']}: {x['pct']:.2f}%" for x in d["exposure"] if x["pct"] is not None] or ["- no positions"]
    L.append(f"Daily P&L {d['daily_pl_pct']:.2f}% vs limit -{d['risk_limits']['max_daily_loss_pct']}%" if d["daily_pl_pct"] is not None else "Daily P&L unavailable")
    if d["halt"]:
        L.append(f"TRADING HALT (reconciliation): {d['halt']}")
    if d["emergency_halt"]:
        L.append("EMERGENCY HALT is ON (entries disabled).")
    L += ["", "SOURCE LEARNING"]
    L += [f"- {l['source']}: {l['old']:.3f} -> {l['new']:.3f}. {l['reason']}" for l in d["learning"]] or ["- no new completed-trade evidence"]
    L += [f"- {s['name']}: credibility {s['credibility']:.2f}{'' if s['available'] else ' (UNAVAILABLE: ' + (s['last_error'] or '') + ')'}" for s in d["sources"]]
    if d["config_changes"]:
        L += ["", "CONFIGURATION CHANGES"] + [f"- v{c['version']} by {c['by']}: {c['changes']}" for c in d["config_changes"]]
    L += ["", "OPERATIONS", f"Last scheduler tick: {d['last_tick']}", f"Reconciliation: {d['reconciliation']}",
          f"Actual operating charges: ${d['actual_cost_usd']:.2f} (free tiers)."]
    L += [f"- {c['service']}/{c['metric']}: {c['quantity']:g}" for c in d["costs"]]
    L += ["Warnings/errors:"] + ([f"- [{w['severity']}] {w['component']}: {w['message'][:200]}" for w in d["warnings"]] or ["- none"])
    L += ["", "AI SUMMARY (Gemini; figures above are authoritative)", ai_text]
    text = "\n".join(L)
    body = "".join(f"<p style='margin:2px 0;font-family:Menlo,monospace;font-size:12px'>{e(x) if x else '&nbsp;'}</p>" for x in L)
    return {"text": text, "html": f"<div>{body}</div>"}
