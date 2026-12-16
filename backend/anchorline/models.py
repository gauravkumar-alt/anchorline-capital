"""Relational schema. All timestamps are timezone-aware UTC."""
from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import (
    JSON, Boolean, Column, Date, DateTime, Float, ForeignKey, Integer, String, Text,
    UniqueConstraint, Index, CheckConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import declarative_base, relationship

Base = declarative_base()
JSONType = JSON().with_variant(JSONB(), "postgresql")


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _now() -> datetime:
    # late-bound so tests can freeze time by patching models.utcnow
    return globals()["utcnow"]()


def TS(**kw):
    return Column(DateTime(timezone=True), **kw)


class User(Base):
    __tablename__ = "users"
    id = Column(Integer, primary_key=True)
    username = Column(String(64), unique=True, nullable=False)
    display_name = Column(String(128), nullable=False)
    role = Column(String(32), nullable=False)
    family_id = Column(Integer, ForeignKey("families.id"))
    password_hash = Column(String(256), nullable=False)
    is_active = Column(Boolean, default=True, nullable=False)
    created_at = TS(default=_now, nullable=False)
    __table_args__ = (
        CheckConstraint("role in ('investment_head','family_rep','owner')", name="ck_users_role"),
    )


class Family(Base):
    __tablename__ = "families"
    id = Column(Integer, primary_key=True)
    name = Column(String(128), nullable=False)
    is_demo = Column(Boolean, default=True, nullable=False)
    created_at = TS(default=_now, nullable=False)


class FamilyAllocation(Base):
    __tablename__ = "family_allocations"
    id = Column(Integer, primary_key=True)
    family_id = Column(Integer, ForeignKey("families.id"), nullable=False)
    allocation_pct = Column(Float, nullable=False)
    allocated_capital = Column(Float, nullable=False)
    is_demo = Column(Boolean, default=True, nullable=False)
    note = Column(Text)
    effective_from = TS(default=_now, nullable=False)
    __table_args__ = (CheckConstraint("allocation_pct > 0 and allocation_pct <= 100", name="ck_alloc_pct"),)


class NewsSource(Base):
    __tablename__ = "news_sources"
    id = Column(Integer, primary_key=True)
    key = Column(String(64), unique=True, nullable=False)  # e.g. sec_edgar, ir:AAPL, fed, fred, bls, cnbc
    name = Column(String(128), nullable=False)
    category = Column(String(32), nullable=False)  # regulatory, company_ir, central_bank, economic_data, media
    url = Column(Text)
    base_credibility = Column(Float, nullable=False)
    credibility = Column(Float, nullable=False)
    credibility_version = Column(Integer, default=1, nullable=False)
    available = Column(Boolean, default=True, nullable=False)
    last_success_at = TS()
    last_error_at = TS()
    last_error = Column(Text)
    consecutive_failures = Column(Integer, default=0, nullable=False)


class NewsEvent(Base):
    __tablename__ = "news_events"
    id = Column(Integer, primary_key=True)
    event_uid = Column(String(64), unique=True, nullable=False)
    source_id = Column(Integer, ForeignKey("news_sources.id"), nullable=False)
    external_id = Column(String(256), nullable=False)
    content_hash = Column(String(64), nullable=False)
    headline = Column(Text, nullable=False)
    url = Column(Text, nullable=False)
    excerpt = Column(Text)
    source_category = Column(String(32), nullable=False)
    published_at = TS()
    event_at = TS()
    ingested_at = TS(default=_now, nullable=False)
    company = Column(String(256))
    ticker = Column(String(16))
    classification = Column(String(64))  # e.g. 8-K, earnings, fomc, cpi_release
    is_macro = Column(Boolean, default=False, nullable=False)
    cluster_id = Column(String(64), nullable=False)
    duplicate_status = Column(String(32), default="original", nullable=False)  # original|duplicate|corroborating
    verification_status = Column(String(32), default="single_source", nullable=False)
    source_reliability = Column(Float)
    is_stale = Column(Boolean, default=False, nullable=False)
    prefilter_status = Column(String(32), default="pending", nullable=False)  # pending|selected|skipped
    prefilter_reason = Column(Text)
    raw = Column(JSONType)
    source = relationship("NewsSource")
    __table_args__ = (
        UniqueConstraint("source_id", "external_id", name="uq_event_source_ext"),
        UniqueConstraint("content_hash", name="uq_event_hash"),
        Index("ix_event_ticker_pub", "ticker", "published_at"),
        Index("ix_event_cluster", "cluster_id"),
    )


class NewsEventRelationship(Base):
    __tablename__ = "news_event_relationships"
    id = Column(Integer, primary_key=True)
    event_a_id = Column(Integer, ForeignKey("news_events.id"), nullable=False)
    event_b_id = Column(Integer, ForeignKey("news_events.id"), nullable=False)
    relation = Column(String(32), nullable=False)  # duplicate|corroborates|contradicts
    similarity = Column(Float)
    created_at = TS(default=_now, nullable=False)
    __table_args__ = (UniqueConstraint("event_a_id", "event_b_id", "relation", name="uq_event_rel"),)


class NewsAnalysis(Base):
    __tablename__ = "news_analysis"
    id = Column(Integer, primary_key=True)
    event_id = Column(Integer, ForeignKey("news_events.id"), nullable=False)
    cluster_id = Column(String(64), nullable=False)
    model = Column(String(64))
    status = Column(String(32), nullable=False)  # ok|invalid_schema|unavailable|budget_exhausted
    recommended_decision = Column(String(16))
    confidence = Column(Float)
    analysis = Column(JSONType)
    error = Column(Text)
    prompt_tokens = Column(Integer, default=0)
    output_tokens = Column(Integer, default=0)
    created_at = TS(default=_now, nullable=False)
    __table_args__ = (UniqueConstraint("cluster_id", name="uq_analysis_cluster"),)


class MarketSnapshot(Base):
    __tablename__ = "market_snapshots"
    id = Column(Integer, primary_key=True)
    ticker = Column(String(16), nullable=False)
    price = Column(Float)
    bid = Column(Float)
    ask = Column(Float)
    prev_close = Column(Float)
    change_pct = Column(Float)
    volume = Column(Float)
    avg_volume_20d = Column(Float)
    relative_volume = Column(Float)
    volatility_20d = Column(Float)  # daily stdev of returns, %
    trend_5d_pct = Column(Float)
    data_timestamp = TS()
    feed = Column(String(16))
    created_at = TS(default=_now, nullable=False)


class TradeDecision(Base):
    __tablename__ = "trade_decisions"
    id = Column(Integer, primary_key=True)
    decision_uid = Column(String(64), unique=True, nullable=False)
    event_id = Column(Integer, ForeignKey("news_events.id"))
    cluster_id = Column(String(64))
    analysis_id = Column(Integer, ForeignKey("news_analysis.id"))
    snapshot_id = Column(Integer, ForeignKey("market_snapshots.id"))
    position_id = Column(Integer, ForeignKey("positions.id"))  # set for exit decisions
    ticker = Column(String(16), nullable=False)
    side = Column(String(8), nullable=False)  # buy|sell
    decision = Column(String(16), nullable=False)  # BUY|SELL|HOLD|NO_TRADE
    purpose = Column(String(16), default="entry", nullable=False)  # entry|exit
    thesis = Column(Text)
    quality_score = Column(Float)
    score_breakdown = Column(JSONType)
    confidence = Column(Float)
    proposed_qty = Column(Float)
    proposed_notional = Column(Float)
    limit_price = Column(Float)
    stop_price = Column(Float)
    target_price = Column(Float)
    expected_holding_sessions = Column(Integer)
    entry_conditions = Column(Text)
    exit_conditions = Column(Text)
    invalidation_conditions = Column(Text)
    risk_checks = Column(JSONType)
    risk_result = Column(String(16))  # approved|rejected
    rejection_rule = Column(String(64))
    rejection_reason = Column(Text)
    account_values = Column(JSONType)
    status = Column(String(32), nullable=False)  # no_trade|rejected|approved|submitted|filled|failed
    config_version = Column(Integer)
    created_at = TS(default=_now, nullable=False)
    __table_args__ = (
        Index("ix_decision_ticker", "ticker"),
        # one ENTRY decision per (underlying event cluster, ticker, side): prevents duplicate trades
        Index("uq_decision_entry_cluster", "cluster_id", "ticker", "side", "purpose", unique=True),
    )


class Order(Base):
    __tablename__ = "orders"
    id = Column(Integer, primary_key=True)
    client_order_id = Column(String(64), unique=True, nullable=False)
    broker_order_id = Column(String(64), unique=True)
    decision_id = Column(Integer, ForeignKey("trade_decisions.id"), nullable=False)
    position_id = Column(Integer, ForeignKey("positions.id"))
    ticker = Column(String(16), nullable=False)
    side = Column(String(8), nullable=False)
    order_type = Column(String(16), nullable=False)
    time_in_force = Column(String(8), nullable=False)
    qty = Column(Float, nullable=False)
    limit_price = Column(Float)
    status = Column(String(32), nullable=False)  # pending_submit|submitted|new|partially_filled|filled|canceled|rejected|expired|unknown
    filled_qty = Column(Float, default=0, nullable=False)
    filled_avg_price = Column(Float)
    submitted_at = TS()
    filled_at = TS()
    last_checked_at = TS()
    broker_payload = Column(JSONType)
    error = Column(Text)
    created_at = TS(default=_now, nullable=False)


class Fill(Base):
    __tablename__ = "fills"
    id = Column(Integer, primary_key=True)
    broker_fill_id = Column(String(128), unique=True, nullable=False)
    order_id = Column(Integer, ForeignKey("orders.id"), nullable=False)
    ticker = Column(String(16), nullable=False)
    side = Column(String(8), nullable=False)
    qty = Column(Float, nullable=False)
    price = Column(Float, nullable=False)
    filled_at = TS(nullable=False)
    created_at = TS(default=_now, nullable=False)


class Position(Base):
    __tablename__ = "positions"
    id = Column(Integer, primary_key=True)
    ticker = Column(String(16), nullable=False)
    entry_decision_id = Column(Integer, ForeignKey("trade_decisions.id", use_alter=True), nullable=False)
    status = Column(String(16), nullable=False)  # opening|open|closing|closed
    qty = Column(Float, default=0, nullable=False)
    entry_price = Column(Float)
    opened_at = TS()
    opened_session = Column(Date)
    exit_deadline_session = Column(Date)
    exit_deadline_at = TS()
    stop_price = Column(Float)
    target_price = Column(Float)
    invalidation = Column(Text)
    exit_rationale = Column(Text)
    exit_reason = Column(String(64))
    exit_attempts = Column(Integer, default=0, nullable=False)
    last_exit_error = Column(Text)
    closed_at = TS()
    sector = Column(String(64))
    created_at = TS(default=_now, nullable=False)


class CompletedTrade(Base):
    __tablename__ = "completed_trades"
    id = Column(Integer, primary_key=True)
    position_id = Column(Integer, ForeignKey("positions.id"), unique=True, nullable=False)
    ticker = Column(String(16), nullable=False)
    qty = Column(Float, nullable=False)
    entry_price = Column(Float, nullable=False)
    exit_price = Column(Float, nullable=False)
    entry_at = TS(nullable=False)
    exit_at = TS(nullable=False)
    realized_pnl = Column(Float, nullable=False)
    return_pct = Column(Float, nullable=False)
    holding_sessions = Column(Integer)
    exit_reason = Column(String(64))
    source_id = Column(Integer, ForeignKey("news_sources.id"))
    event_id = Column(Integer, ForeignKey("news_events.id"))
    created_at = TS(default=_now, nullable=False)


class SourcePerformance(Base):
    __tablename__ = "source_performance"
    id = Column(Integer, primary_key=True)
    source_id = Column(Integer, ForeignKey("news_sources.id"), nullable=False)
    dimension = Column(String(48), nullable=False)
    alpha = Column(Float, nullable=False)
    beta = Column(Float, nullable=False)
    n = Column(Integer, default=0, nullable=False)
    mean = Column(Float, nullable=False)
    ci_low = Column(Float)
    ci_high = Column(Float)
    updated_at = TS(default=_now, nullable=False)
    __table_args__ = (UniqueConstraint("source_id", "dimension", name="uq_srcperf"),)


class LearningLog(Base):
    __tablename__ = "learning_logs"
    id = Column(Integer, primary_key=True)
    source_id = Column(Integer, ForeignKey("news_sources.id"), nullable=False)
    completed_trade_id = Column(Integer, ForeignKey("completed_trades.id"))
    old_score = Column(Float, nullable=False)
    new_score = Column(Float, nullable=False)
    version = Column(Integer, nullable=False)
    dimensions = Column(JSONType)
    evaluation_period = Column(String(64))
    reason = Column(Text, nullable=False)
    evidence = Column(JSONType)
    created_at = TS(default=_now, nullable=False)


class PortfolioSnapshot(Base):
    __tablename__ = "portfolio_snapshots"
    id = Column(Integer, primary_key=True)
    equity = Column(Float, nullable=False)
    cash = Column(Float, nullable=False)
    buying_power = Column(Float)
    long_market_value = Column(Float)
    last_equity = Column(Float)
    exposure_pct = Column(Float)
    open_positions = Column(Integer)
    source = Column(String(16), default="alpaca", nullable=False)
    created_at = TS(default=_now, nullable=False)


class EmailReport(Base):
    __tablename__ = "email_reports"
    id = Column(Integer, primary_key=True)
    kind = Column(String(32), nullable=False)  # daily_report|config_ack|config_reject|question_reply|email_ack|alert
    report_date = Column(Date)
    recipient = Column(String(256), nullable=False)
    subject = Column(Text, nullable=False)
    body_html = Column(Text)
    body_text = Column(Text)
    resend_id = Column(String(128))  # provider message id: Resend id or Gmail message id
    provider = Column(String(16))  # resend|gmail
    status = Column(String(16), nullable=False)  # queued|sending|sent|failed|unknown|not_configured
    claimed_at = TS()  # when the Gmail relay picked it up
    delivered_at = TS()  # when the provider confirmed sending
    error = Column(Text)
    bcc = Column(JSONType)  # blind-copy addresses (owner's copy of emails to squad_1)
    bcc_confirmed = Column(Boolean)  # the relay confirmed the BCC went out with the message
    thread_gmail_id = Column(String(128))  # reply inside the thread of this Gmail message
    created_at = TS(default=_now, nullable=False)


class IncomingEmail(Base):
    __tablename__ = "incoming_emails"
    id = Column(Integer, primary_key=True)
    resend_email_id = Column(String(128), unique=True, nullable=False)  # provider message id (Resend id / Gmail id)
    provider = Column(String(16))
    svix_id = Column(String(128))
    from_address = Column(String(256))
    to_addresses = Column(JSONType)
    subject = Column(Text)
    body_text = Column(Text)
    received_at = TS(default=_now, nullable=False)
    authentication = Column(JSONType)
    sender_authorised = Column(Boolean)
    classification = Column(String(32))  # instruction|question|not_an_instruction|unauthorised|duplicate
    interpretation = Column(JSONType)
    validation = Column(JSONType)
    outcome = Column(String(32))  # applied|rejected|ignored|clarification_requested|error
    config_version = Column(Integer)
    reply_email_id = Column(Integer, ForeignKey("email_reports.id"))


class Configuration(Base):
    __tablename__ = "configuration"
    id = Column(Integer, primary_key=True)
    version = Column(Integer, unique=True, nullable=False)
    values = Column(JSONType, nullable=False)
    effective_from = TS(nullable=False)
    is_current = Column(Boolean, default=False, nullable=False)
    created_at = TS(default=_now, nullable=False)


class ConfigurationHistory(Base):
    __tablename__ = "configuration_history"
    id = Column(Integer, primary_key=True)
    version = Column(Integer, nullable=False)
    previous_version = Column(Integer)
    changes = Column(JSONType, nullable=False)
    changed_by = Column(String(128), nullable=False)
    source_email_id = Column(Integer, ForeignKey("incoming_emails.id"))
    reason = Column(Text)
    effective_from = TS(nullable=False)
    created_at = TS(default=_now, nullable=False)


class SystemEvent(Base):
    __tablename__ = "system_events"
    id = Column(Integer, primary_key=True)
    severity = Column(String(16), nullable=False)  # info|warning|error|critical
    component = Column(String(48), nullable=False)
    message = Column(Text, nullable=False)
    context = Column(JSONType)
    alerted = Column(Boolean, default=False, nullable=False)
    created_at = TS(default=_now, nullable=False)
    __table_args__ = (Index("ix_sysevent_created", "created_at"),)


class OperatingCost(Base):
    __tablename__ = "operating_costs"
    id = Column(Integer, primary_key=True)
    day = Column(Date, nullable=False)
    service = Column(String(32), nullable=False)
    metric = Column(String(48), nullable=False)
    quantity = Column(Float, default=0, nullable=False)
    free_tier_limit = Column(Float)
    estimated_cost_usd = Column(Float, default=0, nullable=False)
    actual_charge_usd = Column(Float, default=0, nullable=False)
    updated_at = TS(default=_now, nullable=False)
    __table_args__ = (UniqueConstraint("day", "service", "metric", name="uq_cost"),)


class SchedulerRun(Base):
    __tablename__ = "scheduler_runs"
    id = Column(Integer, primary_key=True)
    job = Column(String(48), nullable=False)
    slot = Column(String(64), nullable=False)
    trigger = Column(String(32))
    status = Column(String(16), nullable=False)  # running|ok|error|skipped
    started_at = TS(default=_now, nullable=False)
    finished_at = TS()
    detail = Column(JSONType)
    error = Column(Text)
    __table_args__ = (UniqueConstraint("job", "slot", name="uq_job_slot"),)


class JobLock(Base):
    __tablename__ = "job_locks"
    name = Column(String(48), primary_key=True)
    holder = Column(String(64))
    expires_at = TS()


class MarketCalendarDay(Base):
    __tablename__ = "market_calendar"
    session_date = Column(Date, primary_key=True)
    open_at = TS(nullable=False)
    close_at = TS(nullable=False)
    fetched_at = TS(default=_now, nullable=False)


class SystemState(Base):
    """Persistent flags such as reconciliation halt; survives restarts."""
    __tablename__ = "system_state"
    key = Column(String(64), primary_key=True)
    value = Column(JSONType)
    updated_at = TS(default=_now, nullable=False)
