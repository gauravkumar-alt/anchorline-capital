from datetime import date, timedelta

import pytest
from sqlalchemy import select

from anchorline import config_store as cs
from anchorline import market_calendar as mc
from anchorline import pipeline
from anchorline.clients.alpaca import AlpacaClient, PaperModeError
from anchorline.decision import decide
from anchorline.execution import (client_order_id, reconcile, refresh_orders, submit, sync_fills,
                                  update_positions_from_orders)
from anchorline.models import CompletedTrade, NewsAnalysis, Order, Position, TradeDecision
from anchorline.risk import Proposal, evaluate_entry, first_failure, load_account_state

from .conftest import good_analysis, make_event, nyc


def _deps(alpaca, gemini, resend):
    import httpx
    return pipeline.Deps(alpaca=alpaca, gemini=gemini, mailer=resend, http=httpx.Client())


@pytest.fixture()
def no_ingest(monkeypatch):
    monkeypatch.setattr(pipeline, "run_ingestion", lambda *a, **k: {"new": 0})


def _analysis(db, ev, **over):
    an = NewsAnalysis(event_id=ev.id, cluster_id=ev.cluster_id, model="t", status="ok",
                      analysis=good_analysis(ev.ticker, **over), recommended_decision=over.get("recommended_decision", "BUY"),
                      confidence=over.get("confidence", 0.8))
    db.add(an)
    db.flush()
    return an


def _proposal(**kw):
    base = dict(ticker="NVDA", qty=10, limit_price=100.0, sector="Technology", quality_score=80, confidence=0.8,
                has_catalyst=True, cluster_id="c1", quote_age_s=5, asset_tradable=True, session_date=date(2026, 12, 16))
    base.update(kw)
    return Proposal(**base)


# ------------------------------------------------------------------ paper-only safety
def test_live_endpoint_refused(settings):
    with pytest.raises(PaperModeError):
        AlpacaClient(base_url="https://api.alpaca.markets")


def test_live_key_refused(settings):
    with pytest.raises(PaperModeError):
        AlpacaClient(key_id="AKLIVEKEY123", secret="s")


def test_missing_credentials_fail_closed(settings):
    settings.alpaca_key_id = None
    with pytest.raises(PaperModeError):
        AlpacaClient()


# ------------------------------------------------------------------ full autonomous loop
def test_valid_buy_then_take_profit_exit_end_to_end(db, alpaca, gemini, gem_script, resend, clock, no_ingest):
    alpaca.prices["NVDA"] = 100.0
    ev = make_event(db, "NVDA", now=clock())
    gem_script.responses = [good_analysis("NVDA", evidence_links=[ev.url, "https://invented.example.com/x"])]
    res = pipeline.tick(db, _deps(alpaca, gemini, resend), now=clock())
    assert res["analyse"]["analysed"] == 1
    dec = db.execute(select(TradeDecision).where(TradeDecision.purpose == "entry")).scalar_one()
    assert dec.decision == "BUY" and dec.status == "submitted", (dec.rejection_rule, dec.rejection_reason)
    assert dec.thesis and ev.url in dec.thesis
    assert all(c["passed"] for c in dec.risk_checks)
    an = db.get(NewsAnalysis, dec.analysis_id)
    assert "https://invented.example.com/x" not in an.analysis["evidence_links"]  # unsupported link removed
    # position sized under the 10% cap
    assert dec.proposed_notional <= 10_000
    # next tick: broker fill confirmed -> position open with deadline = 3rd subsequent session
    clock.set(clock() + timedelta(minutes=1)); alpaca.now = clock()
    pipeline.tick(db, _deps(alpaca, gemini, resend), now=clock())
    pos = db.execute(select(Position)).scalar_one()
    assert pos.status == "open" and pos.opened_session == date(2026, 12, 16)
    assert pos.exit_deadline_session == date(2026, 12, 21)  # 17, 18, 21 (weekend skipped)
    assert db.execute(select(Order)).scalar_one().filled_avg_price == 100.0
    # price jumps above target -> automatic exit -> completed trade + learning log
    alpaca.prices["NVDA"] = 112.0
    clock.set(clock() + timedelta(minutes=5)); alpaca.now = clock()
    pipeline.tick(db, _deps(alpaca, gemini, resend), now=clock())
    clock.set(clock() + timedelta(minutes=1)); alpaca.now = clock()
    pipeline.tick(db, _deps(alpaca, gemini, resend), now=clock())
    ct = db.execute(select(CompletedTrade)).scalar_one()
    assert ct.exit_reason == "take_profit" and ct.realized_pnl > 0
    assert db.get(Position, pos.id).status == "closed"
    from anchorline.models import LearningLog
    assert db.execute(select(LearningLog)).scalar_one().completed_trade_id == ct.id


