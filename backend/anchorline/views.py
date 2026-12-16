"""Read models for the three dashboards. Each function returns only what that role may see."""
from __future__ import annotations

from datetime import timedelta, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from . import config_store as cs
from . import market_calendar as mc
from .models import (CompletedTrade, ConfigurationHistory, EmailReport, Family, FamilyAllocation,
                     IncomingEmail, LearningLog, NewsAnalysis, NewsEvent, NewsSource, OperatingCost, Order,
                     PortfolioSnapshot, Position, SchedulerRun, SourcePerformance, SystemEvent, TradeDecision, utcnow)
from .risk import AccountState, get_state
from .settings import COMPLETED_TRADE_TARGET, get_settings, MAX_SINGLE_STOCK_EXPOSURE_PCT, PILOT_END, PILOT_START, STARTING_EQUITY


def iso(d):
    if d is None:
        return None
    if hasattr(d, "tzinfo") and getattr(d, "tzinfo", None) is None and hasattr(d, "hour"):
        d = d.replace(tzinfo=timezone.utc)
    return d.isoformat()


def account_view(db: Session, live: Optional[AccountState]) -> Dict[str, Any]:
    if live:
        return {"source": "alpaca_live", "as_of": iso(live.fetched_at), "equity": live.equity, "cash": live.cash,
                "buying_power": live.buying_power, "long_market_value": live.long_market_value,
                "last_equity": live.last_equity, "positions": live.positions, "connected": True}
    snap = db.execute(select(PortfolioSnapshot).order_by(PortfolioSnapshot.created_at.desc()).limit(1)).scalar_one_or_none()
    if snap:
        return {"source": "last_snapshot", "as_of": iso(snap.created_at), "equity": snap.equity, "cash": snap.cash,
                "buying_power": snap.buying_power, "long_market_value": snap.long_market_value,
                "last_equity": snap.last_equity, "positions": {}, "connected": False}
    return {"source": "unavailable", "connected": False, "equity": None, "cash": None, "buying_power": None,
            "long_market_value": None, "last_equity": None, "positions": {}, "as_of": None}


def equity_curve(db: Session) -> List[Dict[str, Any]]:
    rows = db.execute(select(PortfolioSnapshot).order_by(PortfolioSnapshot.created_at)).scalars().all()
    return [{"t": iso(r.created_at), "equity": r.equity, "cash": r.cash} for r in rows]


def _event_dict(ev: Optional[NewsEvent]) -> Optional[Dict[str, Any]]:
    if not ev:
        return None
    return {"id": ev.id, "headline": ev.headline, "url": ev.url, "source": ev.source.name, "category": ev.source_category,
            "published_at": iso(ev.published_at), "ingested_at": iso(ev.ingested_at), "ticker": ev.ticker,
            "classification": ev.classification, "duplicate_status": ev.duplicate_status,
            "verification_status": ev.verification_status, "is_stale": ev.is_stale,
            "prefilter_status": ev.prefilter_status, "prefilter_reason": ev.prefilter_reason,
            "source_reliability": ev.source_reliability, "cluster_id": ev.cluster_id}


def decision_dict(db: Session, d: TradeDecision, detail: bool = False) -> Dict[str, Any]:
    ev = db.get(NewsEvent, d.event_id) if d.event_id else None
    out = {"id": d.id, "uid": d.decision_uid, "created_at": iso(d.created_at), "ticker": d.ticker, "decision": d.decision,
           "purpose": d.purpose, "status": d.status, "quality_score": d.quality_score, "confidence": d.confidence,
           "proposed_qty": d.proposed_qty, "proposed_notional": d.proposed_notional, "limit_price": d.limit_price,
           "rejection_rule": d.rejection_rule, "rejection_reason": d.rejection_reason, "event": _event_dict(ev),
           "thesis": d.thesis, "config_version": d.config_version}
    if detail:
        an = db.get(NewsAnalysis, d.analysis_id) if d.analysis_id else None
        out.update(score_breakdown=d.score_breakdown, risk_checks=d.risk_checks, account_values=d.account_values,
                   entry_conditions=d.entry_conditions, exit_conditions=d.exit_conditions,
                   invalidation_conditions=d.invalidation_conditions, stop_price=d.stop_price, target_price=d.target_price,
                   analysis=an.analysis if an else None, analysis_status=an.status if an else None,
                   analysis_model=an.model if an else None,
                   orders=[{"client_order_id": o.client_order_id, "broker_order_id": o.broker_order_id, "side": o.side,
                            "qty": o.qty, "status": o.status, "filled_qty": o.filled_qty, "filled_avg_price": o.filled_avg_price,
                            "submitted_at": iso(o.submitted_at), "filled_at": iso(o.filled_at), "error": o.error}
                           for o in db.execute(select(Order).where(Order.decision_id == d.id)).scalars()])
    return out


