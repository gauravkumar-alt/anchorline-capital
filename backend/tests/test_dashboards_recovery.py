from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from anchorline import pipeline
from anchorline.auth import hash_password
from anchorline.models import EmailReport, Family, FamilyAllocation, IncomingEmail, SchedulerRun, User
from anchorline.reports import QUIET

from .conftest import nyc

PW = "correct-horse-battery"


@pytest.fixture()
def client(db, settings, monkeypatch, alpaca):
    import anchorline.main as main
    monkeypatch.setattr(main, "settings", settings)
    monkeypatch.setattr(main, "live_state", lambda: (None, "test: broker not connected"))
    fa = Family(name="Demo Family A", is_demo=True)
    fb = Family(name="Demo Family B", is_demo=True)
    db.add_all([fa, fb]); db.flush()
    db.add_all([FamilyAllocation(family_id=fa.id, allocation_pct=7.1429, allocated_capital=7142.9, is_demo=True),
                FamilyAllocation(family_id=fb.id, allocation_pct=7.1429, allocated_capital=7142.9, is_demo=True)])
    for u, r, f in (("karthik", "investment_head", None), ("family", "family_rep", fa.id), ("anand", "owner", None),
                    ("familyb", "family_rep", fb.id)):
        db.add(User(username=u, display_name=u, role=r, family_id=f, password_hash=hash_password(PW)))
    db.commit()
    return TestClient(main.app)


def tok(c, user):
    r = c.post("/api/auth/login", json={"username": user, "password": PW})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def test_karthik_access(client):
    h = tok(client, "karthik")
    r = client.get("/api/karthik/overview", headers=h)
    assert r.status_code == 200
    body = r.json()
    assert body["account"]["source"] == "unavailable" and body["account"]["equity"] is None  # no invented numbers
    assert body["target"]["target"] == 20 and "health" in body and "config" in body
    assert client.get("/api/karthik/news", headers=h).status_code == 200
    assert client.get("/api/owner/summary", headers=h).status_code == 200


def test_family_rep_access_and_isolation(client):
    h = tok(client, "family")
    r = client.get("/api/family/me", headers=h)
    assert r.status_code == 200 and r.json()["family"]["name"] == "Demo Family A" and r.json()["allocation"]["is_demo"]
    assert client.get("/api/family/2", headers=h).status_code == 403  # cannot read another family
    assert client.get("/api/karthik/overview", headers=h).status_code == 403
    assert client.get("/api/owner/summary", headers=h).status_code == 403
    assert "config" not in r.json() and "decisions" not in r.json()


def test_owner_access(client):
    h = tok(client, "anand")
    r = client.get("/api/owner/summary", headers=h)
    assert r.status_code == 200 and r.json()["win_rate"]["n"] == 0 and r.json()["win_rate"]["rate"] is None
    assert client.get("/api/karthik/overview", headers=h).status_code == 403
    assert client.get("/api/family/me", headers=h).status_code == 403


def test_unauthorised_access_rejected(client):
    assert client.get("/api/karthik/overview").status_code == 401
    assert client.get("/api/karthik/overview", headers={"Authorization": "Bearer abc.def"}).status_code == 401
    good = tok(client, "family")["Authorization"]
    body, sig = good.split(" ")[1].split(".")
    import base64, json
    payload = json.loads(base64.urlsafe_b64decode(body + "=="))
    payload["role"] = "investment_head"
    forged = base64.urlsafe_b64encode(json.dumps(payload).encode()).decode().rstrip("=")
    assert client.get("/api/karthik/overview", headers={"Authorization": f"Bearer {forged}.{sig}"}).status_code == 401
    assert client.post("/api/auth/login", json={"username": "karthik", "password": "wrong"}).status_code == 401
    assert client.post("/internal/tick", headers={"X-Cron-Secret": "nope"}).status_code == 401


def test_health_reports_database_outage(client, monkeypatch):
    import anchorline.main as main

    class Broken:
        def execute(self, *a, **k):
            raise RuntimeError("db down")

    main.app.dependency_overrides[main.get_db] = lambda: Broken()
    try:
        r = client.get("/health")
        assert r.json() == {"status": "degraded", "database": False, "mode": "alpaca_paper_only"}
    finally:
        main.app.dependency_overrides.clear()


