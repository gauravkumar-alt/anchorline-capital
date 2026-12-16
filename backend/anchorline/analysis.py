"""Deterministic prefilter + Gemini structured news analysis."""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any, Dict, List, Literal, Optional, Tuple

from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from .clients.gemini import GeminiBudgetExhausted, GeminiClient, GeminiInvalidResponse, GeminiUnavailable
from .models import MarketSnapshot, NewsAnalysis, NewsEvent, NewsSource, utcnow
from .ops import record_event

MATERIAL_ITEMS = {"1.01", "1.02", "1.03", "2.01", "2.02", "2.05", "2.06", "3.01", "4.02", "5.02", "7.01"}


class Analysis(BaseModel):
    headline: str
    event_summary: str
    company: str
    ticker: str
    sector: str
    event_category: str
    source_credibility: float = Field(ge=0, le=1)
    source_credibility_reasoning: str
    novelty: float = Field(ge=0, le=1)
    freshness: str
    materiality: float = Field(ge=0, le=1)
    expected_financial_impact: str
    expected_market_impact: str
    expected_direction: Literal["up", "down", "unclear"]
    expected_move_pct: float = Field(ge=0, le=50)
    positive_evidence: List[str]
    negative_evidence: List[str]
    contradictory_evidence: List[str]
    historical_context: str
    market_expectations: str
    priced_in_assessment: str
    priced_in_likelihood: float = Field(ge=0, le=1)
    bull_case: str
    bear_case: str
    confidence: float = Field(ge=0, le=1)
    evidence_links: List[str]
    recommended_decision: Literal["BUY", "SELL", "HOLD", "NO_TRADE"]
    entry_rationale: str
    exit_rationale: str
    invalidation_conditions: str
    missing_information: List[str]

    @field_validator("ticker")
    @classmethod
    def _up(cls, v: str) -> str:
        return v.strip().upper()


def _s(desc: str) -> Dict[str, Any]:
    return {"type": "STRING", "description": desc}


def _n(desc: str) -> Dict[str, Any]:
    return {"type": "NUMBER", "description": desc}


def _a(desc: str) -> Dict[str, Any]:
    return {"type": "ARRAY", "items": {"type": "STRING"}, "description": desc}


ANALYSIS_SCHEMA: Dict[str, Any] = {
    "type": "OBJECT",
    "properties": {
        "headline": _s("original headline"),
        "event_summary": _s("2-3 sentence factual summary using only provided information"),
        "company": _s("company name"), "ticker": _s("primary US ticker affected"),
        "sector": _s("GICS-style sector"), "event_category": _s("e.g. earnings, guidance, M&A, leadership, product, regulatory, macro"),
        "source_credibility": _n("0-1 credibility of the provenance"),
        "source_credibility_reasoning": _s("why"),
        "novelty": _n("0-1: is this genuinely new information vs already public?"),
        "freshness": _s("assessment of timeliness"),
        "materiality": _n("0-1 likely materiality to the company's value"),
        "expected_financial_impact": _s("impact on revenue/earnings/cash flow, or 'unavailable'"),
        "expected_market_impact": _s("expected stock reaction and why"),
        "expected_direction": {"type": "STRING", "enum": ["up", "down", "unclear"]},
        "expected_move_pct": _n("expected absolute % move over 1-3 sessions, 0 if unclear"),
        "positive_evidence": _a("facts supporting a positive view, each citing its source"),
        "negative_evidence": _a("facts supporting a negative view"),
        "contradictory_evidence": _a("disagreements between sources; empty if none"),
        "historical_context": _s("relevant context, or 'unavailable'"),
        "market_expectations": _s("consensus expectations if given in inputs, otherwise exactly 'unavailable'"),
        "priced_in_assessment": _s("could this already be priced in? use the market data provided"),
        "priced_in_likelihood": _n("0-1"),
        "bull_case": _s(""), "bear_case": _s(""),
        "confidence": _n("0-1 confidence in the recommendation"),
        "evidence_links": _a("URLs from the INPUT ONLY that support the analysis"),
        "recommended_decision": {"type": "STRING", "enum": ["BUY", "SELL", "HOLD", "NO_TRADE"]},
        "entry_rationale": _s(""), "exit_rationale": _s(""),
        "invalidation_conditions": _s("observable conditions that would invalidate the thesis"),
        "missing_information": _a("important information not available in the inputs"),
    },
    "required": list(Analysis.model_fields.keys()),
}