def positions_list(db: Session, live: Optional[AccountState]) -> List[Dict[str, Any]]:
    out = []
    for p in db.execute(select(Position).where(Position.status.in_(("opening", "open", "closing"))).order_by(Position.created_at)).scalars():
        lp = (live.positions.get(p.ticker) if live else None) or {}
        dec = db.get(TradeDecision, p.entry_decision_id)
        ev = db.get(NewsEvent, dec.event_id) if dec and dec.event_id else None
        out.append({"id": p.id, "ticker": p.ticker, "status": p.status, "qty": p.qty, "entry_price": p.entry_price,
                    "current_price": lp.get("current_price"), "market_value": lp.get("market_value"),
                    "unrealized_pl": lp.get("unrealized_pl"), "opened_at": iso(p.opened_at),
                    "opened_session": iso(p.opened_session), "exit_deadline_session": iso(p.exit_deadline_session),
                    "exit_deadline_at": iso(p.exit_deadline_at),
                    "exit_deadline_ist": mc.to_ist(p.exit_deadline_at) if p.exit_deadline_at else None,
                    "stop_price": p.stop_price, "target_price": p.target_price, "decision_id": dec.id if dec else None,
                    "news_headline": ev.headline if ev else None, "news_url": ev.url if ev else None,
                    "news_source": ev.source.name if ev else None, "sector": p.sector,
                    "exposure_pct": (lp.get("market_value") / live.equity * 100) if (live and lp.get("market_value") and live.equity) else None})
    return out


def completed_list(db: Session) -> List[Dict[str, Any]]:
    out = []
    for c in db.execute(select(CompletedTrade).order_by(CompletedTrade.exit_at.desc())).scalars():
        pos = db.get(Position, c.position_id)
        dec = db.get(TradeDecision, pos.entry_decision_id) if pos else None
        ev = db.get(NewsEvent, c.event_id) if c.event_id else None
        out.append({"id": c.id, "ticker": c.ticker, "qty": c.qty, "entry_price": c.entry_price, "exit_price": c.exit_price,
                    "entry_at": iso(c.entry_at), "exit_at": iso(c.exit_at), "realized_pnl": c.realized_pnl,
                    "return_pct": c.return_pct, "holding_sessions": c.holding_sessions, "exit_reason": c.exit_reason,
                    "decision_id": dec.id if dec else None, "quality_score": dec.quality_score if dec else None,
                    "thesis": dec.thesis if dec else None, "news_headline": ev.headline if ev else None,
                    "news_url": ev.url if ev else None, "news_source": ev.source.name if ev else None})
    return out


def _active_sources(db: Session) -> List[NewsSource]:
    from .config_store import current_config
    from .news.ingest import active_source_keys
    keys = active_source_keys(current_config(db)[1])
    return [s for s in db.execute(select(NewsSource).order_by(NewsSource.category, NewsSource.name)).scalars()
            if s.key in keys]


def sources_list(db: Session) -> List[Dict[str, Any]]:
    out = []
    for s in _active_sources(db):
        perf = db.execute(select(SourcePerformance).where(SourcePerformance.source_id == s.id)).scalars().all()
        events = db.execute(select(func.count(NewsEvent.id)).where(NewsEvent.source_id == s.id)).scalar_one()
        out.append({"id": s.id, "key": s.key, "name": s.name, "category": s.category, "url": s.url,
                    "base_credibility": s.base_credibility, "credibility": s.credibility, "version": s.credibility_version,
                    "available": s.available, "last_success_at": iso(s.last_success_at), "last_error": s.last_error, "last_error_at": iso(s.last_error_at),
                    "events": events,
                    "performance": [{"dimension": p.dimension, "n": p.n, "mean": round(p.mean, 3),
                                     "ci_low": p.ci_low, "ci_high": p.ci_high} for p in perf]})
    return out


def costs_summary(db: Session) -> Dict[str, Any]:
    rows = db.execute(select(OperatingCost).order_by(OperatingCost.day)).scalars().all()
    return {"actual_total_usd": round(sum(r.actual_charge_usd or 0 for r in rows), 2),
            "estimated_total_usd": round(sum(r.estimated_cost_usd or 0 for r in rows), 4),
            "rows": [{"day": iso(r.day), "service": r.service, "metric": r.metric, "quantity": r.quantity,
                      "free_tier_limit": r.free_tier_limit, "actual_usd": r.actual_charge_usd,
                      "estimated_usd": r.estimated_cost_usd} for r in rows]}