# ------------------------------------------------------------------ recovery and scheduling
def _deps(alpaca, gemini, resend):
    import httpx
    return pipeline.Deps(alpaca=alpaca, gemini=gemini, mailer=resend, http=httpx.Client())


@pytest.fixture()
def no_ingest(monkeypatch):
    monkeypatch.setattr(pipeline, "run_ingestion", lambda *a, **k: {"new": 0})


def test_quiet_day_report_sent_once(db, alpaca, gemini, gem_script, resend, resend_fake, clock, no_ingest):
    clock.set(nyc(date(2026, 12, 16), 8, 45)); alpaca.now = clock(); alpaca.is_open = False
    gem_script.responses = [{"summary": "No trade was executed."}]
    res = pipeline.tick(db, _deps(alpaca, gemini, resend), now=clock())
    assert res["report"]["status"] == "sent" and res["report"]["quiet"]
    rep = db.execute(select(EmailReport).where(EmailReport.kind == "daily_report")).scalar_one()
    assert QUIET in rep.body_text and "none resulted in a filled order" in rep.body_text
    assert rep.resend_id == "em_1" and rep.report_date == date(2026, 12, 16)
    res2 = pipeline.tick(db, _deps(alpaca, gemini, resend), now=clock() + timedelta(minutes=1))
    assert res2["report"] == "already sent for this session"
    assert len([m for m in resend_fake.sent if "daily report" in m["subject"]]) == 1


def test_report_not_marked_sent_when_send_fails(db, alpaca, gemini, resend, resend_fake, clock, no_ingest, monkeypatch):
    monkeypatch.setattr("anchorline.clients.gemini.time.sleep", lambda s: None)
    clock.set(nyc(date(2026, 12, 16), 8, 45)); alpaca.now = clock(); alpaca.is_open = False
    resend_fake.fail_send = True
    res = pipeline.tick(db, _deps(alpaca, gemini, resend), now=clock())
    assert res["report"]["status"] == "failed"
    assert db.execute(select(EmailReport).where(EmailReport.kind == "daily_report")).scalar_one().status == "failed"
    resend_fake.fail_send = False
    res = pipeline.tick(db, _deps(alpaca, gemini, resend), now=clock() + timedelta(minutes=1))
    assert res["report"]["status"] == "sent"  # retried after recovery


def test_alpaca_outage_does_not_crash_and_blocks_trading(db, alpaca, gemini, resend, clock, no_ingest):
    alpaca.down = True
    res = pipeline.tick(db, _deps(alpaca, gemini, resend), now=clock())
    assert "broker error" in res["alpaca"] and "decide" not in res and "fatal" not in res
    res = pipeline.tick(db, _deps(None, gemini, resend), now=clock())
    assert "not available" in res["alpaca"]


def test_duplicate_job_prevention_and_lock(db, alpaca, gemini, resend, clock, no_ingest):
    assert pipeline.claim_slot(db, "daily_report", "daily_report:x", "t") is not None
    assert pipeline.claim_slot(db, "daily_report", "daily_report:x", "t") is None
    assert pipeline.acquire_lock(db, "tick", "holder-a", clock())
    assert pipeline.tick(db, _deps(alpaca, gemini, resend), now=clock()) == {"skipped": "another tick is running"}
    pipeline.release_lock(db, "tick", "holder-a")
    assert "skipped" not in pipeline.tick(db, _deps(alpaca, gemini, resend), now=clock())


def test_expired_lock_is_taken_over_after_crash(db, clock):
    assert pipeline.acquire_lock(db, "tick", "crashed-holder", clock() - timedelta(minutes=10))
    assert pipeline.acquire_lock(db, "tick", "new-holder", clock())


