"""Test fixtures. External services are replaced by deterministic fakes; no network is used.

These fakes exercise our code paths; they do NOT prove the live integrations work. Live checks are
listed separately in docs/ACCEPTANCE_TESTS.md as NOT TESTED until run against real credentials.
"""
from __future__ import annotations

import base64
import json
import os
import uuid
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

import httpx
import pytest

os.environ.setdefault("AUTH_SECRET", "test-secret-test-secret-test-secret-123")
os.environ.setdefault("CRON_SECRET", "cron-test")

from anchorline import config_store as cs  # noqa: E402
from anchorline import db as dbmod  # noqa: E402
from anchorline import market_calendar as mc  # noqa: E402
from anchorline.clients.alpaca import BrokerError, BrokerTimeout  # noqa: E402
from anchorline.clients.gemini import GeminiClient  # noqa: E402
from anchorline.clients.resend import ResendClient  # noqa: E402
from anchorline.models import Base, NewsEvent  # noqa: E402
from anchorline.settings import Settings, set_settings  # noqa: E402

WEBHOOK_SECRET = "whsec_" + base64.b64encode(b"0123456789abcdef0123456789abcdef").decode()
UTC = timezone.utc


# A general media feed used only by tests (not part of the live source set).
TEST_MEDIA_FEED = {"key": "cnbc_business", "name": "CNBC Business News", "url": "https://www.cnbc.com/id/10001147/device/rss/rss.html"}

def nyc(d: date, hh: int, mm: int = 0) -> datetime:
    from zoneinfo import ZoneInfo
    return datetime(d.year, d.month, d.day, hh, mm, tzinfo=ZoneInfo("America/New_York")).astimezone(UTC)


def calendar_rows() -> List[Dict[str, str]]:
    rows = []
    d = date(2026, 12, 1)
    while d <= date(2027, 1, 15):
        if d.weekday() < 5 and d not in (date(2026, 12, 25), date(2027, 1, 1)):
            close = "13:00" if d == date(2026, 12, 24) else "16:00"
            rows.append({"date": d.isoformat(), "open": "09:30", "close": close})
        d += timedelta(days=1)
    return rows


@pytest.fixture()
def settings(tmp_path):
    s = Settings(database_url=f"sqlite:///{tmp_path/'t.db'}", alpaca_key_id="PKTEST", alpaca_secret_key="x",
                 gemini_api_key="g-test", gemini_model="gemini-test", resend_api_key="re_testkey123",
                 resend_webhook_secret=WEBHOOK_SECRET, resend_from="Anchorline <reports@example.com>",
                 report_recipient="squad_1@pg27.mesaschool.co", alert_recipient="squad_1@pg27.mesaschool.co",
                 sec_user_agent="test test@example.com", auth_secret=os.environ["AUTH_SECRET"],
                 cron_secret="cron-test", cors_origins=["http://localhost:3000"], require_login=True)
    set_settings(s)
    return s


@pytest.fixture()
def db(settings):
    eng = dbmod.init_engine(settings.database_url)
    Base.metadata.create_all(eng)
    s = dbmod.SessionLocal()
    cs.ensure_initial_config(s)
    # Tests exercise trading logic with a fixed, explicit source set (independent of the live 7-source default):
    # company IR for NVDA/AAPL/MSFT, a general media feed, plus the defaults.
    from anchorline.models import Configuration
    row = s.query(Configuration).one()
    row.values = {**row.values, "ir_feeds": dict(cs.DEFAULT_IR_FEEDS), "supplementary_feeds": list(cs.DEFAULT_SUPPLEMENTARY_FEEDS) + [TEST_MEDIA_FEED],
                  "press_release_feeds": list(cs.DEFAULT_PRESS_RELEASE_FEEDS), "disabled_sources": []}
    row.effective_from = datetime(2026, 1, 1, tzinfo=UTC)  # valid for any frozen test clock, whatever today's date
    mc.store_calendar(s, calendar_rows())
    s.commit()
    yield s
    s.close()
    eng.dispose()


