"""Gmail transport through the Apps Script relay: auth parsing, honest delivery, no duplicates."""
from __future__ import annotations

from datetime import date, timedelta

import pytest
from sqlalchemy import select

from anchorline import pipeline
from anchorline.clients.gmail_relay import GmailRelayMailer, parse_authentication_results, parse_raw_message
from anchorline.email_commands import process_email
from anchorline.models import EmailReport, IncomingEmail, SchedulerRun
from anchorline.notify import send_email
from tests.conftest import nyc

SECRET = "relay-test-secret"
AUTH_PASS = ("mx.google.com;\r\n       dkim=pass header.i=@pg27.mesaschool.co header.s=google header.b=abc;\r\n"
             "       spf=pass (google.com: domain of squad_1@pg27.mesaschool.co designates 1.2.3.4 as permitted sender) "
             "smtp.mailfrom=squad_1@pg27.mesaschool.co;\r\n       dmarc=pass (p=NONE sp=NONE dis=NONE) header.from=pg27.mesaschool.co")


def raw(frm="Squad One <squad_1@pg27.mesaschool.co>", subject="Config", body="Reduce max positions to three.",
        auth_headers=(AUTH_PASS,)):
    hdrs = "".join(f"Authentication-Results: {a}\r\n" for a in auth_headers)
    return (f"Delivered-To: desk@gmail.com\r\n{hdrs}From: {frm}\r\nTo: desk@gmail.com\r\nSubject: {subject}\r\n"
            f"Message-ID: <m1@pg27.mesaschool.co>\r\nContent-Type: text/plain; charset=utf-8\r\n\r\n{body}\r\n")


# ---------------------------------------------------------------- sender authentication parsing
def test_gmail_authentication_results_parsed():
    a = parse_authentication_results(AUTH_PASS, "pg27.mesaschool.co")
    assert (a["dkim"], a["spf"], a["dmarc"], a["authserv_id"]) == ("pass", "pass", "pass", "mx.google.com")


def test_foreign_authserv_and_misaligned_dkim_not_trusted():
    assert parse_authentication_results(AUTH_PASS.replace("mx.google.com", "evil.example"), "pg27.mesaschool.co")["dkim"] is None
    a = parse_authentication_results("mx.google.com; dkim=pass header.i=@evil.com; spf=softfail; dmarc=fail header.from=pg27.mesaschool.co",
                                     "pg27.mesaschool.co")
    assert a["dkim"] != "pass"  # signed by another domain does not count


def test_injected_lower_auth_header_ignored():
    """Gmail prepends its own header; a forged one further down must not be read."""
    real = "mx.google.com; dkim=none; spf=fail smtp.mailfrom=x@evil.com; dmarc=fail (p=REJECT) header.from=pg27.mesaschool.co"
    p = parse_raw_message(raw(auth_headers=(real, AUTH_PASS)))
    assert p["authentication"]["dmarc"] == "fail" and p["authentication"]["dkim"] != "pass"


# ---------------------------------------------------------------- relay API
@pytest.fixture()
def api(db, settings, monkeypatch):
    from fastapi.testclient import TestClient
    import anchorline.main as main
    settings.mail_relay_secret = SECRET
    settings.email_provider = "gmail"
    monkeypatch.setattr(main, "settings", settings)
    monkeypatch.setattr(main, "_process_now", lambda rid: None)
    return TestClient(main.app)


H = {"X-Relay-Secret": SECRET}


def test_relay_endpoints_require_secret(api):
    assert api.get("/internal/mail/outbox").status_code == 401
    assert api.get("/internal/mail/outbox", headers={"X-Relay-Secret": "wrong"}).status_code == 401
    assert api.post("/internal/mail/inbound", json={"messages": []}).status_code == 401


def test_outbound_counts_as_sent_only_after_gmail_confirms(api, db, settings):
    rep = send_email(db, GmailRelayMailer(), "alert", "squad_1@pg27.mesaschool.co", "s", "<p>h</p>", "t")
    db.commit()
    assert rep.status == "queued" and rep.resend_id is None
    out = api.get("/internal/mail/outbox", headers=H).json()
    assert [m["id"] for m in out["messages"]] == [rep.id] and out["authorised_sender"] == "squad_1@pg27.mesaschool.co"
    assert api.get("/internal/mail/outbox", headers=H).json()["messages"] == []  # claimed once: never sent twice
    db.expire_all()
    assert db.get(EmailReport, rep.id).status == "sending"
    assert api.post("/internal/mail/result", headers=H, json={"id": rep.id, "ok": True, "gmail_message_id": "18c0ffee"}).json()["status"] == "sent"
    db.expire_all()
    r = db.get(EmailReport, rep.id)
    assert (r.status, r.resend_id, r.provider) == ("sent", "18c0ffee", "gmail") and r.delivered_at is not None


