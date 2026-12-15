"""The autonomous loop. One call to `tick()` performs every job that is due, idempotently.

Triggered every minute by Supabase pg_cron (HTTP) and every 5 minutes by GitHub Actions as a backup.
A DB lease lock prevents overlapping ticks; scheduler_runs(job, slot) prevents duplicate once-per-slot jobs.
"""
from __future__ import annotations

import traceback
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Dict, Optional

import httpx
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from . import config_store as cs
from . import market_calendar as mc
from .analysis import analyse_event, expire_stale_pending, prefilter
from .clients.alpaca import AlpacaClient, BrokerError, PaperModeError
from .clients.gemini import GeminiClient
from .clients.mailer import make_mailer
from .decision import decide, record_no_trade
from .email_commands import process_email
from .execution import (exit_reason_for, reconcile, refresh_orders, submit, submit_exit, sync_fills,
                        update_positions_from_orders)
from .learning import update_from_trade
from .market import take_snapshot
from .models import (CompletedTrade, EmailReport, IncomingEmail, JobLock, LearningLog, MarketSnapshot, NewsAnalysis,
                     NewsEvent, PortfolioSnapshot, Position, SchedulerRun, TradeDecision, utcnow)
from .news.ingest import run_ingestion
from .notify import alert, send_email
from .ops import add_usage, record_event
from .reports import collect, narrative, render
from .risk import AccountState, get_state, load_account_state, set_state
from .settings import PILOT_END, PILOT_START, get_settings

LOCK_TTL = timedelta(minutes=4)
GEMINI_RESERVE = 3  # calls kept back each day for email instructions and the report narrative
MAX_ANALYSES_PER_TICK = 3


def aw(d: Optional[datetime]) -> Optional[datetime]:
    return d if d is None or d.tzinfo else d.replace(tzinfo=timezone.utc)


@dataclass
class Deps:
    alpaca: Optional[Any]
    gemini: GeminiClient
    mailer: Any
    http: httpx.Client
    alpaca_error: Optional[str] = None


def build_deps() -> Deps:
    err = None
    try:
        alp = AlpacaClient()
    except PaperModeError as e:
        alp, err = None, str(e)
    return Deps(alpaca=alp, gemini=GeminiClient(), mailer=make_mailer(),
                http=httpx.Client(timeout=20.0, follow_redirects=True), alpaca_error=err)


# ---------------------------------------------------------------------------
def acquire_lock(db: Session, name: str, holder: str, now: datetime) -> bool:
    row = db.get(JobLock, name)
    if row is None:
        try:
            with db.begin_nested():
                db.add(JobLock(name=name, holder=holder, expires_at=now + LOCK_TTL))
                db.flush()
            db.commit()
            return True
        except IntegrityError:
            db.rollback()
            row = db.get(JobLock, name)
    if row and aw(row.expires_at) and aw(row.expires_at) > now and row.holder != holder:
        return False
    # take over an expired lock atomically (compare-and-set on the old holder)
    from sqlalchemy import update
    res = db.execute(update(JobLock).where(JobLock.name == name, JobLock.holder == (row.holder if row else None))
                     .values(holder=holder, expires_at=now + LOCK_TTL))
    db.commit()
    return res.rowcount == 1


def release_lock(db: Session, name: str, holder: str) -> None:
    row = db.get(JobLock, name)
    if row and row.holder == holder:
        row.expires_at = utcnow() - timedelta(seconds=1)
        db.commit()


def claim_slot(db: Session, job: str, slot: str, trigger: str) -> Optional[SchedulerRun]:
    """Insert a scheduler_runs row; returns None if that job/slot already ran (duplicate prevention)."""
    try:
        with db.begin_nested():
            run = SchedulerRun(job=job, slot=slot, trigger=trigger, status="running")
            db.add(run)
            db.flush()
        db.commit()
        return run
    except IntegrityError:
        db.rollback()
        return None


def finish(db: Session, run: SchedulerRun, status: str, detail: Any = None, error: Optional[str] = None) -> None:
    run.status, run.finished_at, run.detail, run.error = status, utcnow(), detail, error
    db.commit()


def run_job(db: Session, name: str, fn: Callable[[], Any], results: Dict[str, Any]) -> Any:
    try:
        out = fn()
        db.commit()
        results[name] = out if out is not None else "ok"
        return out
    except Exception as e:  # one failing job never stops the rest
        db.rollback()
        results[name] = f"error: {e}"
        record_event(db, "error", f"job:{name}", f"{e.__class__.__name__}: {e}", {"trace": traceback.format_exc()[-1500:]})
        db.commit()
        return None