# ---------------------------------------------------------------- Fake Alpaca
class FakeAlpaca:
    base_url = "https://paper-api.alpaca.markets"
    data_feed = "iex"

    def __init__(self, equity: float = 100_000.0):
        self.cash = equity
        self.last_equity = equity
        self.positions_: Dict[str, Dict[str, float]] = {}
        self.orders: Dict[str, Dict[str, Any]] = {}
        self.activities: List[Dict[str, Any]] = []
        self.prices: Dict[str, float] = {}
        self.is_open = True
        self.now: datetime = datetime.now(UTC)
        self.fill_mode = "full"  # full | partial | none | reject | timeout
        self.status = "ACTIVE"
        self.calls = 0
        self.down = False
        self.next_close: Optional[datetime] = None

    def _chk(self):
        self.calls += 1
        if self.down:
            raise BrokerError("broker outage", 503)

    def equity(self):
        return self.cash + sum(p["qty"] * self.prices.get(s, p["avg"]) for s, p in self.positions_.items())

    def verify_paper_account(self):
        self._chk()
        if self.status != "ACTIVE":
            from anchorline.clients.alpaca import PaperModeError
            raise PaperModeError("inactive")
        return self.account()

    def account(self):
        lmv = sum(p["qty"] * self.prices.get(s, p["avg"]) for s, p in self.positions_.items())
        return {"status": self.status, "equity": str(self.equity()), "last_equity": str(self.last_equity),
                "cash": str(self.cash), "buying_power": str(self.cash * 2), "long_market_value": str(lmv),
                "trading_blocked": False, "account_blocked": False, "currency": "USD"}

    def clock(self):
        self._chk()
        nc = self.next_close or (self.now + timedelta(hours=3))
        return {"is_open": self.is_open, "next_close": nc.isoformat().replace("+00:00", "Z")}

    def calendar(self, start, end):
        return [r for r in calendar_rows() if start <= r["date"] <= end]

    def positions(self):
        self._chk()
        out = []
        for s, p in self.positions_.items():
            px = self.prices.get(s, p["avg"])
            out.append({"symbol": s, "qty": str(p["qty"]), "market_value": str(p["qty"] * px), "avg_entry_price": str(p["avg"]),
                        "current_price": str(px), "unrealized_pl": str((px - p["avg"]) * p["qty"])})
        return out

    def open_orders(self):
        self._chk()
        return [o for o in self.orders.values() if o["status"] in ("new", "accepted", "partially_filled")]

    def asset(self, symbol):
        return {"symbol": symbol, "tradable": True, "status": "active"}

    def _fill(self, o, qty, price):
        o["filled_qty"] = str(float(o["filled_qty"]) + qty)
        o["filled_avg_price"] = str(price)
        o["filled_at"] = self.now.isoformat().replace("+00:00", "Z")
        sym = o["symbol"]
        if o["side"] == "buy":
            p = self.positions_.setdefault(sym, {"qty": 0.0, "avg": price})
            p["avg"] = (p["avg"] * p["qty"] + price * qty) / (p["qty"] + qty)
            p["qty"] += qty
            self.cash -= qty * price
        else:
            p = self.positions_[sym]
            p["qty"] -= qty
            self.cash += qty * price
            if p["qty"] <= 1e-9:
                del self.positions_[sym]
        self.activities.append({"id": str(uuid.uuid4()), "order_id": o["id"], "symbol": sym, "side": o["side"],
                                "qty": str(qty), "price": str(price), "transaction_time": o["filled_at"]})

    def submit_order(self, **kw):
        self._chk()
        if self.fill_mode == "timeout":
            oid = str(uuid.uuid4())
            self.orders[oid] = {"id": oid, "client_order_id": kw["client_order_id"], "symbol": kw["symbol"], "side": kw["side"],
                                "qty": kw["qty"], "filled_qty": "0", "filled_avg_price": None, "status": "new",
                                "limit_price": kw.get("limit_price"), "submitted_at": self.now.isoformat()}
            self.fill_mode = "full_on_refresh"
            raise BrokerTimeout("POST /v2/orders timed out")
        if self.fill_mode == "reject":
            raise BrokerError("insufficient buying power", 403, {"message": "insufficient buying power"})
        if any(o["client_order_id"] == kw["client_order_id"] for o in self.orders.values()):
            raise BrokerError("client_order_id must be unique", 422)
        oid = str(uuid.uuid4())
        o = {"id": oid, "client_order_id": kw["client_order_id"], "symbol": kw["symbol"], "side": kw["side"],
             "qty": kw["qty"], "filled_qty": "0", "filled_avg_price": None, "status": "new",
             "limit_price": kw.get("limit_price"), "submitted_at": self.now.isoformat(), "filled_at": None}
        self.orders[oid] = o
        price = self.prices[kw["symbol"]]
        q = float(kw["qty"])
        if self.fill_mode == "full":
            self._fill(o, q, price)
            o["status"] = "filled"
        elif self.fill_mode == "partial":
            self._fill(o, max(1.0, q // 2), price)
            o["status"] = "partially_filled"
        return dict(o)

    def get_order(self, oid):
        self._chk()
        o = self.orders.get(oid)
        if o and self.fill_mode == "full_on_refresh" and o["status"] == "new":
            self._fill(o, float(o["qty"]), self.prices[o["symbol"]])
            o["status"] = "filled"
        return dict(o) if o else None

    def get_order_by_client_id(self, coid):
        self._chk()
        for o in self.orders.values():
            if o["client_order_id"] == coid:
                return self.get_order(o["id"])
        return None

    def cancel_order(self, oid):
        self.orders[oid]["status"] = "canceled"

    def fill_activities(self, after=None):
        return list(self.activities)

    def snapshot(self, sym):
        self._chk()
        px = self.prices.get(sym)
        if px is None:
            return None
        ts = self.now.isoformat().replace("+00:00", "Z")
        return {"latestTrade": {"p": px, "t": ts}, "latestQuote": {"bp": px - 0.01, "ap": px + 0.01},
                "dailyBar": {"c": px, "v": 3_000_000, "t": ts}, "prevDailyBar": {"c": px / 1.02}}

    def daily_bars(self, sym, start, limit=30):
        px = self.prices.get(sym, 100.0)
        out = []
        for i in range(25, 0, -1):
            d = (self.now - timedelta(days=i)).replace(hour=5)
            c = px / 1.02 * (1 - 0.002 * (i % 5)) * (1 + 0.001 * i % 3)
            out.append({"t": d.isoformat().replace("+00:00", "Z"), "c": c, "v": 2_000_000})
        return out


@pytest.fixture()
def alpaca():
    return FakeAlpaca()


# ---------------------------------------------------------------- Fake Gemini (real client, mocked HTTP)
class GeminiScript:
    def __init__(self):
        self.responses: List[Any] = []  # dicts (JSON payload to return), ints (status), or "garbage"
        self.requests: List[Dict[str, Any]] = []
        self.urls: List[str] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(json.loads(request.content))
        self.urls.append(str(request.url))
        r = self.responses.pop(0) if self.responses else 500
        if isinstance(r, int):
            return httpx.Response(r, json={"error": {"code": r}})
        text = r if isinstance(r, str) else json.dumps(r)
        return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": text}]}}],
                                         "usageMetadata": {"promptTokenCount": 800, "candidatesTokenCount": 400}})