def test_relay_failure_recorded_honestly(api, db):
    rep = send_email(db, GmailRelayMailer(), "alert", "squad_1@pg27.mesaschool.co", "s", "h", "t"); db.commit()
    api.get("/internal/mail/outbox", headers=H)
    api.post("/internal/mail/result", headers=H, json={"id": rep.id, "ok": True})  # ok without an id is not proof
    db.expire_all()
    assert db.get(EmailReport, rep.id).status == "failed"


def test_unconfirmed_claim_becomes_unknown_not_resent(api, db, clock):
    rep = send_email(db, GmailRelayMailer(), "alert", "squad_1@pg27.mesaschool.co", "s", "h", "t"); db.commit()
    api.get("/internal/mail/outbox", headers=H)
    clock.set(clock() + timedelta(minutes=20))
    assert api.get("/internal/mail/outbox", headers=H).json()["messages"] == []
    db.expire_all()
    assert db.get(EmailReport, rep.id).status == "unknown"


def test_missing_relay_secret_means_not_configured(db, settings):
    settings.mail_relay_secret = None
    rep = send_email(db, GmailRelayMailer(), "alert", "squad_1@pg27.mesaschool.co", "s", "h", "t")
    assert rep.status == "not_configured"


def test_inbound_instruction_applied_and_ack_queued(api, db, gemini, gem_script, clock):
    r = api.post("/internal/mail/inbound", headers=H, json={"messages": [{"id": "abc1", "raw": raw()}]}).json()
    assert r == {"accepted": 1, "duplicates": 0, "too_big": 0}
    assert api.post("/internal/mail/inbound", headers=H, json={"messages": [{"id": "abc1", "raw": raw()}]}).json()["duplicates"] == 1
    row = db.execute(select(IncomingEmail)).scalar_one()
    assert row.provider == "gmail" and row.resend_email_id == "gmail:abc1"
    gem_script.responses = [{"is_configuration_instruction": True, "reasoning": "r", "ambiguities": [], "effective": "immediately",
                             "changes": [{"key": "max_simultaneous_positions", "operation": "set", "value_json": "3",
                                          "original_text": "Reduce max positions to three"}]}]
    process_email(db, row, GmailRelayMailer(), gemini, clock())
    assert row.sender_authorised and row.outcome == "applied"
    ack = db.get(EmailReport, row.reply_email_id)
    assert ack.status == "queued" and ack.subject.startswith("Configuration updated")


def test_inbound_spoof_without_gmail_pass_ignored(api, db, gemini, gem_script, clock):
    fail = "mx.google.com; dkim=none; spf=fail smtp.mailfrom=x@evil.com; dmarc=fail (p=REJECT) header.from=pg27.mesaschool.co"
    api.post("/internal/mail/inbound", headers=H, json={"messages": [{"id": "sp1", "raw": raw(auth_headers=(fail,))}]})
    row = db.execute(select(IncomingEmail)).scalar_one()
    process_email(db, row, GmailRelayMailer(), gemini, clock())
    assert row.outcome == "ignored" and row.classification == "unauthorised" and gem_script.requests == []
    assert db.execute(select(EmailReport)).first() is None  # no reply to a spoof


# ---------------------------------------------------------------- daily report via Gmail
def test_daily_report_queued_once_and_requeued_after_relay_failure(api, db, alpaca, gemini, gem_script, clock, monkeypatch):
    monkeypatch.setattr(pipeline, "run_ingestion", lambda *a, **k: {"new": 0})
    import httpx
    deps = pipeline.Deps(alpaca=alpaca, gemini=gemini, mailer=GmailRelayMailer(), http=httpx.Client())
    clock.set(nyc(date(2026, 12, 16), 8, 45)); alpaca.now = clock(); alpaca.is_open = False
    gem_script.responses = [{"summary": "No trade was executed."}] * 3
    assert pipeline.tick(db, deps, now=clock())["report"]["status"] == "queued"
    assert pipeline.tick(db, deps, now=clock() + timedelta(minutes=1))["report"] == "already sent for this session"
    reps = db.execute(select(EmailReport).where(EmailReport.kind == "daily_report")).scalars().all()
    assert len(reps) == 1
    api.get("/internal/mail/outbox", headers=H)
    api.post("/internal/mail/result", headers=H, json={"id": reps[0].id, "ok": False, "error": "quota"})
    assert db.execute(select(SchedulerRun).where(SchedulerRun.slot == "daily_report:2026-12-16")).first() is None
    assert pipeline.tick(db, deps, now=clock() + timedelta(minutes=2))["report"]["status"] == "queued"
    statuses = sorted(r.status for r in db.execute(select(EmailReport).where(EmailReport.kind == "daily_report")).scalars())
    assert statuses == ["failed", "queued"]


