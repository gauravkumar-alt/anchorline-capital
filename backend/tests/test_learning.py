from datetime import timedelta

from sqlalchemy import select

from anchorline.learning import MAX_STEP, MIN_SAMPLES, update_from_trade
from anchorline.models import CompletedTrade, LearningLog, NewsAnalysis, Position, SourcePerformance, TradeDecision

from .conftest import good_analysis, make_event


def _trade(db, clock, ret_pct, category="company_ir", direction="up", ticker="NVDA"):
    import uuid
    ev = make_event(db, ticker, category=category, now=clock(), headline=f"{ticker} {uuid.uuid4().hex} {uuid.uuid4().hex}")
    an = NewsAnalysis(event_id=ev.id, cluster_id=ev.cluster_id, status="ok", recommended_decision="BUY", confidence=0.8,
                      analysis=good_analysis(ticker, expected_direction=direction, expected_move_pct=4.0))
    db.add(an); db.flush()
    d = TradeDecision(decision_uid=f"l{ev.id}", event_id=ev.id, cluster_id=ev.cluster_id, analysis_id=an.id, ticker=ticker,
                      side="buy", decision="BUY", purpose="entry", status="filled")
    db.add(d); db.flush()
    p = Position(ticker=ticker, entry_decision_id=d.id, status="closed", qty=10, entry_price=100)
    db.add(p); db.flush()
    exit_px = 100 * (1 + ret_pct / 100)
    ct = CompletedTrade(position_id=p.id, ticker=ticker, qty=10, entry_price=100, exit_price=exit_px, entry_at=clock(),
                        exit_at=clock() + timedelta(days=1), realized_pnl=(exit_px - 100) * 10, return_pct=ret_pct,
                        exit_reason="x", source_id=ev.source_id, event_id=ev.id)
    db.add(ct); db.flush()
    return ct, ev.source


def test_single_losing_trade_does_not_change_credibility(db, clock):
    ct, src = _trade(db, clock, -3.0)
    before = src.credibility
    log = update_from_trade(db, ct)
    assert src.credibility == before and "minimum is" in log.reason
    assert log.dimensions["realised_outcome"]["result"] == "failure"


def test_accurate_event_negative_reaction_does_not_punish_source(db, clock):
    ct, src = _trade(db, clock, -4.0)
    log = update_from_trade(db, ct)
    assert log.dimensions["source_accuracy"]["result"] == "success"        # official IR report was accurate
    assert log.dimensions["interpretation_accuracy"]["result"] == "failure"  # Gemini predicted up, stock fell
    assert log.new_score >= log.old_score


def test_incorrect_interpretation_recorded_separately(db, clock):
    ct, src = _trade(db, clock, 0.2, direction="up")
    update_from_trade(db, ct)
    perf = {p.dimension: p for p in db.execute(select(SourcePerformance)).scalars()}
    assert perf["materiality_accuracy"].n == 1 and perf["materiality_accuracy"].mean < 0.5  # 0.2% move: not material
    assert perf["market_reaction_prediction"].mean < 0.5


def test_credibility_updates_after_min_samples_with_bounded_step(db, clock):
    src = None
    for i in range(MIN_SAMPLES):
        ct, src = _trade(db, clock, 3.0 + i, category="media", ticker="NVDA")
        log = update_from_trade(db, ct)
    # media single-source reports never corroborated -> source_accuracy failures, materiality successes
    assert log.old_score != log.new_score
    assert abs(log.new_score - log.old_score) <= MAX_STEP + 1e-9
    assert src.credibility_version >= 2
    perf = db.execute(select(SourcePerformance).where(SourcePerformance.dimension == "source_accuracy")).scalar_one()
    assert perf.n == MIN_SAMPLES and perf.ci_low is not None and perf.ci_high is not None


def test_learning_history_is_idempotent(db, clock):
    ct, _ = _trade(db, clock, 2.0)
    assert update_from_trade(db, ct) is not None
    assert update_from_trade(db, ct) is None
    assert len(db.execute(select(LearningLog)).scalars().all()) == 1