@pytest.fixture()
def gem_script():
    return GeminiScript()


@pytest.fixture()
def gemini(settings, gem_script):
    return GeminiClient(transport=httpx.MockTransport(gem_script.handler))


# ---------------------------------------------------------------- Fake Resend
class ResendFake:
    def __init__(self):
        self.sent: List[Dict[str, Any]] = []
        self.received: Dict[str, Dict[str, Any]] = {}
        self.fail_send = False

    def handler(self, request: httpx.Request) -> httpx.Response:
        if request.method == "POST" and request.url.path == "/emails":
            if self.fail_send:
                return httpx.Response(500, json={"message": "outage"})
            body = json.loads(request.content)
            self.sent.append(body)
            return httpx.Response(200, json={"id": f"em_{len(self.sent)}"})
        if request.method == "GET" and request.url.path.startswith("/emails/receiving/"):
            eid = request.url.path.rsplit("/", 1)[-1]
            if eid in self.received:
                return httpx.Response(200, json=self.received[eid])
            return httpx.Response(404, json={})
        return httpx.Response(404, json={})


@pytest.fixture()
def resend_fake():
    return ResendFake()


@pytest.fixture()
def resend(settings, resend_fake):
    return ResendClient(transport=httpx.MockTransport(resend_fake.handler))