# ---------------------------------------------------------------- questions answered in-thread, owner BCC
OWNER = "owner@example.com"


def _set_bcc(db, addrs):
    from anchorline import config_store as cs
    _, cfg = cs.current_config(db)
    cs.apply_config(db, {**cfg, "squad_email_bcc": addrs}, [], "test", "owner BCC"); db.commit()


def test_question_answered_from_records_in_thread_with_owner_bcc(api, db, gemini, gem_script, clock):
    _set_bcc(db, [OWNER])
    api.post("/internal/mail/inbound", headers=H, json={"messages": [
        {"id": "q1", "raw": raw(subject="How are we doing?", body="Did we trade anything today?")}]})
    row = db.execute(select(IncomingEmail)).scalar_one()
    gem_script.responses = [
        {"is_configuration_instruction": False, "is_question": True, "reasoning": "asks about trades",
         "changes": [], "ambiguities": [], "effective": "immediately"},
        {"answer": "No trade was executed in the last 36 hours.", "answerable": True}]
    process_email(db, row, GmailRelayMailer(), gemini, clock()); db.commit()
    assert row.classification == "question" and row.outcome == "answered"
    rep = db.get(EmailReport, row.reply_email_id)
    assert rep.kind == "question_reply" and rep.thread_gmail_id == "q1" and rep.bcc == [OWNER]
    assert "No trade was executed" in rep.body_text and "no setting was changed" in rep.body_text
    # the answer prompt carried only records: facts block present, and no setting changed
    assert "FACTS (from Anchorline" in str(gem_script.requests[-1]) and '"trades": []' in str(gem_script.requests[-1])
    out = api.get("/internal/mail/outbox", headers=H).json()["messages"]
    assert out[0]["thread_id"] == "q1" and out[0]["bcc"] == [OWNER]
    api.post("/internal/mail/result", headers=H, json={"id": rep.id, "ok": True, "gmail_message_id": "g1", "bcc_sent": True})
    db.refresh(rep)
    assert rep.status == "sent" and rep.bcc_confirmed is True


def test_bcc_not_claimed_when_old_relay_does_not_confirm_it(api, db, clock):
    _set_bcc(db, [OWNER])
    rep = send_email(db, GmailRelayMailer(), "daily_report", "squad_1@pg27.mesaschool.co", "Report", "h", "t"); db.commit()
    assert rep.bcc == [OWNER] and rep.thread_gmail_id is None  # a report is a new email, not a reply
    api.get("/internal/mail/outbox", headers=H)
    api.post("/internal/mail/result", headers=H, json={"id": rep.id, "ok": True, "gmail_message_id": "g2"})
    db.refresh(rep)
    assert rep.status == "sent" and rep.bcc_confirmed is False


def test_owner_bcc_only_on_emails_to_squad_1(db, settings):
    settings.mail_relay_secret = SECRET
    _set_bcc(db, [OWNER])
    rep = send_email(db, GmailRelayMailer(), "alert", "someone.else@example.com", "s", "h", "t")
    assert not rep.bcc


def test_unanswerable_question_says_so(api, db, gemini, gem_script, clock):
    api.post("/internal/mail/inbound", headers=H, json={"messages": [
        {"id": "q2", "raw": raw(subject="Question", body="What will NVDA close at on Friday?")}]})
    row = db.execute(select(IncomingEmail)).scalar_one()
    gem_script.responses = [
        {"is_configuration_instruction": False, "is_question": True, "reasoning": "r", "changes": [], "ambiguities": [],
         "effective": "immediately"},
        {"answer": "The records do not show future prices, so I cannot answer that.", "answerable": False}]
    process_email(db, row, GmailRelayMailer(), gemini, clock())
    assert row.outcome == "answered_partially"
    assert db.get(EmailReport, row.reply_email_id).thread_gmail_id == "q2"


def test_every_squad_1_email_gets_a_threaded_reply(api, db, gemini, gem_script, clock):
    api.post("/internal/mail/inbound", headers=H, json={"messages": [{"id": "c1", "raw": raw(subject="Thanks", body="Thanks!")}]})
    row = db.execute(select(IncomingEmail)).scalar_one()
    gem_script.responses = [{"is_configuration_instruction": False, "is_question": False, "reasoning": "thanks",
                             "changes": [], "ambiguities": [], "effective": "immediately"}]
    process_email(db, row, GmailRelayMailer(), gemini, clock())
    rep = db.get(EmailReport, row.reply_email_id)
    assert row.outcome == "acknowledged" and rep.kind == "email_ack" and rep.thread_gmail_id == "c1"
    assert "no setting was changed" in rep.body_text and len(gem_script.requests) == 1  # one AI call to classify, none to reply