def test_no_trade_when_analysis_says_no(db, alpaca, gemini, gem_script, resend, clock, no_ingest):
    alpaca.prices["NVDA"] = 100.0
    make_event(db, "NVDA", now=clock())
    gem_script.responses = [good_analysis("NVDA", recommended_decision="NO_TRADE", confidence=0.4)]
    pipeline.tick(db, _deps(alpaca, gemini, resend), now=clock())
    dec = db.execute(select(TradeDecision)).scalar_one()
    assert dec.decision == "NO_TRADE" and dec.status == "no_trade" and "NO_TRADE" in dec.rejection_reason
    assert not db.execute(select(Order)).first()


def test_sell_recommendation_never_shorts(db, alpaca, clock):
    alpaca.prices["NVDA"] = 100.0
    ev = make_event(db, "NVDA", now=clock())
    an = _analysis(db, ev, recommended_decision="SELL", expected_direction="down")
    st = load_account_state(alpaca)
    v, cfg = cs.current_config(db)
    d = decide(db, ev, an, None, st, cfg, v, True, clock())
    assert d.decision == "NO_TRADE" and "long-only" in d.rejection_reason


def test_sell_flags_existing_position_for_exit(db, alpaca, clock):
    from anchorline.risk import get_state
    alpaca.prices["NVDA"] = 100.0
    ev = make_event(db, "NVDA", now=clock())
    first = TradeDecision(decision_uid="x", ticker="NVDA", side="buy", decision="BUY", purpose="entry", status="filled")
    db.add(first); db.flush()
    pos = Position(ticker="NVDA", entry_decision_id=first.id, status="open", qty=5, entry_price=100)
    db.add(pos); db.flush()
    an = _analysis(db, ev, recommended_decision="SELL", expected_direction="down")
    v, cfg = cs.current_config(db)
    d = decide(db, ev, an, None, load_account_state(alpaca), cfg, v, True, clock())
    assert d.decision == "SELL"
    assert str(pos.id) in get_state(db, "invalidated_positions")


# ------------------------------------------------------------------ risk engine
def test_single_stock_exposure_above_10pct_rejected(db, alpaca, clock):
    st = load_account_state(alpaca)
    _, cfg = cs.current_config(db)
    cfg["max_position_pct"] = 10.0
    checks = evaluate_entry(db, _proposal(qty=110, limit_price=100.0), st, cfg, clock())  # $11,000 = 11%
    fail = {c["rule"] for c in checks if not c["passed"]}
    assert "single_stock_exposure_10pct" in fail


def test_existing_holding_plus_pending_counts_toward_cap(db, alpaca, clock):
    alpaca.prices["NVDA"] = 100.0
    alpaca.positions_["NVDA"] = {"qty": 60, "avg": 100.0}
    alpaca.cash -= 6000
    st = load_account_state(alpaca)
    _, cfg = cs.current_config(db)
    checks = evaluate_entry(db, _proposal(qty=50), st, cfg, clock())
    c = next(c for c in checks if c["rule"] == "single_stock_exposure_10pct")
    assert not c["passed"] and c["values"]["held"] == 6000


