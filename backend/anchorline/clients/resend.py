"""Resend: outbound email, inbound retrieval, and Svix webhook signature verification."""
from __future__ import annotations

import base64
import hashlib
import hmac
import time
from typing import Any, Dict, List, Mapping, Optional

import httpx

from ..settings import get_settings

API = "https://api.resend.com"
TOLERANCE_SECONDS = 300


class WebhookVerificationError(Exception):
    pass


class EmailSendError(RuntimeError):
    pass


def verify_svix_signature(secret: str, headers: Mapping[str, str], body: bytes, now: Optional[float] = None) -> None:
    """Svix scheme used by Resend webhooks. Raises WebhookVerificationError on any failure."""
    if not secret:
        raise WebhookVerificationError("webhook secret not configured")
    h = {k.lower(): v for k, v in headers.items()}
    msg_id, ts, sigs = h.get("svix-id"), h.get("svix-timestamp"), h.get("svix-signature")
    if not (msg_id and ts and sigs):
        raise WebhookVerificationError("missing svix headers")
    try:
        ts_i = int(ts)
    except ValueError:
        raise WebhookVerificationError("bad timestamp")
    now = time.time() if now is None else now
    if abs(now - ts_i) > TOLERANCE_SECONDS:
        raise WebhookVerificationError("timestamp outside tolerance")
    key = secret[len("whsec_"):] if secret.startswith("whsec_") else secret
    try:
        key_bytes = base64.b64decode(key)
    except Exception:
        raise WebhookVerificationError("malformed secret")
    signed = f"{msg_id}.{ts}.".encode() + body
    expected = base64.b64encode(hmac.new(key_bytes, signed, hashlib.sha256).digest()).decode()
    for part in sigs.split():
        version, _, sig = part.partition(",")
        if version == "v1" and hmac.compare_digest(sig, expected):
            return
    raise WebhookVerificationError("signature mismatch")


def sign_svix(secret: str, msg_id: str, ts: int, body: bytes) -> str:
    """Test helper: produce a valid svix-signature header."""
    key = secret[len("whsec_"):] if secret.startswith("whsec_") else secret
    mac = hmac.new(base64.b64decode(key), f"{msg_id}.{ts}.".encode() + body, hashlib.sha256).digest()
    return "v1," + base64.b64encode(mac).decode()


class ResendClient:
    provider = "resend"
    queued = False

    def __init__(self, api_key: Optional[str] = None, sender: Optional[str] = None,
                 transport: Optional[httpx.BaseTransport] = None):
        s = get_settings()
        self.api_key = api_key or s.resend_api_key
        self.sender = sender or s.resend_from
        self._http = httpx.Client(timeout=20.0, transport=transport,
                                  headers={"Authorization": f"Bearer {self.api_key or ''}"})

    @property
    def configured(self) -> bool:
        return bool(self.api_key and self.sender)

    def send(self, to: List[str], subject: str, html: str, text: str,
             idempotency_key: Optional[str] = None, reply_to: Optional[str] = None) -> str:
        """Returns the Resend email id. Raises EmailSendError; never pretends success."""
        if not self.configured:
            raise EmailSendError("Resend not configured (RESEND_API_KEY / RESEND_FROM)")
        payload: Dict[str, Any] = {"from": self.sender, "to": to, "subject": subject, "html": html, "text": text}
        if reply_to:
            payload["reply_to"] = reply_to
        headers = {"Idempotency-Key": idempotency_key[:256]} if idempotency_key else {}
        try:
            r = self._http.post(f"{API}/emails", json=payload, headers=headers)
        except httpx.HTTPError as e:
            raise EmailSendError(f"Resend network error: {e.__class__.__name__}")
        if r.status_code >= 300:
            raise EmailSendError(f"Resend error {r.status_code}: {r.text[:300]}")
        email_id = (r.json() or {}).get("id")
        if not email_id:
            raise EmailSendError("Resend returned no email id")
        return email_id

    def get_received(self, email_id: str) -> Dict[str, Any]:
        r = self._http.get(f"{API}/emails/receiving/{email_id}")
        if r.status_code >= 300:
            raise EmailSendError(f"Resend receiving fetch {r.status_code}: {r.text[:200]}")
        return r.json()
