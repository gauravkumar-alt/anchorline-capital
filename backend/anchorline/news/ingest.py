"""Normalise, deduplicate, cluster and store news events."""
from __future__ import annotations

import hashlib
import re
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Dict, List, Optional, Tuple
from urllib.parse import urlsplit, urlunsplit, parse_qsl, urlencode

import httpx
from sqlalchemy import select, or_
from sqlalchemy.orm import Session

from ..models import NewsEvent, NewsEventRelationship, NewsSource, utcnow
from ..ops import add_usage, record_event, scrub
from . import sources as S

BASE_CREDIBILITY = {
    "sec_edgar": ("SEC EDGAR", "regulatory", 0.90, "https://www.sec.gov/edgar"),
    "federal_reserve": ("Federal Reserve", "central_bank", 0.95, "https://www.federalreserve.gov/feeds/feeds.htm"),
    "fred": ("FRED (St. Louis Fed)", "economic_data", 0.95, "https://fred.stlouisfed.org"),
    "bls": ("Bureau of Labor Statistics", "economic_data", 0.95, "https://www.bls.gov"),
}
IR_BASE_CREDIBILITY = 0.85
MEDIA_BASE_CREDIBILITY = 0.60
# A company's own release via a newswire: authoritative on its own facts, but promotional and unaudited,
# so it starts below company IR sites (0.85) and above general media (0.60). Learning adjusts it with outcomes.
MAX_EXCERPT_CHARS = 300  # storage rule: headline, short excerpt and link only, never full articles
PRESS_RELEASE_BASE_CREDIBILITY = 0.75
FETCH_INTERVAL_MIN = {"regulatory": 5, "company_ir": 15, "central_bank": 15, "economic_data": 360, "media": 10,
                      "press_release": 10}
MANUAL_ALIASES = {"google": "GOOGL", "alphabet": "GOOGL", "meta platforms": "META", "facebook": "META",
                  "nvidia": "NVDA", "tesla": "TSLA", "netflix": "NFLX", "broadcom": "AVGO",
                  "jpmorgan": "JPM", "goldman sachs": "GS", "exxon": "XOM", "chevron": "CVX",
                  "unitedhealth": "UNH", "eli lilly": "LLY", "pfizer": "PFE", "merck": "MRK",
                  "coca-cola": "KO", "pepsico": "PEP", "walmart": "WMT", "costco": "COST",
                  "disney": "DIS", "intel": "INTC", "oracle": "ORCL", "salesforce": "CRM",
                  "adobe": "ADBE", "qualcomm": "QCOM", "cisco": "CSCO", "boeing": "BA",
                  "caterpillar": "CAT", "microsoft": "MSFT", "apple": "AAPL", "amazon": "AMZN",
                  "bank of america": "BAC", "visa": "V", "mastercard": "MA"}
_STOP = {"the", "a", "an", "of", "to", "and", "in", "for", "on", "with", "by", "at", "as", "is", "its", "inc",
         "corp", "co", "announces", "reports", "filed", "8-k", "10-q", "10-k"}


def aw(d: datetime) -> datetime:
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def canonical_url(url: str) -> str:
    p = urlsplit(url.strip())
    q = [(k, v) for k, v in parse_qsl(p.query) if not k.lower().startswith(("utm_", "cmpid", "__source"))]
    return urlunsplit((p.scheme.lower(), p.netloc.lower(), p.path.rstrip("/"), urlencode(q), ""))


def content_hash(url: str) -> str:
    return hashlib.sha256(canonical_url(url).encode()).hexdigest()


def tokens(text: str) -> set:
    return {t for t in re.findall(r"[a-z0-9]+", text.lower()) if t not in _STOP and len(t) > 2}


def jaccard(a: set, b: set) -> float:
    return len(a & b) / len(a | b) if a and b else 0.0


def active_source_keys(cfg: Dict[str, Any]) -> set:
    """Keys of the sources the agent currently reads (the dashboards and reports list only these)."""
    off = set(cfg.get("disabled_sources") or [])
    keys = {k for k in BASE_CREDIBILITY if k not in off}
    keys |= {f"ir:{t}" for t in (cfg.get("ir_feeds") or {})}
    keys |= {f["key"] for f in (cfg.get("supplementary_feeds") or [])}
    keys |= {f["key"] for f in (cfg.get("press_release_feeds") or [])}
    return keys