SYSTEM_PROMPT = """You are a buy-side equity analyst for a family office, analysing ONE news event for a
short-horizon (1-3 US trading sessions), long-only paper-trading strategy.
Rules:
- Use ONLY the information provided. Never invent numbers, quotes, consensus estimates or URLs.
- If expectations, guidance or consensus are not in the input, say 'unavailable' and list it under missing_information.
- Good news is not automatically BUY: consider whether results beat or missed expectations, whether the move is
  already priced in (see market data), and the current market context.
- Do not claim the price move was caused by the event unless the evidence supports it.
- If credible sources disagree or uncertainty is material, recommend NO_TRADE.
- SELL means: an existing long position in this ticker should be exited because the news is negative.
- evidence_links must be copied exactly from the input URLs.
Return JSON matching the schema."""


def prefilter(db: Session, cfg: Dict[str, Any], limit: int) -> List[NewsEvent]:
    """Select which pending events deserve a (scarce) Gemini call. Deterministic and logged."""
    pending = db.execute(select(NewsEvent).where(NewsEvent.prefilter_status == "pending")
                         .order_by(NewsEvent.published_at.desc())).scalars().all()
    analysed_clusters = {c for (c,) in db.execute(select(NewsAnalysis.cluster_id))}
    watch = set(cfg.get("watchlist") or [])
    restricted = set(cfg.get("restricted_tickers") or [])
    selected: List[NewsEvent] = []
    clusters_this_round = set()
    priority = {"regulatory": 0, "company_ir": 0, "press_release": 0, "media": 1, "central_bank": 2, "economic_data": 3}
    pending.sort(key=lambda e: (priority.get(e.source_category, 5), e.ticker not in watch,
                                -(e.published_at.timestamp() if e.published_at else 0)))
    for ev in pending:
        reason = None
        if ev.is_macro and not cfg.get("enable_macro_trading"):
            reason = "macro/economic event: informational context only (macro trading disabled)"
        elif not ev.ticker:
            reason = "no identifiable US-listed ticker"
        elif ev.ticker in restricted:
            reason = f"{ev.ticker} is on the restricted list"
        elif cfg.get("trade_universe") == "watchlist_only" and ev.ticker not in watch:
            reason = f"{ev.ticker} not on watchlist"
        elif ev.cluster_id in analysed_clusters or ev.cluster_id in clusters_this_round:
            reason = "underlying event already analysed (same cluster)"
        elif ev.source_category == "regulatory":
            items = set((ev.raw or {}).get("items") or [])
            form = (ev.raw or {}).get("form", "")
            if form.startswith("8-K") and not (items & MATERIAL_ITEMS):
                reason = f"8-K items {sorted(items)} not in the material set"
            elif form.endswith("/A"):
                reason = "amended filing"
        if reason:
            ev.prefilter_status, ev.prefilter_reason = "skipped", reason
            continue
        if len(selected) >= limit:
            continue  # stays pending for the next tick (until it goes stale)
        ev.prefilter_status, ev.prefilter_reason = "selected", "passed deterministic prefilter"
        clusters_this_round.add(ev.cluster_id)
        selected.append(ev)
    db.flush()
    return selected


def expire_stale_pending(db: Session, cfg: Dict[str, Any], now: Optional[datetime] = None) -> int:
    now = now or utcnow()
    cutoff = now - timedelta(hours=float(cfg.get("max_news_age_hours", 18)))
    n = 0
    for ev in db.execute(select(NewsEvent).where(NewsEvent.prefilter_status == "pending")).scalars():
        pub = ev.published_at
        if pub is not None and pub.tzinfo is None:
            from datetime import timezone
            pub = pub.replace(tzinfo=timezone.utc)
        if pub is None or pub < cutoff:
            ev.prefilter_status, ev.prefilter_reason, ev.is_stale = "skipped", "became stale before analysis", True
            n += 1
    return n