# ---------------------------------------------------------------- helpers
def good_analysis(ticker="NVDA", **over) -> Dict[str, Any]:
    a = {"headline": "h", "event_summary": f"{ticker} announced a material contract.", "company": "Co", "ticker": ticker,
         "sector": "Technology", "event_category": "contract", "source_credibility": 0.9, "source_credibility_reasoning": "official",
         "novelty": 0.9, "freshness": "fresh", "materiality": 0.85, "expected_financial_impact": "raises revenue outlook",
         "expected_market_impact": "positive", "expected_direction": "up", "expected_move_pct": 9.0,
         "positive_evidence": ["contract size"], "negative_evidence": [], "contradictory_evidence": [],
         "historical_context": "unavailable", "market_expectations": "unavailable", "priced_in_assessment": "partly",
         "priced_in_likelihood": 0.1, "bull_case": "b", "bear_case": "r", "confidence": 0.8,
         "evidence_links": [], "recommended_decision": "BUY", "entry_rationale": "fresh catalyst",
         "exit_rationale": "take profit or deadline", "invalidation_conditions": "price below stop",
         "missing_information": ["consensus estimates"]}
    a.update(over)
    return a


def make_event(db, ticker="NVDA", headline=None, url=None, published=None, category="company_ir",
               source_key=None, items=None, now=None) -> NewsEvent:
    from anchorline.news.ingest import ensure_sources, store_item
    from anchorline.news.sources import RawItem
    _, cfg = cs.current_config(db)
    srcs = ensure_sources(db, cfg)
    key = source_key or ("ir:NVDA" if category == "company_ir" else "sec_edgar" if category == "regulatory" else "cnbc_business")
    src = srcs[key]
    now = now or datetime.now(UTC)
    it = RawItem(source_key=key, source_name=src.name, category=category, external_id=url or str(uuid.uuid4()),
                 headline=headline or f"{ticker} wins major multi-year supply agreement",
                 url=url or f"https://example.com/{uuid.uuid4()}", excerpt="details", published_at=published or now - timedelta(minutes=30),
                 ticker=ticker, classification="company_release", raw={"items": items or [], "form": "8-K"} if category == "regulatory" else {})
    ev = store_item(db, src, it, cfg, now)
    db.commit()
    return ev


class Clock:
    def __init__(self, monkeypatch, start: datetime):
        import sys
        self.t = start
        for name, mod in list(sys.modules.items()):
            if name.startswith("anchorline") and hasattr(mod, "utcnow"):
                monkeypatch.setattr(mod, "utcnow", self)

    def __call__(self) -> datetime:
        return self.t

    def set(self, t: datetime) -> None:
        self.t = t


@pytest.fixture()
def clock(monkeypatch, alpaca):
    import anchorline.main  # noqa: F401  ensure every module is imported before patching
    import anchorline.pipeline  # noqa: F401
    c = Clock(monkeypatch, nyc(date(2026, 12, 16), 11, 0))
    alpaca.now = c.t
    return c