# ---------------------------------------------------------------------------
def tick(db: Session, deps: Deps, trigger: str = "cron", now: Optional[datetime] = None) -> Dict[str, Any]:
    now = now or utcnow()
    holder = str(uuid.uuid4())
    if not acquire_lock(db, "tick", holder, now):
        return {"skipped": "another tick is running"}
    results: Dict[str, Any] = {}
    run = claim_slot(db, "tick", now.strftime("%Y-%m-%dT%H:%M") + f":{holder[:6]}", trigger)
    try:
        cs.ensure_initial_config(db)
        db.commit()
        cfg_version, cfg = cs.current_config(db, now)
        settings = get_settings()
        add_usage(db, "scheduler", "ticks", 1)

        # 1. market calendar (daily)
        if deps.alpaca:
            slot = f"calendar:{now.date()}"
            if not db.execute(select(SchedulerRun.id).where(SchedulerRun.job == "calendar", SchedulerRun.slot == slot)).first():
                def _cal():
                    n = mc.sync_calendar(db, deps.alpaca, now.date() - timedelta(days=10), now.date() + timedelta(days=30))
                    r = claim_slot(db, "calendar", slot, trigger)
                    if r:
                        finish(db, r, "ok", {"sessions": n})
                    return n
                run_job(db, "calendar", _cal, results)

        # 2. live broker state (fail closed)
        st: Optional[AccountState] = None
        if deps.alpaca is None:
            results["alpaca"] = f"not available: {deps.alpaca_error}"
        else:
            try:
                st = load_account_state(deps.alpaca)
                results["alpaca"] = "paper account verified"
            except PaperModeError as e:
                record_event(db, "critical", "alpaca", f"Paper mode verification failed: {e}")
                alert(db, deps.mailer, settings.alert_recipient, "ALERT: Alpaca paper verification failed", str(e))
                results["alpaca"] = f"paper verification failed: {e}"
            except BrokerError as e:
                record_event(db, "error", "alpaca", f"Broker unavailable: {e}")
                results["alpaca"] = f"broker error: {e}"
            db.commit()

        # 3. incoming email instructions
        def _emails():
            n = 0
            for row in db.execute(select(IncomingEmail).where(IncomingEmail.outcome == "pending")).scalars().all():
                process_email(db, row, deps.mailer, deps.gemini, now)
                db.commit()
                n += 1
            return n
        run_job(db, "emails", _emails, results)
        cfg_version, cfg = cs.current_config(db, now)  # config may have changed

        # 4. news ingestion
        run_job(db, "ingest", lambda: run_ingestion(db, cfg, deps.http, settings, now), results)

        # 5. orders, fills, positions, learning
        if deps.alpaca and st:
            def _orders():
                changed = refresh_orders(db, deps.alpaca)
                fills = sync_fills(db, deps.alpaca)
                update_positions_from_orders(db)
                db.flush()
                learned = 0
                for ct in db.execute(select(CompletedTrade)).scalars():
                    if update_from_trade(db, ct):
                        learned += 1
                return {"orders_changed": len(changed), "new_fills": fills, "learning_updates": learned}
            run_job(db, "orders", _orders, results)
            try:
                st = load_account_state(deps.alpaca)  # re-read after order updates
            except (PaperModeError, BrokerError) as e:
                st = None
                record_event(db, "error", "alpaca", f"Account re-read failed: {e}")
            if st:
                rec = run_job(db, "reconcile", lambda: reconcile(db, st), results)
                if rec and not rec["ok"]:
                    alert(db, deps.mailer, settings.alert_recipient, "ALERT: broker/internal reconciliation mismatch",
                          str(rec["mismatches"]))
                    db.commit()

        # 6. position monitoring and exits (during the session only)
        if deps.alpaca and st and st.clock_is_open:
            def _exits():
                out = []
                for pos in db.execute(select(Position).where(Position.status == "open")).scalars().all():
                    price = None
                    try:
                        snap = deps.alpaca.snapshot(pos.ticker) or {}
                        price = (snap.get("latestTrade") or {}).get("p")
                    except BrokerError as e:
                        record_event(db, "warning", "monitor", f"Price unavailable for {pos.ticker}: {e}")
                    reason = exit_reason_for(db, pos, price, now, cfg)
                    if reason:
                        o = submit_exit(db, deps.alpaca, pos, st, reason)
                        out.append({"ticker": pos.ticker, "reason": reason, "order": o.status if o else "blocked"})
                        if o is None or o.status == "rejected":
                            alert(db, deps.mailer, settings.alert_recipient, f"ALERT: exit failed for {pos.ticker}",
                                  f"{reason}: {pos.last_exit_error}")
                return out
            run_job(db, "exits", _exits, results)
        elif deps.alpaca and st:
            overdue = [p.ticker for p in db.execute(select(Position).where(Position.status == "open")).scalars()
                       if p.exit_deadline_at and aw(p.exit_deadline_at) < now]
            if overdue:
                record_event(db, "critical", "monitor", f"Positions past mandatory deadline while market closed: {overdue}; "
                                                         "will exit at next open")
                db.commit()

        # 7. analysis (budgeted)
        def _analyse():
            expire_stale_pending(db, cfg, now)
            budget = int(cfg["gemini_daily_call_budget"])
            remaining = budget - deps.gemini.calls_today(db) - GEMINI_RESERVE
            if remaining <= 0 or not deps.gemini.api_key:
                return {"analysed": 0, "reason": "Gemini budget reserved/exhausted or not configured"}
            limit = int(min(remaining, MAX_ANALYSES_PER_TICK))
            selected = prefilter(db, cfg, limit * 4)  # extra candidates: some fail the liquidity screen below
            done = []
            sess = mc.next_session(db, now)
            watch = set(cfg.get("watchlist") or [])
            for ev in selected:
                if len(done) >= limit:
                    ev.prefilter_status, ev.prefilter_reason = "pending", "deferred: analysis budget for this tick used"
                    continue
                snap = None
                if deps.alpaca:
                    try:
                        snap = take_snapshot(db, deps.alpaca, ev.ticker, aw(sess.open_at) if sess else None,
                                             aw(sess.close_at) if sess else None, now)
                    except BrokerError as e:
                        record_event(db, "warning", "market", f"Snapshot failed for {ev.ticker}: {e}")
                if ev.ticker not in watch:
                    # screen non-watchlist names BEFORE spending a Gemini call
                    if snap is None or (snap.price or 0) < cfg["min_price"] or (snap.avg_volume_20d or 0) < cfg["min_avg_volume"]:
                        ev.prefilter_status = "skipped"
                        ev.prefilter_reason = ("not on watchlist and fails liquidity screen" if snap else
                                               "not on watchlist and no market data to screen liquidity")
                        continue
                an = analyse_event(db, deps.gemini, ev, snap, budget - GEMINI_RESERVE)
                db.commit()
                done.append({"event": ev.id, "ticker": ev.ticker, "status": an.status, "rec": an.recommended_decision})
            return {"analysed": len(done), "items": done}
        run_job(db, "analyse", _analyse, results)

        # 8. decisions + risk + execution (market open only)
        if deps.alpaca and st and st.clock_is_open:
            def _decide():
                out = []
                decided = {c for (c,) in db.execute(select(TradeDecision.cluster_id).where(TradeDecision.cluster_id.isnot(None)))}
                rows = db.execute(select(NewsAnalysis).where(NewsAnalysis.status.in_(("ok", "invalid_schema")))
                                  .order_by(NewsAnalysis.created_at)).scalars().all()
                for an in rows:
                    if an.cluster_id in decided:
                        continue
                    ev = db.get(NewsEvent, an.event_id)
                    pub = aw(ev.published_at)
                    if pub is None or now - pub > timedelta(hours=float(cfg["max_news_age_hours"])):
                        record_no_trade(db, ev, an, cfg_version, "news became stale before it could be traded "
                                        f"(older than {cfg['max_news_age_hours']}h at market open)")
                        decided.add(an.cluster_id)
                        db.commit()
                        continue
                    try:
                        sess = mc.session_containing(db, now)
                        snap = take_snapshot(db, deps.alpaca, ev.ticker, aw(sess.open_at) if sess else None,
                                             aw(sess.close_at) if sess else None, now)
                        asset = deps.alpaca.asset(ev.ticker) or {}
                    except BrokerError as e:
                        record_event(db, "warning", "market", f"Market data failed for {ev.ticker}: {e}")
                        continue
                    tradable = bool(asset.get("tradable")) and asset.get("status") == "active"
                    live_st = load_account_state(deps.alpaca)  # fresh read for every decision
                    d = decide(db, ev, an, snap, live_st, cfg, cfg_version, tradable, now)
                    decided.add(an.cluster_id)
                    if d is None:
                        db.rollback()
                        continue
                    db.commit()
                    if d.status == "approved":
                        pos = Position(ticker=d.ticker, entry_decision_id=d.id, status="opening",
                                       sector=(cfg.get("sectors") or {}).get(d.ticker), invalidation=d.invalidation_conditions,
                                       exit_rationale=d.exit_conditions)
                        db.add(pos)
                        db.flush()
                        o = submit(db, deps.alpaca, d, "buy", d.proposed_qty, "limit", d.limit_price, pos)
                        d.status = "submitted" if o.status not in ("rejected",) else "failed"
                        if o.status == "rejected":
                            pos.status, pos.exit_reason = "void", "entry order rejected"
                        db.commit()
                    out.append({"ticker": d.ticker, "decision": d.decision, "status": d.status,
                                "score": d.quality_score, "rule": d.rejection_rule})
                return out
            run_job(db, "decide", _decide, results)

        # 9. daily report (once per session, before the open)
        def _report():
            sess = mc.next_session(db, now)
            if not sess:
                return "no upcoming session in calendar"
            open_at, close_at = aw(sess.open_at), aw(sess.close_at)
            if not (open_at - timedelta(minutes=int(cfg["report_lead_minutes"])) <= now < close_at):
                return f"not in report window (next open {open_at.isoformat()})"
            if not (PILOT_START <= sess.session_date <= PILOT_END + timedelta(days=7)):
                return "outside pilot reporting period"
            r = claim_slot(db, "daily_report", f"daily_report:{sess.session_date}", trigger)
            if r is None:
                return "already sent for this session"
            prev = db.execute(select(EmailReport).where(EmailReport.kind == "daily_report",
                                                      EmailReport.status.in_(("sent", "queued", "sending")))
                              .order_by(EmailReport.created_at.desc()).limit(1)).scalar_one_or_none()
            since = aw(prev.created_at) if prev else now - timedelta(hours=24)
            data = collect(db, st, since, cfg, now)
            ai = narrative(db, deps.gemini, data, int(cfg["gemini_daily_call_budget"])) if deps.gemini.api_key else "(AI narrative not configured)"
            late = "" if now < open_at else " (LATE: sent after the open because the system was unavailable earlier)"
            out = render(data, f"{sess.session_date} US{late}", ai)
            to = cfg.get("report_recipient") or settings.report_recipient
            rep = send_email(db, deps.mailer, "daily_report", to,
                             f"Anchorline daily report — {sess.session_date}" + (" — No trade executed" if data["quiet"] else ""),
                             out["html"], out["text"], report_date=sess.session_date, idempotency_key=f"daily-{sess.session_date}")
            finish(db, r, "ok" if rep.status in ("sent", "queued") else "error",
                   {"email_report_id": rep.id, "status": rep.status}, rep.error)
            if rep.status not in ("sent", "queued"):  # queued = Gmail relay will send and confirm
                # allow a retry on a later tick
                db.delete(r)
                db.commit()
            return {"status": rep.status, "quiet": data["quiet"]}
        run_job(db, "report", _report, results)

        # 10. portfolio snapshot every 15 minutes
        if st:
            slot = f"snapshot:{now.strftime('%Y-%m-%dT%H')}:{now.minute // 15}"
            r = claim_slot(db, "portfolio_snapshot", slot, trigger)
            if r:
                db.add(PortfolioSnapshot(equity=st.equity, cash=st.cash, buying_power=st.buying_power,
                                         long_market_value=st.long_market_value, last_equity=st.last_equity,
                                         exposure_pct=st.long_market_value / st.equity * 100 if st.equity else None,
                                         open_positions=len(st.positions)))
                finish(db, r, "ok")

        if deps.alpaca:
            add_usage(db, "alpaca", "api_calls", deps.alpaca.calls)
            deps.alpaca.calls = 0
        set_state(db, "last_tick", {"at": now.isoformat(), "trigger": trigger})
        db.commit()
        if run:
            finish(db, run, "ok", {k: (v if isinstance(v, (str, int, float, dict, list)) else str(v)) for k, v in results.items()})
    except Exception as e:
        db.rollback()
        record_event(db, "critical", "scheduler", f"Tick failed: {e}", {"trace": traceback.format_exc()[-2000:]})
        db.commit()
        if run:
            finish(db, run, "error", None, str(e)[:1000])
        results["fatal"] = str(e)
    finally:
        release_lock(db, "tick", holder)
    return results
