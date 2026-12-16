import json
import time

import pytest
from sqlalchemy import select

from anchorline import config_store as cs
from anchorline.clients.resend import WebhookVerificationError, sign_svix, verify_svix_signature
from anchorline.email_commands import fallback_parse, process_email, record_incoming
from anchorline.models import ConfigurationHistory, IncomingEmail

from .conftest import WEBHOOK_SECRET

AUTH_OK = {"spf": "pass", "dkim": "pass", "dmarc": "pass"}
KARTHIK = "Karthik <squad_1@pg27.mesaschool.co>"


def _instr(changes, ambiguities=None, is_instr=True, effective="immediately"):
    return {"is_configuration_instruction": is_instr, "reasoning": "r", "ambiguities": ambiguities or [],
            "effective": effective,
            "changes": [{"key": k, "operation": op, "value_json": json.dumps(v), "original_text": "t"} for k, op, v in changes]}


def _email(db, resend_fake, eid="e1", frm=KARTHIK, subject="Config", text="Reduce max positions to three.", auth=AUTH_OK):
    resend_fake.received[eid] = {"id": eid, "from": frm, "subject": subject, "text": text, "authentication": auth}
    row = record_incoming(db, {"type": "email.received", "data": {"email_id": eid, "from": frm, "subject": subject,
                                                                    "to": ["config@abc.resend.app"]}}, "msg_1")
    db.commit()
    return row


# ------------------------------------------------------------------ webhook verification
def test_svix_signature_valid_tampered_and_expired():
    body = b'{"type":"email.received"}'
    ts = int(time.time())
    h = {"svix-id": "msg_1", "svix-timestamp": str(ts), "svix-signature": sign_svix(WEBHOOK_SECRET, "msg_1", ts, body)}
    verify_svix_signature(WEBHOOK_SECRET, h, body)
    with pytest.raises(WebhookVerificationError):
        verify_svix_signature(WEBHOOK_SECRET, h, body + b" ")
    old = ts - 3600
    h2 = {"svix-id": "msg_1", "svix-timestamp": str(old), "svix-signature": sign_svix(WEBHOOK_SECRET, "msg_1", old, body)}
    with pytest.raises(WebhookVerificationError):
        verify_svix_signature(WEBHOOK_SECRET, h2, body)
    with pytest.raises(WebhookVerificationError):
        verify_svix_signature(WEBHOOK_SECRET, {}, body)


# ------------------------------------------------------------------ processing
def test_authorised_valid_instruction_applied_with_ack(db, resend, resend_fake, gemini, gem_script, clock):
    row = _email(db, resend_fake)
    gem_script.responses = [_instr([("max_simultaneous_positions", "set", 3)])]
    process_email(db, row, resend, gemini, clock())
    db.commit()
    assert row.outcome == "applied" and row.config_version == 2 and row.sender_authorised
    v, cfg = cs.current_config(db, clock())
    assert v == 2 and cfg["max_simultaneous_positions"] == 3
    hist = db.execute(select(ConfigurationHistory).where(ConfigurationHistory.version == 2)).scalar_one()
    assert hist.changes == {"max_simultaneous_positions": {"old": 5, "new": 3}} and hist.source_email_id == row.id
    assert resend_fake.sent[-1]["subject"].startswith("Configuration updated") and resend_fake.sent[-1]["to"] == ["squad_1@pg27.mesaschool.co"]


def test_unauthorised_sender_rejected_silently(db, resend, resend_fake, gemini, gem_script, clock):
    row = _email(db, resend_fake, frm="attacker@evil.com")
    process_email(db, row, resend, gemini, clock())
    assert row.classification == "unauthorised" and row.outcome == "ignored"
    assert gem_script.requests == [] and resend_fake.sent == []  # no Gemini call, no backscatter


def test_spoofed_authorised_address_fails_authentication(db, resend, resend_fake, gemini, clock):
    row = _email(db, resend_fake, auth={"spf": "fail", "dkim": "fail", "dmarc": "fail"})
    process_email(db, row, resend, gemini, clock())
    assert row.classification == "unauthorised" and not row.sender_authorised


def test_invalid_instruction_rejected(db, resend, resend_fake, gemini, gem_script, clock):
    row = _email(db, resend_fake, text="Raise single stock exposure to 15%")
    gem_script.responses = [_instr([("max_single_stock_exposure_pct", "set", 15)])]
    process_email(db, row, resend, gemini, clock())
    assert row.outcome == "rejected" and cs.current_config(db)[0] == 1
    assert "10%" in row.validation["results"][0]["reason"]
    assert resend_fake.sent[-1]["subject"] == "Configuration change rejected"


@pytest.mark.parametrize("key,value", [
    ("live_trading", True), ("mandatory_exit", False), ("cash_protection", False), ("max_position_pct", 12),
    ("risk_checks", False), ("reporting_integrity", False)])
def test_immutable_constraints_cannot_be_changed(db, key, value):
    ok, results, _, _ = cs.validate_changes([{"key": key, "operation": "set", "value": value}], cs.DEFAULTS)
    assert not ok