def build_prompt(db: Session, ev: NewsEvent, snap: Optional[MarketSnapshot]) -> Tuple[str, List[str]]:
    src: NewsSource = ev.source
    cluster = db.execute(select(NewsEvent).where(NewsEvent.cluster_id == ev.cluster_id, NewsEvent.id != ev.id)).scalars().all()
    recent = db.execute(select(NewsEvent).where(NewsEvent.ticker == ev.ticker, NewsEvent.cluster_id != ev.cluster_id)
                        .order_by(NewsEvent.published_at.desc()).limit(5)).scalars().all()
    urls = [ev.url] + [c.url for c in cluster] + [r.url for r in recent]
    lines = [
        "PRIMARY EVENT",
        f"- Source: {src.name} (category {src.category}, learned credibility {src.credibility:.2f})",
        f"- Published: {ev.published_at.isoformat() if ev.published_at else 'unknown'}",
        f"- Headline: {ev.headline}", f"- Excerpt: {ev.excerpt or 'n/a'}",
        f"- Company/ticker (deterministic mapping): {ev.company or 'unknown'} / {ev.ticker}",
        f"- Classification: {ev.classification or 'n/a'}", f"- URL: {ev.url}",
        "", "OTHER REPORTS OF THE SAME UNDERLYING EVENT (corroboration)",
    ]
    lines += [f"- [{c.source.name}] {c.headline} ({c.url})" for c in cluster] or ["- none"]
    lines += ["", "OTHER RECENT NEWS ON THIS TICKER"]
    lines += [f"- [{r.source.name}, {r.published_at.isoformat() if r.published_at else '?'}] {r.headline} ({r.url})" for r in recent] or ["- none"]
    lines += ["", "MARKET DATA (Alpaca, IEX feed; single venue so volume is partial)"]
    if snap:
        lines += [
            f"- Last price {snap.price} at {snap.data_timestamp}; previous close {snap.prev_close}; change {snap.change_pct}%",
            f"- Volume today {snap.volume}; 20d avg {snap.avg_volume_20d}; relative volume {snap.relative_volume}",
            f"- 20d daily volatility {snap.volatility_20d}%; 5-day trend {snap.trend_5d_pct}%",
        ]
    else:
        lines.append("- unavailable")
    return "\n".join(lines), urls


def analyse_event(db: Session, gem: GeminiClient, ev: NewsEvent, snap: Optional[MarketSnapshot], budget: int) -> NewsAnalysis:
    prompt, allowed_urls = build_prompt(db, ev, snap)
    row = NewsAnalysis(event_id=ev.id, cluster_id=ev.cluster_id, model=gem.model, status="unavailable")
    try:
        result, usage = gem.generate_json(db, prompt, ANALYSIS_SCHEMA, Analysis, budget, system=SYSTEM_PROMPT)
        row.model = gem.last_model or gem.model  # the model that actually answered
    except GeminiBudgetExhausted as e:
        row.status, row.error, row.recommended_decision = "budget_exhausted", str(e), "NO_TRADE"
        ev.prefilter_status = "pending"  # retry tomorrow if still fresh
        return row  # not persisted: no analysis happened
    except GeminiInvalidResponse as e:
        row.status, row.error, row.recommended_decision = "invalid_schema", str(e), "NO_TRADE"
        row.analysis = {"raw_excerpt": e.raw[:800]}
        db.add(row)
        record_event(db, "warning", "gemini", f"Invalid analysis JSON for event {ev.id}: {e}")
        return row
    except GeminiUnavailable as e:
        row.status, row.error, row.recommended_decision = "unavailable", str(e), "NO_TRADE"
        ev.prefilter_status = "pending"
        record_event(db, "warning", "gemini", f"Gemini unavailable: {e}")
        return row
    a = result.model_dump()
    flags = []
    bad_links = [u for u in a["evidence_links"] if u not in allowed_urls]
    if bad_links:
        a["evidence_links"] = [u for u in a["evidence_links"] if u in allowed_urls]
        flags.append(f"removed {len(bad_links)} unsupported link(s) not present in inputs")
    if ev.url not in a["evidence_links"]:
        a["evidence_links"].insert(0, ev.url)
    if a["ticker"] != ev.ticker:
        flags.append(f"model ticker {a['ticker']} != mapped ticker {ev.ticker}; forcing NO_TRADE")
        a["recommended_decision"] = "NO_TRADE"
    if not a["market_expectations"].strip():
        a["market_expectations"] = "unavailable"
    a["validation_flags"] = flags
    row.status = "ok"
    row.analysis = a
    row.recommended_decision = a["recommended_decision"]
    row.confidence = a["confidence"]
    row.prompt_tokens, row.output_tokens = usage["prompt_tokens"], usage["output_tokens"]
    db.add(row)
    db.flush()
    return row
