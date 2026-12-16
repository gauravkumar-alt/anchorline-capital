"""Outbound email with honest delivery recording."""
from __future__ import annotations

from datetime import date
from typing import List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from .clients.resend import EmailSendError
from .models import EmailReport, SystemEvent, utcnow
from .ops import add_usage, record_event, scrub


def squad_bcc(db: Session, to: str) -> List[str]:
    """The owner's blind copy applies to every email sent to the authorised sender (squad_1)."""
    from .config_store import current_config
    from .settings import AUTHORISED_INSTRUCTION_SENDER
    if (to or "").lower() != AUTHORISED_INSTRUCTION_SENDER:
        return []
    return [a for a in (current_config(db)[1].get("squad_email_bcc") or []) if isinstance(a, str) and "@" in a]


def send_email(db: Session, resend, kind: str, to: str, subject: str, html: str, text: str,
               report_date: Optional[date] = None, idempotency_key: Optional[str] = None,
               thread_gmail_id: Optional[str] = None) -> EmailReport:
    provider = getattr(resend, "provider", "resend")
    bcc = squad_bcc(db, to) if provider == "gmail" else []  # BCC is sent by the Gmail relay only
    row = EmailReport(kind=kind, report_date=report_date, recipient=to, subject=subject, body_html=html,
                      body_text=text, status="pending", provider=provider, bcc=bcc or None,
                      thread_gmail_id=thread_gmail_id if provider == "gmail" else None)
    db.add(row)
    db.flush()
    try:
        mid = resend.send([to], subject, html, text, idempotency_key=idempotency_key)
        if getattr(resend, "queued", False):
            row.status = "queued"  # the Gmail relay sends it and confirms with a Gmail message id
        else:
            row.resend_id = mid
            row.status = "sent"  # Resend accepted it and returned an id
            row.delivered_at = utcnow()
            add_usage(db, "resend", "emails_sent", 1)
    except EmailSendError as e:
        row.status = "not_configured" if "not configured" in str(e) else "failed"
        row.error = scrub(e)[:1000]
        record_event(db, "error", "email", f"{kind} email to {to} not sent: {e}")
    db.flush()
    return row


def alert(db: Session, resend: ResendClient, to: Optional[str], subject: str, body: str) -> None:
    """Critical operational alert, rate-limited to one per subject per hour."""
    if not to:
        return
    from datetime import timedelta
    recent = db.execute(select(EmailReport.id).where(EmailReport.kind == "alert", EmailReport.subject == subject,
                                                     EmailReport.created_at >= utcnow() - timedelta(hours=1))).first()
    if recent:
        return
    send_email(db, resend, "alert", to, subject, f"<pre>{body}</pre>", body)


def expire_stale_sending(db: Session, now, minutes: int = 15) -> int:
    """A relay claim with no result after 15 minutes may or may not have gone out. Never resend it
    automatically (that risks a duplicate); mark it unknown and raise an error event instead."""
    from datetime import timedelta
    n = 0
    for r in db.execute(select(EmailReport).where(EmailReport.status == "sending")).scalars().all():
        c = r.claimed_at if (r.claimed_at is None or r.claimed_at.tzinfo) else r.claimed_at.replace(tzinfo=now.tzinfo)
        if c is not None and now - c > timedelta(minutes=minutes):
            r.status, r.error = "unknown", "Gmail relay claimed this email but never confirmed sending it"
            record_event(db, "error", "email", f"Delivery of {r.kind} email {r.id} to {r.recipient} is unconfirmed")
            n += 1
    return n