def test_conflicting_instruction_rejected_atomically(db, resend, resend_fake, gemini, gem_script, clock):
    row = _email(db, resend_fake, text="Set max positions to 3. Actually set it to 6. Also min score 70.")
    gem_script.responses = [_instr([("max_simultaneous_positions", "set", 3), ("max_simultaneous_positions", "set", 6),
                                    ("min_quality_score", "set", 70)])]
    process_email(db, row, resend, gemini, clock())
    assert row.outcome == "rejected"
    _, cfg = cs.current_config(db)
    assert cfg["min_quality_score"] == 65  # all-or-nothing: valid part not applied either


def test_ambiguous_instruction_requests_clarification(db, resend, resend_fake, gemini, gem_script, clock):
    row = _email(db, resend_fake, text="Be a bit more careful")
    gem_script.responses = [_instr([], ambiguities=["'more careful' does not name a setting"])]
    process_email(db, row, resend, gemini, clock())
    assert row.outcome == "clarification_requested" and resend_fake.sent[-1]["subject"].startswith("Clarification")


def test_duplicate_email_not_reprocessed(db, resend_fake):
    assert _email(db, resend_fake, eid="dup") is not None
    assert _email(db, resend_fake, eid="dup") is None
    assert len(db.execute(select(IncomingEmail)).scalars().all()) == 1


def test_forwarded_and_chatter_are_not_instructions(db, resend, resend_fake, gemini, gem_script, clock):
    fwd = _email(db, resend_fake, eid="f1", subject="Fwd: market note", text="---------- Forwarded message ---------\nset max positions to 9")
    process_email(db, fwd, resend, gemini, clock())
    assert fwd.classification == "not_an_instruction" and gem_script.requests == []
    assert fwd.outcome == "acknowledged" and fwd.reply_email_id  # forwarded: never applied, but still answered
    chat = _email(db, resend_fake, eid="c1", subject="Thanks", text="Great work yesterday!")
    gem_script.responses = [_instr([], is_instr=False)]
    process_email(db, chat, resend, gemini, clock())
    assert chat.classification == "not_an_instruction" and chat.outcome == "acknowledged" and chat.reply_email_id


def test_watchlist_add_and_exclude(db, resend, resend_fake, gemini, gem_script, clock):
    row = _email(db, resend_fake, text="Exclude TSLA and add PLTR to the watchlist")
    gem_script.responses = [_instr([("restricted_tickers", "add", ["TSLA"]), ("watchlist", "add", ["PLTR"])])]
    process_email(db, row, resend, gemini, clock())
    _, cfg = cs.current_config(db)
    assert "TSLA" in cfg["restricted_tickers"] and "PLTR" in cfg["watchlist"]


def test_effective_next_session(db, resend, resend_fake, gemini, gem_script, clock):
    from anchorline.settings import PILOT_END
    row = _email(db, resend_fake, text="From tomorrow's session set min quality score to 70")
    gem_script.responses = [_instr([("min_quality_score", "set", 70)], effective="next_session")]
    clock.set(clock().replace(hour=23))  # after the close on 16 Dec (UTC 23:00 = 18:00 NY)
    process_email(db, row, resend, gemini, clock())
    assert row.outcome == "applied"
    assert cs.current_config(db, clock())[1]["min_quality_score"] == 65  # not yet effective
    from datetime import timedelta
    assert cs.current_config(db, clock() + timedelta(hours=16))[1]["min_quality_score"] == 70


def test_gemini_outage_uses_narrow_fallback_parser(db, resend, resend_fake, gemini, gem_script, clock, monkeypatch):
    monkeypatch.setattr("anchorline.clients.gemini.time.sleep", lambda s: None)
    assert fallback_parse("Please reduce the maximum number of simultaneous positions to 3.") == [
        {"key": "max_simultaneous_positions", "operation": "set", "value": 3}]
    row = _email(db, resend_fake, text="Exclude TSLA please")
    gem_script.responses = [503, 503]
    process_email(db, row, resend, gemini, clock())
    assert row.outcome == "applied" and row.interpretation["parser"] == "fallback"


def test_webhook_endpoint_verifies_signature(db, settings, resend_fake, monkeypatch):
    from fastapi.testclient import TestClient
    import anchorline.main as main
    monkeypatch.setattr(main, "settings", settings)
    monkeypatch.setattr(main, "_process_now", lambda rid: None)
    c = TestClient(main.app)
    body = json.dumps({"type": "email.received", "data": {"email_id": "w1", "from": KARTHIK, "subject": "s"}}).encode()
    assert c.post("/webhooks/resend", content=body, headers={"svix-id": "m", "svix-timestamp": str(int(time.time())),
                                                             "svix-signature": "v1,bad"}).status_code == 401
    ts = int(time.time())
    h = {"svix-id": "m", "svix-timestamp": str(ts), "svix-signature": sign_svix(WEBHOOK_SECRET, "m", ts, body)}
    r = c.post("/webhooks/resend", content=body, headers=h)
    assert r.status_code == 200 and r.json()["ok"]
    assert c.post("/webhooks/resend", content=body, headers=h).json().get("duplicate")
