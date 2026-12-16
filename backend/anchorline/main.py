"""FastAPI application: role-checked dashboard API, Gmail relay + Resend webhook, internal scheduler tick."""
from __future__ import annotations

import hmac
import json
import logging
import threading
from typing import List, Optional, Tuple

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from . import views
from .auth import ROLES, authenticate, current_user, issue_token, require, throttle_login
from .clients.alpaca import AlpacaClient, BrokerError, PaperModeError
from .clients.resend import WebhookVerificationError, verify_svix_signature
from .db import SessionLocal, engine, get_db
from .email_commands import process_email, record_incoming, record_incoming_gmail
from .models import Base, EmailReport, SchedulerRun, TradeDecision, User, utcnow
from .notify import expire_stale_sending
from .risk import set_state
from .ops import record_event
from .risk import AccountState, load_account_state
from .settings import get_settings

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
settings = get_settings()
app = FastAPI(title="Anchorline Capital — Autonomous Paper Trading", version="1.0.0",
              docs_url="/docs" if settings.environment != "production" else None)
app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origins, allow_origin_regex=settings.cors_origin_regex, allow_credentials=False,
                   allow_methods=["GET", "POST"], allow_headers=["Authorization", "Content-Type"])


@app.on_event("startup")
def _startup() -> None:
    if settings.database_url.startswith("sqlite"):
        Base.metadata.create_all(engine())  # Postgres uses migrations/001_schema.sql
    try:
        AlpacaClient().verify_paper_account()
        logging.info("Alpaca paper account verified at startup")
    except (PaperModeError, BrokerError) as e:
        logging.error("Alpaca paper verification failed at startup; trading disabled until verified: %s", e)


def live_state() -> Tuple[Optional[AccountState], Optional[str]]:
    try:
        return load_account_state(AlpacaClient()), None
    except (PaperModeError, BrokerError) as e:
        return None, str(e)[:300]


# ------------------------------------------------------------------ public
@app.get("/health")
def health_public(db: Session = Depends(get_db)):
    try:
        db.execute(text("select 1"))
        db_ok = True
    except Exception:
        db_ok = False
    return {"status": "ok" if db_ok else "degraded", "database": db_ok, "mode": "alpaca_paper_only"}


class LoginIn(BaseModel):
    username: str
    password: str


@app.get("/api/access")
def access_mode():
    return {"login_required": get_settings().require_login}


@app.post("/api/auth/login")
def login(body: LoginIn, request: Request, db: Session = Depends(get_db)):
    throttle_login(request)
    user = authenticate(db, body.username.strip().lower(), body.password)
    if not user:
        raise HTTPException(401, "invalid username or password")
    return {"token": issue_token(user), "role": user.role, "display_name": user.display_name}


@app.get("/api/me")
def me(user: User = Depends(current_user)):
    return {"username": user.username, "display_name": user.display_name, "role": user.role}


# ------------------------------------------------------------------ Karthik (investment head)
@app.get("/api/karthik/overview")
def karthik_overview(user: User = Depends(require("investment_head")), db: Session = Depends(get_db)):
    st, err = live_state()
    return views.karthik_overview(db, st, err)


@app.get("/api/karthik/news")
def karthik_news(limit: int = 200, user: User = Depends(require("investment_head")), db: Session = Depends(get_db)):
    return views.news_feed(db, min(max(limit, 1), 500))


@app.get("/api/karthik/decisions/{decision_id}")
def karthik_decision(decision_id: int, user: User = Depends(require("investment_head")), db: Session = Depends(get_db)):
    d = db.get(TradeDecision, decision_id)
    if not d:
        raise HTTPException(404, "not found")
    return views.decision_dict(db, d, detail=True)


# ------------------------------------------------------------------ Family representative
@app.get("/api/family/me")
def family_me(user: User = Depends(require("family_rep")), db: Session = Depends(get_db)):
    if not user.family_id:
        raise HTTPException(403, "no family assigned to this user")
    st, _ = live_state()
    return views.family_view(db, user.family_id, st)  # family id comes from the token's user, never the request


@app.get("/api/family/{family_id}")
def family_by_id(family_id: int, user: User = Depends(require("investment_head")), db: Session = Depends(get_db)):
    st, _ = live_state()
    return views.family_view(db, family_id, st)


# ------------------------------------------------------------------ Mr Anand (owner)
@app.get("/api/owner/summary")
def owner_summary(user: User = Depends(require("owner", "investment_head")), db: Session = Depends(get_db)):
    st, err = live_state()
    return views.owner_view(db, st, err)


# ------------------------------------------------------------------ Resend inbound webhook
@app.post("/webhooks/resend")
async def resend_webhook(request: Request):
    raw = await request.body()
    try:
        verify_svix_signature(settings.resend_webhook_secret or "", request.headers, raw)
    except WebhookVerificationError as e:
        with SessionLocal() as db:
            record_event(db, "warning", "webhook", f"Rejected unverified webhook: {e}")
            db.commit()
        raise HTTPException(401, "signature verification failed")
    payload = json.loads(raw)
    if payload.get("type") != "email.received":
        return {"ok": True, "ignored": payload.get("type")}
    with SessionLocal() as db:
        row = record_incoming(db, payload, request.headers.get("svix-id"))
        db.commit()
        if row is None:
            return {"ok": True, "duplicate": True}
        row_id = row.id
    threading.Thread(target=_process_now, args=(row_id,), daemon=True).start()  # tick also retries pending ones
    return {"ok": True, "id": row_id}


