"""Gmail transport via a Google Apps Script relay that runs inside the Gmail account.

Why a relay: free Render web services block outbound SMTP (ports 25/465/587), so the backend cannot
talk to smtp.gmail.com. The relay (gmail-relay/Code.gs) runs on Google's side on a time trigger and
talks to the backend over HTTPS only:

  outbound: GET  /internal/mail/outbox   -> claims queued emails, sends each with Gmail,
            POST /internal/mail/result   -> reports the Gmail message id (or the error) per email
  inbound:  POST /internal/mail/inbound  -> raw RFC 822 messages from the authorised sender

An email is recorded as "sent" only when the relay reports a Gmail message id. Until then it is
"queued" or "sending"; nothing pretends delivery.
"""
from __future__ import annotations

import email
import email.policy
import re
from email.utils import parseaddr
from typing import Any, Dict, List, Optional

from ..settings import get_settings
from .resend import EmailSendError

GMAIL_AUTHSERV_ID = "mx.google.com"


class GmailRelayMailer:
    """Queues outbound mail for the Apps Script relay. send() returns None: delivery is confirmed later."""
    provider = "gmail"
    queued = True

    def __init__(self, relay_secret: Optional[str] = None):
        self.relay_secret = relay_secret if relay_secret is not None else get_settings().mail_relay_secret

    @property
    def configured(self) -> bool:
        return bool(self.relay_secret)

    def send(self, to: List[str], subject: str, html: str, text: str,
             idempotency_key: Optional[str] = None, reply_to: Optional[str] = None) -> None:
        if not self.configured:
            raise EmailSendError("Gmail relay not configured (MAIL_RELAY_SECRET)")
        return None

    def get_received(self, email_id: str) -> Dict[str, Any]:  # inbound arrives complete; nothing to fetch
        raise EmailSendError("Gmail relay delivers inbound mail complete; no fetch available")


def _domain(addr: str) -> str:
    return addr.rsplit("@", 1)[-1].lower().strip(">").strip() if "@" in addr else ""


def parse_authentication_results(header: Optional[str], from_domain: str) -> Dict[str, Any]:
    """Parse the Authentication-Results header Gmail itself added.

    Only a header whose authserv-id is mx.google.com counts; callers must pass the *first*
    Authentication-Results header (Gmail prepends its own, a sender can only add ones below it).
    dkim is reported "pass" only when a passing signature's domain aligns with the From domain.
    """
    out: Dict[str, Any] = {"spf": None, "dkim": None, "dmarc": None, "authserv_id": None}
    if not header:
        return out
    h = re.sub(r"\s+", " ", header).strip()
    authserv = h.split(";", 1)[0].strip().split()[0].lower() if h else ""
    out["authserv_id"] = authserv
    if authserv != GMAIL_AUTHSERV_ID:
        return out
    clauses = [c.strip() for c in h.split(";")[1:]]
    dkim_results = []
    for c in clauses:
        m = re.match(r"^(spf|dkim|dmarc)=([a-z]+)\b(.*)$", c, re.I)
        if not m:
            continue
        method, result, rest = m.group(1).lower(), m.group(2).lower(), m.group(3)
        if method == "dkim":
            dm = re.search(r"header\.(?:i|d)=@?([^\s;]+)", rest, re.I)
            dkim_results.append((result, (dm.group(1).lower() if dm else "")))
        elif out[method] is None:
            out[method] = result
            if method == "dmarc":
                fm = re.search(r"header\.from=([^\s;]+)", rest, re.I)
                if fm and fm.group(1).lower() != from_domain:
                    out["dmarc"] = "misaligned"
    if dkim_results:
        def aligned(d: str) -> bool:
            d = d.split("@")[-1]
            return bool(from_domain) and "." in d and (d == from_domain or from_domain.endswith("." + d) or d.endswith("." + from_domain))
        if any(r == "pass" and aligned(d) for r, d in dkim_results):
            out["dkim"] = "pass"
        elif any(r == "pass" for r, _ in dkim_results):
            out["dkim"] = "unaligned"  # valid signature, but from a different domain than the From address
        else:
            out["dkim"] = dkim_results[0][0]
    return out


def parse_raw_message(raw: str) -> Dict[str, Any]:
    """Parse an RFC 822 message delivered by the relay into the fields the email pipeline needs."""
    msg = email.message_from_string(raw, policy=email.policy.default)
    from_h = str(msg.get("From", ""))
    addr = parseaddr(from_h)[1].lower()
    ar = msg.get_all("Authentication-Results") or []
    auth = parse_authentication_results(str(ar[0]) if ar else None, _domain(addr))
    text = html = None
    try:
        part = msg.get_body(preferencelist=("plain",))
        text = part.get_content() if part else None
        hpart = msg.get_body(preferencelist=("html",))
        html = hpart.get_content() if hpart else None
    except Exception:
        text = None
    return {"from": from_h, "subject": str(msg.get("Subject", "")), "text": text, "html": html,
            "message_id": str(msg.get("Message-ID", "")).strip(), "to": [str(msg.get("To", ""))],
            "authentication": auth}