def test_restart_recovers_pending_email_and_state(db, settings, alpaca, gemini, gem_script, resend, resend_fake, clock, no_ingest):
    from anchorline.email_commands import record_incoming
    resend_fake.received["r1"] = {"id": "r1", "from": "squad_1@pg27.mesaschool.co", "subject": "cfg",
                                  "text": "Set min quality score to 70", "authentication": {"dmarc": "pass", "dkim": "pass"}}
    record_incoming(db, {"type": "email.received", "data": {"email_id": "r1"}}, None)
    db.commit()
    # "restart": brand-new session/engine against the same database
    from anchorline import db as dbmod
    dbmod.init_engine(settings.database_url)
    s2 = dbmod.SessionLocal()
    gem_script.responses = [{"is_configuration_instruction": True, "reasoning": "", "ambiguities": [], "effective": "immediately",
                             "changes": [{"key": "min_quality_score", "operation": "set", "value_json": "70", "original_text": ""}]}]
    pipeline.tick(s2, _deps(alpaca, gemini, resend), now=clock())
    assert s2.execute(select(IncomingEmail)).scalar_one().outcome == "applied"
    runs = s2.execute(select(SchedulerRun).where(SchedulerRun.job == "tick")).scalars().all()
    assert runs and runs[-1].status == "ok"
    s2.close()


def test_gemini_outage_tick_makes_no_trades(db, alpaca, gemini, gem_script, resend, clock, no_ingest, monkeypatch):
    from .conftest import make_event
    from anchorline.models import Order
    monkeypatch.setattr("anchorline.clients.gemini.time.sleep", lambda s: None)
    alpaca.prices["NVDA"] = 100.0
    make_event(db, "NVDA", now=clock())
    gem_script.responses = [503, 503]
    res = pipeline.tick(db, _deps(alpaca, gemini, resend), now=clock())
    assert res["analyse"]["items"][0]["status"] == "unavailable"
    assert not db.execute(select(Order)).first()


def test_open_access_mode_serves_views_without_sign_in(db, settings, monkeypatch):
    from fastapi.testclient import TestClient
    import anchorline.main as main
    from anchorline.models import Family, FamilyAllocation, User
    settings.require_login = False
    monkeypatch.setattr(main, "settings", settings)
    monkeypatch.setattr(main, "live_state", lambda: (None, "broker not connected (test)"))
    fam = Family(name="Demo Family A", is_demo=True); db.add(fam); db.flush()
    db.add(FamilyAllocation(family_id=fam.id, allocation_pct=7.14, allocated_capital=7142.86, is_demo=True,
                            effective_from=clock_now(), note="demo")); db.commit()
    main.app.dependency_overrides[main.get_db] = lambda: db
    try:
        c = TestClient(main.app)
        assert c.get("/api/access").json() == {"login_required": False}
        assert c.get("/api/karthik/overview").status_code == 200
        assert c.get("/api/owner/summary").status_code == 200
        assert c.get("/api/family/me").json()["family"]["name"] == "Demo Family A"
        assert db.execute(select(User)).first() is None  # the open-access user is never stored
        assert c.get("/internal/mail/outbox").status_code == 401  # machine endpoints keep their secrets
        assert c.post("/internal/tick").status_code == 401
    finally:
        main.app.dependency_overrides.clear()


def clock_now():
    from anchorline.models import utcnow
    return utcnow()


def test_dashboard_never_shows_personal_addresses_names_or_test_emails(client, db, clock):
    from anchorline import config_store as cs
    from anchorline.models import IncomingEmail
    _, cfg = cs.current_config(db)
    cs.apply_config(db, dict(cfg, squad_email_bcc=["private.person@example.org"]),
                    [cs.ChangeResult("squad_email_bcc", ["private.person@example.org"], True, "", ["private.person@example.org"], [])],
                    changed_by="owner (Jane Doe, via chat)", reason="bcc")
    db.add(EmailReport(kind="test", recipient="squad_1@pg27.mesaschool.co", subject="[TEST] check", status="sent", provider="gmail"))
    db.add(IncomingEmail(resend_email_id="gmail:x9", from_address="stranger@outside.example", subject="hi",
                         sender_authorised=False, classification="other", outcome="ignored", received_at=clock()))
    db.commit()
    h = tok(client, "karthik")
    raw = client.get("/api/karthik/overview", headers=h).text
    assert "private.person@example.org" not in raw and "Jane Doe" not in raw and "via chat" not in raw
    assert "[TEST]" not in raw and "stranger@" not in raw
    body = client.get("/api/karthik/overview", headers=h).json()
    assert body["config"]["values"]["squad_email_bcc"] == "1 address (hidden)"
    assert body["config"]["history"][0]["by"] == "Owner"
    assert body["incoming_emails"][0]["from"] == "someone at outside.example"