def health(db: Session, live_error: Optional[str]) -> Dict[str, Any]:
    last_tick = get_state(db, "last_tick")
    srcs = _active_sources(db)
    last_report = db.execute(select(EmailReport).where(EmailReport.kind == "daily_report").order_by(EmailReport.created_at.desc()).limit(1)).scalar_one_or_none()
    gem_err = db.execute(select(SystemEvent).where(SystemEvent.component == "gemini").order_by(SystemEvent.created_at.desc()).limit(1)).scalar_one_or_none()
    recent = db.execute(select(SystemEvent).order_by(SystemEvent.created_at.desc()).limit(40)).scalars().all()
    runs = db.execute(select(SchedulerRun).where(SchedulerRun.job != "tick").order_by(SchedulerRun.started_at.desc()).limit(20)).scalars().all()
    stale = True
    if last_tick:
        from datetime import datetime
        stale = utcnow() - datetime.fromisoformat(last_tick["at"]) > timedelta(minutes=10)
    return {
        "scheduler": {"last_tick": last_tick, "stale": stale},
        "alpaca": {"ok": live_error is None, "error": live_error},
        "reconciliation": get_state(db, "last_reconciliation"), "halt": get_state(db, "reconciliation_halt"),
        "news_sources": {"total": len(srcs), "available": sum(1 for s in srcs if s.available)},
        "gemini": {"last_issue": gem_err.message if gem_err else None, "at": iso(gem_err.created_at) if gem_err else None},
        "email": {"last_report_status": last_report.status if last_report else None,
                  "last_report_at": iso(last_report.created_at) if last_report else None,
                  "last_report_error": last_report.error if last_report else None,
                  "provider": get_settings().email_provider,
                  "relay_last_seen": get_state(db, "mail_relay_last_seen")},
        "events": [{"at": iso(e.created_at), "severity": e.severity, "component": e.component, "message": e.message} for e in recent],
        "runs": [{"job": r.job, "slot": r.slot, "status": r.status, "at": iso(r.started_at), "error": r.error} for r in runs],
    }


# Values that stay in the database but are never sent to the dashboards (personal addresses).
PRIVATE_CONFIG_KEYS = {"squad_email_bcc"}


def _hide(key: str, value: Any) -> Any:
    if key not in PRIVATE_CONFIG_KEYS:
        return value
    n = len(value) if isinstance(value, list) else int(bool(value))
    return f"{n} address{'es' if n != 1 else ''} (hidden)"


def public_config(cfg: Dict[str, Any]) -> Dict[str, Any]:
    return {k: _hide(k, v) for k, v in cfg.items()}


def public_changes(changes: Any) -> Any:
    if not isinstance(changes, dict):
        return changes
    return {k: ({kk: _hide(k, vv) for kk, vv in v.items()} if isinstance(v, dict) else _hide(k, v)) for k, v in changes.items()}


def public_changed_by(by: Optional[str]) -> Optional[str]:
    """Only roles and the authorised email address are shown, never a person's name or the tool used."""
    if by and by.lower().startswith("owner"):
        return "Owner"
    return by


def public_sender(address: Optional[str], authorised: bool) -> Optional[str]:
    """Unauthorised senders are shown by domain only."""
    if authorised or not address or "@" not in address:
        return address
    return "someone at " + address.rsplit("@", 1)[1]