def test_insufficient_cash_rejected(db, alpaca, clock):
    alpaca.cash = 3000.0
    alpaca.last_equity = 3000.0
    st = load_account_state(alpaca)
    _, cfg = cs.current_config(db)
    checks = evaluate_entry(db, _proposal(qty=29, limit_price=100.0), st, cfg, clock())
    assert first_failure([c for c in checks if c["rule"] == "sufficient_cash"])


def test_stale_quote_and_market_closed_rejected(db, alpaca, clock):
    alpaca.is_open = False
    st = load_account_state(alpaca)
    _, cfg = cs.current_config(db)
    fails = {c["rule"] for c in evaluate_entry(db, _proposal(quote_age_s=10_000), st, cfg, clock()) if not c["passed"]}
    assert {"market_open", "quote_fresh"} <= fails


def test_outside_pilot_window_rejected(db, alpaca, clock):
    st = load_account_state(alpaca)
    _, cfg = cs.current_config(db)
    fails = {c["rule"] for c in evaluate_entry(db, _proposal(session_date=date(2026, 12, 21)), st, cfg, clock()) if not c["passed"]}
    assert "within_pilot_window" in fails


def test_emergency_halt_blocks_entries(db, alpaca, clock):
    st = load_account_state(alpaca)
    _, cfg = cs.current_config(db)
    cfg["emergency_halt"] = True
    assert "emergency_halt_off" in {c["rule"] for c in evaluate_entry(db, _proposal(), st, cfg, clock()) if not c["passed"]}


def test_duplicate_event_produces_single_decision(db, alpaca, clock):
    alpaca.prices["NVDA"] = 100.0
    ev = make_event(db, "NVDA", now=clock())
    an = _analysis(db, ev)
    v, cfg = cs.current_config(db)
    from anchorline.market import take_snapshot
    snap = take_snapshot(db, alpaca, "NVDA", now=clock())
    st = load_account_state(alpaca)
    d1 = decide(db, ev, an, snap, st, cfg, v, True, clock())
    d2 = decide(db, ev, an, snap, st, cfg, v, True, clock())
    assert d1 is not None and d2 is None
    assert len(db.execute(select(TradeDecision)).scalars().all()) == 1


def test_duplicate_submission_is_idempotent(db, alpaca, clock):
    alpaca.prices["NVDA"] = 100.0
    d = TradeDecision(decision_uid="dup-1", ticker="NVDA", side="buy", decision="BUY", purpose="entry", status="approved")
    db.add(d); db.flush()
    o1 = submit(db, alpaca, d, "buy", 5, "limit", 100.2, None)
    o2 = submit(db, alpaca, d, "buy", 5, "limit", 100.2, None)
    assert o1.id == o2.id and len(alpaca.orders) == 1
    assert o1.client_order_id == client_order_id("dup-1", "buy")


def test_partial_fill_then_cancel_opens_partial_position(db, alpaca, clock):
    alpaca.prices["NVDA"] = 100.0
    alpaca.fill_mode = "partial"
    d = TradeDecision(decision_uid="p1", ticker="NVDA", side="buy", decision="BUY", purpose="entry", status="approved",
                      score_breakdown={"stop_pct": 4, "target_pct": 6})
    db.add(d); db.flush()
    pos = Position(ticker="NVDA", entry_decision_id=d.id, status="opening")
    db.add(pos); db.flush()
    o = submit(db, alpaca, d, "buy", 10, "limit", 100.2, pos)
    assert o.status == "partially_filled" and o.filled_qty == 5
    update_positions_from_orders(db)
    assert pos.status == "opening"  # not open until the order is terminal
    clock.set(clock() + timedelta(minutes=20)); alpaca.now = clock()
    refresh_orders(db, alpaca)  # cancels stale remainder
    refresh_orders(db, alpaca)
    update_positions_from_orders(db)
    assert pos.status == "open" and pos.qty == 5 and pos.stop_price == 96.0
    assert reconcile(db, load_account_state(alpaca))["ok"]


