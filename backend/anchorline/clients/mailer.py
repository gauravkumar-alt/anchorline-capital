"""Pick the outbound/inbound email transport from settings."""
from __future__ import annotations

from typing import Optional

from ..settings import Settings, get_settings
from .gmail_relay import GmailRelayMailer
from .resend import ResendClient


def make_mailer(settings: Optional[Settings] = None):
    s = settings or get_settings()
    return ResendClient() if s.email_provider == "resend" else GmailRelayMailer()