def karthik_overview(db: Session, live: Optional[AccountState], live_error: Optional[str]) -> Dict[str, Any]:
    acct = account_view(db, live)
    completed = completed_list(db)
    realized = sum(c["realized_pnl"] for c in completed)
    positions = positions_list(db, live)
    unreal = sum((p["unrealized_pl"] or 0) for p in positions) if live else None
    ver, cfg = cs.current_config(db)
    history = db.execute(select(ConfigurationHistory).order_by(ConfigurationHistory.version.desc())).scalars().all()
    decisions = db.execute(select(TradeDecision).order_by(TradeDecision.created_at.desc()).limit(150)).scalars().all()
    learning = db.execute(select(LearningLog).order_by(LearningLog.created_at.desc()).limit(50)).scalars().all()
    emails_in = db.execute(select(IncomingEmail).order_by(IncomingEmail.received_at.desc()).limit(30)).scalars().all()
    reports = db.execute(select(EmailReport).where(EmailReport.kind != "test").order_by(EmailReport.created_at.desc()).limit(30)).scalars().all()
    exposure = (acct["long_market_value"] / acct["equity"] * 100) if acct.get("equity") else None
    return {
        "account": acct, "starting_equity": STARTING_EQUITY,
        "pnl": {"realized": round(realized, 2), "unrealized": unreal,
                "total_return_pct": ((acct["equity"] / STARTING_EQUITY - 1) * 100) if acct.get("equity") else None},
        "equity_curve": equity_curve(db), "positions": positions, "completed_trades": completed,
        "target": {"completed": len(completed), "target": COMPLETED_TRADE_TARGET, "pilot_start": iso(PILOT_START), "pilot_end": iso(PILOT_END)},
        "decisions": [decision_dict(db, d) for d in decisions],
        "risk": {"single_stock_cap_pct": MAX_SINGLE_STOCK_EXPOSURE_PCT, "exposure_pct": exposure,
                 "max_total_exposure_pct": cfg["max_total_exposure_pct"], "max_positions": cfg["max_simultaneous_positions"],
                 "open_positions": len(positions), "max_daily_loss_pct": cfg["max_daily_loss_pct"],
                 "daily_pl_pct": ((acct["equity"] - acct["last_equity"]) / acct["last_equity"] * 100) if acct.get("equity") and acct.get("last_equity") else None,
                 "emergency_halt": cfg["emergency_halt"], "reconciliation_halt": get_state(db, "reconciliation_halt"),
                 "per_ticker": [{"ticker": p["ticker"], "pct": p["exposure_pct"]} for p in positions]},
        "sources": sources_list(db),
        "learning": [{"at": iso(l.created_at), "source": db.get(NewsSource, l.source_id).name, "old": l.old_score,
                      "new": l.new_score, "version": l.version, "reason": l.reason, "dimensions": l.dimensions,
                      "evidence": l.evidence, "period": l.evaluation_period} for l in learning],
        "config": {"version": ver, "values": public_config(cfg),
                   "history": [{"version": h.version, "previous": h.previous_version, "changes": public_changes(h.changes), "by": public_changed_by(h.changed_by),
                                "reason": h.reason, "effective_from": iso(h.effective_from), "at": iso(h.created_at),
                                "email_id": h.source_email_id} for h in history]},
        "incoming_emails": [{"id": e.id, "at": iso(e.received_at), "from": public_sender(e.from_address, bool(e.sender_authorised)), "subject": e.subject,
                             "authorised": e.sender_authorised, "classification": e.classification, "outcome": e.outcome,
                             "interpretation": e.interpretation, "validation": e.validation, "config_version": e.config_version}
                            for e in emails_in],
        "email_reports": [{"id": r.id, "kind": r.kind, "at": iso(r.created_at), "to": r.recipient, "subject": r.subject,
                           "status": r.status, "resend_id": r.resend_id, "error": r.error} for r in reports],
        "costs": costs_summary(db), "health": health(db, live_error),
    }


def news_feed(db: Session, limit: int = 200) -> List[Dict[str, Any]]:
    out = []
    events = db.execute(select(NewsEvent).options(selectinload(NewsEvent.source))
                        .order_by(NewsEvent.ingested_at.desc()).limit(limit)).scalars().all()
    ids = [e.id for e in events]
    analyses = {a.event_id: a for a in db.execute(select(NewsAnalysis).where(NewsAnalysis.event_id.in_(ids))).scalars()} if ids else {}
    for ev in events:  # two queries in total, not one per event (the database may be far away)
        d = _event_dict(ev)
        an = analyses.get(ev.id)
        d["analysis"] = ({"status": an.status, "decision": an.recommended_decision, "confidence": an.confidence,
                          "summary": (an.analysis or {}).get("event_summary"), "materiality": (an.analysis or {}).get("materiality")}
                         if an else None)
        out.append(d)
    return out