def test_rejected_order_voids_position(db, alpaca, clock):
    alpaca.prices["NVDA"] = 100.0
    alpaca.fill_mode = "reject"
    d = TradeDecision(decision_uid="r1", ticker="NVDA", side="buy", decision="BUY", purpose="entry", status="approved")
    db.add(d); db.flush()
    pos = Position(ticker="NVDA", entry_decision_id=d.id, status="opening")
    db.add(pos); db.flush()
    o = submit(db, alpaca, d, "buy", 10, "limit", 100.2, pos)
    assert o.status == "rejected" and o.filled_qty == 0
    update_positions_from_orders(db)
    assert pos.status == "void"
    assert not db.execute(select(CompletedTrade)).first()  # a rejected order is never a completed trade


def test_broker_timeout_resolved_by_client_order_id(db, alpaca, clock):
    alpaca.prices["NVDA"] = 100.0
    alpaca.fill_mode = "timeout"
    d = TradeDecision(decision_uid="t1", ticker="NVDA", side="buy", decision="BUY", purpose="entry", status="approved",
                      score_breakdown={"stop_pct": 4, "target_pct": 6})
    db.add(d); db.flush()
    pos = Position(ticker="NVDA", entry_decision_id=d.id, status="opening")
    db.add(pos); db.flush()
    o = submit(db, alpaca, d, "buy", 10, "limit", 100.2, pos)
    assert o.status == "unknown" and o.broker_order_id is None
    refresh_orders(db, alpaca)  # looks up by client_order_id instead of resubmitting
    assert o.broker_order_id and o.status == "filled" and len(alpaca.orders) == 1
    sync_fills(db, alpaca)
    update_positions_from_orders(db)
    assert pos.status == "open" and pos.qty == 10


def test_reconciliation_mismatch_halts_entries(db, alpaca, clock):
    alpaca.positions_["TSLA"] = {"qty": 3, "avg": 200.0}  # position the system did not open
    st = load_account_state(alpaca)
    r = reconcile(db, st)
    assert not r["ok"]
    _, cfg = cs.current_config(db)
    fails = {c["rule"] for c in evaluate_entry(db, _proposal(), st, cfg, clock()) if not c["passed"]}
    assert "reconciliation_ok" in fails
    del alpaca.positions_["TSLA"]
    assert reconcile(db, load_account_state(alpaca))["ok"]
    fails = {c["rule"] for c in evaluate_entry(db, _proposal(), load_account_state(alpaca), cfg, clock()) if not c["passed"]}
    assert "reconciliation_ok" not in fails


# ------------------------------------------------------------------ mandatory exit deadline
@pytest.mark.parametrize("opened,deadline", [
    (date(2026, 12, 14), date(2026, 12, 17)),
    (date(2026, 12, 16), date(2026, 12, 21)),  # weekend
    (date(2026, 12, 22), date(2026, 12, 28)),  # Christmas holiday skipped
])
def test_exit_deadline_uses_trading_calendar(db, opened, deadline):
    assert mc.exit_deadline(db, opened).session_date == deadline


def test_calendar_handles_dst_and_early_close(db):
    s = db.get(mc.MarketCalendarDay, date(2026, 12, 24))
    assert s.close_at.hour == 18  # 13:00 EST early close = 18:00 UTC
    s = db.get(mc.MarketCalendarDay, date(2026, 12, 15))
    assert mc.to_ist(s.open_at) == "15 Dec 2026 20:00 IST"


def test_mandatory_deadline_exit_is_submitted(db, alpaca, gemini, resend, clock, no_ingest):
    alpaca.prices["AAPL"] = 200.0
    alpaca.positions_["AAPL"] = {"qty": 10, "avg": 200.0}
    d = TradeDecision(decision_uid="m1", ticker="AAPL", side="buy", decision="BUY", purpose="entry", status="filled")
    db.add(d); db.flush()
    pos = Position(ticker="AAPL", entry_decision_id=d.id, status="open", qty=10, entry_price=200.0,
                   opened_session=date(2026, 12, 11), exit_deadline_session=date(2026, 12, 16),
                   exit_deadline_at=nyc(date(2026, 12, 16), 16, 0), stop_price=150, target_price=300)
    db.add(pos); db.flush()
    db.add(Order(client_order_id="seed", decision_id=d.id, position_id=pos.id, ticker="AAPL", side="buy", order_type="limit",
                 time_in_force="day", qty=10, status="filled", filled_qty=10, filled_avg_price=200.0))
    db.commit()
    clock.set(nyc(date(2026, 12, 16), 15, 45)); alpaca.now = clock()  # 15 min before close, buffer is 20
    pipeline.tick(db, _deps(alpaca, gemini, resend), now=clock())
    pipeline.tick(db, _deps(alpaca, gemini, resend), now=clock() + timedelta(minutes=1))
    ct = db.execute(select(CompletedTrade)).scalar_one()
    assert ct.exit_reason == "mandatory_holding_deadline" and "AAPL" not in alpaca.positions_