def ensure_sources(db: Session, cfg: Dict[str, Any]) -> Dict[str, NewsSource]:
    existing = {s.key: s for s in db.execute(select(NewsSource)).scalars()}
    off = set(cfg.get("disabled_sources") or [])
    want: Dict[str, Tuple[str, str, float, str]] = {k: v for k, v in BASE_CREDIBILITY.items() if k not in off}
    for t, url in (cfg.get("ir_feeds") or {}).items():
        want[f"ir:{t}"] = (f"{t} Investor Relations", "company_ir", IR_BASE_CREDIBILITY, url)
    for f in cfg.get("supplementary_feeds") or []:
        want[f["key"]] = (f["name"], "media", MEDIA_BASE_CREDIBILITY, f["url"])
    for f in cfg.get("press_release_feeds") or []:
        want[f["key"]] = (f["name"], "press_release", PRESS_RELEASE_BASE_CREDIBILITY, f["url"])
    for key, (name, cat, cred, url) in want.items():
        if key not in existing:
            s = NewsSource(key=key, name=name, category=cat, url=url, base_credibility=cred, credibility=cred)
            db.add(s)
            existing[key] = s
        elif existing[key].url != url:
            existing[key].url = url
    db.flush()
    return existing


def build_aliases(cfg: Dict[str, Any], cik_map: Optional[Dict[int, Dict[str, str]]] = None) -> Dict[str, str]:
    watch = set(cfg.get("watchlist") or [])
    aliases = {k: v for k, v in MANUAL_ALIASES.items() if v in watch}
    if cik_map:
        for info in cik_map.values():
            if info["ticker"] in watch:
                name = re.sub(r"\b(inc|corp|corporation|co|company|ltd|plc|holdings|group|class [a-c])\b\.?", "",
                              info["title"].lower()).strip(" ,.&")
                if len(name) >= 4:
                    aliases.setdefault(name, info["ticker"])
    return aliases


def _due(src: NewsSource, now: datetime) -> bool:
    seen = [d if d.tzinfo else d.replace(tzinfo=timezone.utc)
            for d in (src.last_success_at, src.last_error_at) if d]
    if not seen:
        return True
    last = max(seen)
    return now - last >= timedelta(minutes=FETCH_INTERVAL_MIN.get(src.category, 15))


def store_item(db: Session, src: NewsSource, item: S.RawItem, cfg: Dict[str, Any], now: datetime) -> Optional[NewsEvent]:
    h = content_hash(item.url) if item.category not in ("economic_data",) else hashlib.sha256(
        f"{item.source_key}:{item.external_id}".encode()).hexdigest()
    dup = db.execute(select(NewsEvent.id).where(or_(
        NewsEvent.content_hash == h,
        (NewsEvent.source_id == src.id) & (NewsEvent.external_id == item.external_id[:256])))).first()
    if dup:
        return None
    pub = item.published_at
    max_age = timedelta(hours=float(cfg.get("max_news_age_hours", 18)))
    stale = pub is None or (now - pub) > max_age
    ticker = item.ticker.upper() if item.ticker else None
    cluster_id, dup_status, related = None, "original", []
    if ticker:
        window_start = now - timedelta(hours=48)
        my_tok = tokens(item.headline + " " + item.excerpt)
        candidates = db.execute(select(NewsEvent).where(
            NewsEvent.ticker == ticker, NewsEvent.ingested_at >= window_start)).scalars().all()
        for c in candidates:
            sim = jaccard(my_tok, tokens(c.headline + " " + (c.excerpt or "")))
            same_day = bool(c.published_at and pub and abs((aw(c.published_at) - pub).total_seconds()) < 18 * 3600)
            filing_vs_release = same_day and {c.source_category, item.category} in ({"regulatory", "company_ir"}, {"regulatory", "press_release"}) \
                and any(x in (c.classification or "") + (item.classification or "") for x in ("2.02", "7.01", "8.01"))
            if sim >= 0.5 or filing_vs_release:
                cluster_id = c.cluster_id
                dup_status = "duplicate" if (c.source_id == src.id or sim >= 0.85) else "corroborating"
                related.append((c, "duplicate" if dup_status == "duplicate" else "corroborates", sim))
                break
    ev = NewsEvent(
        event_uid=str(uuid.uuid4()), source_id=src.id, external_id=item.external_id[:256], content_hash=h,
        headline=item.headline[:1000], url=item.url, excerpt=(item.excerpt or "")[:MAX_EXCERPT_CHARS], source_category=item.category,
        published_at=pub, event_at=item.event_at, ingested_at=now, company=item.company, ticker=ticker,
        classification=(item.classification or None) and item.classification[:64], is_macro=item.is_macro, cluster_id=cluster_id or str(uuid.uuid4()),
        duplicate_status=dup_status, verification_status="corroborated" if related else "single_source",
        source_reliability=src.credibility, is_stale=stale,
        prefilter_status="skipped" if (stale or dup_status == "duplicate") else "pending",
        prefilter_reason=("stale: published %s" % (pub.isoformat() if pub else "unknown")) if stale else (
            "duplicate of an existing event" if dup_status == "duplicate" else None),
        raw=item.raw or None,
    )
    db.add(ev)
    db.flush()
    for other, rel, sim in related:
        db.add(NewsEventRelationship(event_a_id=other.id, event_b_id=ev.id, relation=rel, similarity=round(sim, 3)))
        if rel == "corroborates":
            other.verification_status = "corroborated"
    return ev