# ---------------------------------------------------------------- family
def family_view(db: Session, family_id: int, live: Optional[AccountState]) -> Dict[str, Any]:
    fam = db.get(Family, family_id)
    alloc = db.execute(select(FamilyAllocation).where(FamilyAllocation.family_id == family_id)
                       .order_by(FamilyAllocation.effective_from.desc()).limit(1)).scalar_one_or_none()
    if not fam or not alloc:
        return {"available": False, "reason": "No allocation configured for this family."}
    share = alloc.allocation_pct / 100
    acct = account_view(db, live)
    completed = completed_list(db)
    positions = positions_list(db, live)
    realized = sum(c["realized_pnl"] for c in completed)
    unreal = sum((p["unrealized_pl"] or 0) for p in positions) if live else None
    txns = [{"date": c["exit_at"], "ticker": c["ticker"], "type": "round trip (closed)",
             "family_qty": round(c["qty"] * share, 4), "entry_price": c["entry_price"], "exit_price": c["exit_price"],
             "family_pnl": round(c["realized_pnl"] * share, 2)} for c in completed]
    txns += [{"date": p["opened_at"], "ticker": p["ticker"], "type": "open position", "family_qty": round((p["qty"] or 0) * share, 4),
              "entry_price": p["entry_price"], "exit_price": None,
              "family_pnl": round((p["unrealized_pl"] or 0) * share, 2) if p["unrealized_pl"] is not None else None} for p in positions]
    return {
        "available": True, "family": {"name": fam.name, "is_demo": fam.is_demo},
        "allocation": {"pct": alloc.allocation_pct, "capital": alloc.allocated_capital, "is_demo": alloc.is_demo, "note": alloc.note},
        "value": round(acct["equity"] * share, 2) if acct.get("equity") else None, "as_of": acct.get("as_of"),
        "data_source": acct["source"],
        "realized_pnl": round(realized * share, 2), "unrealized_pnl": round(unreal * share, 2) if unreal is not None else None,
        "exposure_pct": (acct["long_market_value"] / acct["equity"] * 100) if acct.get("equity") else None,
        "transactions": sorted(txns, key=lambda t: t["date"] or "", reverse=True),
        "chart": [{"t": p["t"], "value": round(p["equity"] * share, 2)} for p in equity_curve(db)],
        "period": {"start": iso(PILOT_START), "end": iso(PILOT_END)},
    }


# ---------------------------------------------------------------- owner
def owner_view(db: Session, live: Optional[AccountState], live_error: Optional[str]) -> Dict[str, Any]:
    acct = account_view(db, live)
    completed = completed_list(db)
    positions = positions_list(db, live)
    wins = [c for c in completed if c["realized_pnl"] > 0]
    ranked = sorted(completed, key=lambda c: c["return_pct"])
    major = db.execute(select(NewsAnalysis).where(NewsAnalysis.status == "ok").order_by(NewsAnalysis.created_at.desc()).limit(40)).scalars().all()
    major_items = []
    for an in major:
        a = an.analysis or {}
        if (a.get("materiality") or 0) >= 0.6:
            ev = db.get(NewsEvent, an.event_id)
            major_items.append({"headline": ev.headline, "url": ev.url, "source": ev.source.name, "ticker": ev.ticker,
                                "at": iso(ev.published_at), "decision": an.recommended_decision})
    _, cfg = cs.current_config(db)
    h = health(db, live_error)
    return {
        "account": {k: acct.get(k) for k in ("equity", "cash", "as_of", "source", "connected")},
        "total_return_pct": ((acct["equity"] / STARTING_EQUITY - 1) * 100) if acct.get("equity") else None,
        "completed_trades": len(completed), "target": COMPLETED_TRADE_TARGET, "open_positions": len(positions),
        "open_positions_list": [{"ticker": p["ticker"], "unrealized_pl": p["unrealized_pl"], "deadline": p["exit_deadline_ist"]} for p in positions],
        "best": ranked[-1] if ranked else None, "worst": ranked[0] if ranked else None,
        "win_rate": {"rate": (len(wins) / len(completed) * 100) if completed else None, "wins": len(wins), "n": len(completed)},
        "sources": [{"name": s["name"], "credibility": s["credibility"], "available": s["available"]} for s in sources_list(db)],
        "major_news": major_items[:8],
        "risk": {"exposure_pct": (acct["long_market_value"] / acct["equity"] * 100) if acct.get("equity") else None,
                 "halted": bool(get_state(db, "reconciliation_halt") or cfg["emergency_halt"]),
                 "halt_reason": get_state(db, "reconciliation_halt") or ("emergency halt" if cfg["emergency_halt"] else None)},
        "operating_cost_usd": costs_summary(db)["actual_total_usd"],
        "activity": {"last_tick": h["scheduler"]["last_tick"], "scheduler_stale": h["scheduler"]["stale"],
                     "events_today": db.execute(select(func.count(NewsEvent.id)).where(NewsEvent.ingested_at >= utcnow() - timedelta(hours=24))).scalar_one(),
                     "decisions_today": db.execute(select(func.count(TradeDecision.id)).where(TradeDecision.created_at >= utcnow() - timedelta(hours=24))).scalar_one()},
        "equity_curve": equity_curve(db),
    }