def _process_now(row_id: int) -> None:
    from .clients.gemini import GeminiClient
    from .clients.mailer import make_mailer
    from .models import IncomingEmail
    with SessionLocal() as db:
        row = db.get(IncomingEmail, row_id)
        if row and row.outcome == "pending":
            try:
                process_email(db, row, make_mailer(), GeminiClient())
                db.commit()
            except Exception as e:  # scheduler retries
                db.rollback()
                record_event(db, "error", "email_commands", f"Inline processing failed: {e}")
                db.commit()


# ------------------------------------------------------------------ Gmail relay (Apps Script in the Gmail account)
MAX_RAW_BYTES = 1_000_000


def _relay_auth(secret: Optional[str]) -> None:
    if not settings.mail_relay_secret or not secret or not hmac.compare_digest(secret, settings.mail_relay_secret):
        raise HTTPException(401, "bad relay secret")


def _relay_seen(db: Session, what: str) -> None:
    set_state(db, "mail_relay_last_seen", {"at": utcnow().isoformat(), "call": what})


@app.get("/internal/mail/outbox")
def mail_outbox(x_relay_secret: Optional[str] = Header(None), limit: int = 10, db: Session = Depends(get_db)):
    """Hand queued emails to the relay. Each is claimed once ("sending") so it is never sent twice."""
    _relay_auth(x_relay_secret)
    from .settings import AUTHORISED_INSTRUCTION_SENDER
    expire_stale_sending(db, utcnow())
    rows = db.execute(select(EmailReport).where(EmailReport.status == "queued", EmailReport.provider == "gmail")
                      .order_by(EmailReport.created_at).limit(max(1, min(limit, 20)))).scalars().all()
    out = []
    for r in rows:
        r.status, r.claimed_at = "sending", utcnow()
        out.append({"id": r.id, "to": r.recipient, "subject": r.subject, "html": r.body_html or "", "text": r.body_text or "",
                    "bcc": r.bcc or [], "thread_id": r.thread_gmail_id})
    _relay_seen(db, "outbox")
    db.commit()
    return {"messages": out, "authorised_sender": AUTHORISED_INSTRUCTION_SENDER,
            "inbound_query": f"from:{AUTHORISED_INSTRUCTION_SENDER} newer_than:3d"}


class MailResult(BaseModel):
    id: int
    ok: bool
    gmail_message_id: Optional[str] = None
    error: Optional[str] = None
    bcc_sent: Optional[bool] = None  # the relay included the BCC (older relay versions do not report it)


@app.post("/internal/mail/result")
def mail_result(res: MailResult, x_relay_secret: Optional[str] = Header(None), db: Session = Depends(get_db)):
    _relay_auth(x_relay_secret)
    from .ops import add_usage
    r = db.get(EmailReport, res.id)
    if not r or r.provider != "gmail" or r.status not in ("sending", "unknown"):
        return {"ok": False, "reason": "not awaiting a result"}
    if res.ok and res.gmail_message_id:
        r.status, r.resend_id, r.delivered_at, r.error = "sent", res.gmail_message_id[:128], utcnow(), None
        if r.bcc:
            r.bcc_confirmed = bool(res.bcc_sent)  # never claim the owner got a copy unless the relay says so
            if not res.bcc_sent:
                record_event(db, "warning", "email", f"{r.kind} email sent, but the relay did not confirm the BCC "
                             "(update the Apps Script relay to the latest version)")
        add_usage(db, "gmail", "emails_sent", 1)
    else:
        r.status, r.error = "failed", (res.error or "relay reported failure without a Gmail message id")[:1000]
        record_event(db, "error", "email", f"Gmail relay could not send {r.kind} to {r.recipient}: {r.error}")
        if r.kind == "daily_report" and r.report_date:  # free the slot so the next tick re-queues the report
            slot = db.execute(select(SchedulerRun).where(SchedulerRun.job == "daily_report",
                                                         SchedulerRun.slot == f"daily_report:{r.report_date}")).scalar_one_or_none()
            if slot:
                db.delete(slot)
    _relay_seen(db, "result")
    db.commit()
    return {"ok": True, "status": r.status}


class InboundMessage(BaseModel):
    id: str
    raw: str


class InboundBatch(BaseModel):
    messages: List[InboundMessage]


@app.post("/internal/mail/inbound")
def mail_inbound(batch: InboundBatch, x_relay_secret: Optional[str] = Header(None)):
    _relay_auth(x_relay_secret)
    from .clients.gmail_relay import parse_raw_message
    accepted, duplicates, too_big = [], [], []
    with SessionLocal() as db:
        for m in batch.messages[:20]:
            if len(m.raw.encode("utf-8", "ignore")) > MAX_RAW_BYTES:
                too_big.append(m.id)
                record_event(db, "warning", "email_commands", f"Ignored oversized inbound email {m.id[:40]}")
                continue
            row = record_incoming_gmail(db, f"gmail:{m.id[:100]}", parse_raw_message(m.raw))
            db.commit()
            (accepted if row else duplicates).append(row.id if row else m.id)
        _relay_seen(db, "inbound")
        db.commit()
    for rid in accepted:
        threading.Thread(target=_process_now, args=(rid,), daemon=True).start()  # tick also retries pending ones
    return {"accepted": len(accepted), "duplicates": len(duplicates), "too_big": len(too_big)}


# ------------------------------------------------------------------ scheduler trigger
_tick_guard = threading.Lock()


@app.post("/internal/tick")
def internal_tick(x_cron_secret: Optional[str] = Header(None), trigger: str = "cron"):
    if not settings.cron_secret or not x_cron_secret or not hmac.compare_digest(x_cron_secret, settings.cron_secret):
        raise HTTPException(401, "bad cron secret")
    if not _tick_guard.acquire(blocking=False):
        return {"skipped": "tick already running in this process"}
    try:
        from .pipeline import build_deps, tick
        with SessionLocal() as db:
            return tick(db, build_deps(), trigger=trigger[:32])
    finally:
        _tick_guard.release()