def test_exit_blocked_when_market_closed_is_not_reported_closed(db, alpaca, clock):
    from anchorline.execution import submit_exit
    alpaca.is_open = False
    d = TradeDecision(decision_uid="c1", ticker="AAPL", side="buy", decision="BUY", purpose="entry", status="filled")
    db.add(d); db.flush()
    pos = Position(ticker="AAPL", entry_decision_id=d.id, status="open", qty=10, entry_price=200.0)
    db.add(pos); db.flush()
    alpaca.positions_["AAPL"] = {"qty": 10, "avg": 200.0}
    assert submit_exit(db, alpaca, pos, load_account_state(alpaca), "mandatory_holding_deadline") is None
    assert pos.status == "open" and "market_open" in pos.last_exit_error


def test_illiquid_non_watchlist_ticker_never_reaches_gemini(db, alpaca, gemini, gem_script, resend, clock, no_ingest):
    alpaca.prices["ZZZZ"] = 2.0  # penny stock, not on the watchlist
    ev = make_event(db, "ZZZZ", category="regulatory", source_key="sec_edgar", items=["1.01"], now=clock())
    pipeline.tick(db, _deps(alpaca, gemini, resend), now=clock())
    db.refresh(ev)
    assert ev.prefilter_status == "skipped" and "liquidity" in ev.prefilter_reason
    analysis_calls = [r for r in gem_script.requests if "PRIMARY EVENT" in r["contents"][0]["parts"][0]["text"]]
    assert analysis_calls == []  # no analysis quota spent on an illiquid name


def test_base_url_with_v2_suffix_accepted(settings):
    from anchorline.clients.alpaca import AlpacaClient
    assert AlpacaClient(base_url="https://paper-api.alpaca.markets/v2/").base_url == "https://paper-api.alpaca.markets"


def test_liquidity_threshold_scales_for_iex_only_volume():
    # IEX sees ~2.5% of US volume: 1,000,000 whole-market shares ~ 25,000 IEX shares.
    from anchorline.market import liquidity_failure, volume_threshold
    from anchorline.models import MarketSnapshot
    cfg = {"min_price": 5.0, "min_avg_volume": 1_000_000}
    assert volume_threshold(cfg, "iex") == 25_000 and volume_threshold(cfg, "sip") == 1_000_000
    mid_cap_iex = MarketSnapshot(ticker="DAN", price=18.2, avg_volume_20d=124_905, feed="iex")
    assert liquidity_failure(mid_cap_iex, cfg) is None  # real ~5M shares/day: must pass
    thin_iex = MarketSnapshot(ticker="LIVE", price=5.1, avg_volume_20d=77, feed="iex")
    why = liquidity_failure(thin_iex, cfg)
    assert why and "IEX-only" in why and "25,000" in why
    same_volume_sip = MarketSnapshot(ticker="DAN", price=18.2, avg_volume_20d=124_905, feed="sip")
    assert "1,000,000" in liquidity_failure(same_volume_sip, cfg)  # full-market feed keeps the full threshold
    penny = MarketSnapshot(ticker="FTHM", price=0.02, avg_volume_20d=10_000_000, feed="iex")
    assert "price" in liquidity_failure(penny, cfg)
    assert "no market data" in liquidity_failure(None, cfg)