def run_ingestion(db: Session, cfg: Dict[str, Any], http: httpx.Client, settings, now: Optional[datetime] = None,
                  fetchers: Optional[Dict[str, Callable[[], List[S.RawItem]]]] = None, force: bool = False) -> Dict[str, Any]:
    """Fetch due sources, store new events. `fetchers` lets tests inject source functions."""
    now = now or utcnow()
    srcs = ensure_sources(db, cfg)
    stats: Dict[str, Any] = {"new": 0, "stale": 0, "duplicates": 0, "errors": {}, "fetched": {}}
    cik_map = None
    if fetchers is None:
        fetchers = {}
        ua = settings.sec_user_agent
        if ua:
            fetchers["sec_edgar"] = lambda: S.fetch_sec(http, ua)
        fetchers["federal_reserve"] = lambda: S.fetch_fed(http)
        if settings.fred_api_key:
            fetchers["fred"] = lambda: S.fetch_fred(http, settings.fred_api_key)
        fetchers["bls"] = lambda: S.fetch_bls(http, settings.bls_api_key)
        for t, url in (cfg.get("ir_feeds") or {}).items():
            fetchers[f"ir:{t}"] = (lambda t=t, url=url: S.fetch_rss(
                http, url, source_key=f"ir:{t}", source_name=f"{t} Investor Relations", category="company_ir",
                ticker=t, classification="company_release"))
        for f in cfg.get("supplementary_feeds") or []:
            fetchers[f["key"]] = (lambda f=f: S.fetch_rss(http, f["url"], source_key=f["key"],
                                                          source_name=f["name"], category="media"))
        for f in cfg.get("press_release_feeds") or []:
            fetchers[f["key"]] = (lambda f=f: S.fetch_rss(http, f["url"], source_key=f["key"], source_name=f["name"],
                                                          category="press_release", classification="company_release"))
        for k in cfg.get("disabled_sources") or []:
            fetchers.pop(k, None)
        if ua:
            try:
                cik_map = S.sec_cik_map(http, ua)
            except S.SourceError:
                cik_map = None
    aliases = build_aliases(cfg, cik_map)
    active = active_source_keys(cfg)
    for key, fn in fetchers.items():
        src = srcs.get(key)
        if src is None or key not in active or (not force and not _due(src, now)):
            continue  # unknown, switched off by configuration, or not due yet
        try:
            items = fn()
            add_usage(db, key.split(":")[0], "requests", 1)
        except Exception as e:  # source failures never stop other sources
            src.last_error_at, src.last_error = now, scrub(e)[:500]
            src.consecutive_failures = (src.consecutive_failures or 0) + 1
            src.available = src.consecutive_failures < 3
            stats["errors"][key] = str(e)[:200]
            record_event(db, "warning" if src.available else "error", "news", f"Source {key} failed: {e}",
                         {"consecutive_failures": src.consecutive_failures})
            continue
        src.last_success_at, src.available, src.consecutive_failures = now, True, 0
        stats["fetched"][key] = len(items)
        for it in items:
            if it.category in ("media", "press_release") and not it.ticker:
                it.ticker = S.extract_ticker(f"{it.headline} {it.excerpt}", aliases)
            try:
                with db.begin_nested():  # one bad item must never block the rest of the feed
                    ev = store_item(db, src, it, cfg, now)
            except Exception as e:
                record_event(db, "warning", "news", f"Skipped one item from {key}: {scrub(e)[:300]}",
                             {"external_id": (it.external_id or "")[:256]})
                continue
            if ev is None:
                continue
            stats["new"] += 1
            stats["stale"] += int(ev.is_stale)
            stats["duplicates"] += int(ev.duplicate_status == "duplicate")
    db.flush()
    return stats
