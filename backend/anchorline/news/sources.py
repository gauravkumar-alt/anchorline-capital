"""Fetchers for the five primary sources plus supplementary RSS. Each returns RawItems.

Only headlines, metadata, short excerpts and original links are kept — never full articles.
"""
from __future__ import annotations

import html
import re
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

import feedparser
import httpx
from dateutil import parser as dtparser

SEC_CURRENT = "https://www.sec.gov/cgi-bin/browse-edgar?action=getcurrent&type={form}&company=&dateb=&owner=include&start=0&count=100&output=atom"
SEC_TICKERS = "https://www.sec.gov/files/company_tickers.json"
FED_FEEDS = {
    "press_monetary": "https://www.federalreserve.gov/feeds/press_monetary.xml",
    "press_all": "https://www.federalreserve.gov/feeds/press_all.xml",
    "speeches": "https://www.federalreserve.gov/feeds/speeches.xml",
}
FRED_OBS = "https://api.stlouisfed.org/fred/series/observations"
FRED_SERIES = {
    "DFF": "Effective Federal Funds Rate", "DGS10": "10-Year Treasury Yield", "DGS2": "2-Year Treasury Yield",
    "T10Y2Y": "10Y-2Y Treasury Spread", "CPIAUCSL": "CPI (All Urban Consumers)", "UNRATE": "Unemployment Rate",
}
BLS_API = "https://api.bls.gov/publicAPI/v2/timeseries/data/"
BLS_SERIES = {
    "CUUR0000SA0": "CPI-U, all items (NSA)", "CES0000000001": "Total nonfarm payrolls",
    "LNS14000000": "Unemployment rate", "WPUFD4": "PPI final demand",
}
MATERIAL_8K_ITEMS = {
    "1.01": "material agreement", "1.02": "agreement termination", "1.03": "bankruptcy",
    "2.01": "acquisition/disposition", "2.02": "results of operations", "2.05": "restructuring costs",
    "2.06": "impairment", "3.01": "delisting notice", "4.02": "non-reliance on financials",
    "5.02": "officer/director change", "7.01": "Reg FD disclosure", "8.01": "other material event",
}
UA_DEFAULT = "AnchorlineCapital-ResearchBot/1.0"


@dataclass
class RawItem:
    source_key: str
    source_name: str
    category: str
    external_id: str
    headline: str
    url: str
    excerpt: str = ""
    published_at: Optional[datetime] = None
    event_at: Optional[datetime] = None
    company: Optional[str] = None
    ticker: Optional[str] = None
    classification: Optional[str] = None
    is_macro: bool = False
    raw: Dict[str, Any] = field(default_factory=dict)


class SourceError(RuntimeError):
    pass


def _clean(text: str, limit: int = 400) -> str:
    text = re.sub(r"<[^>]+>", " ", html.unescape(text or ""))
    text = re.sub(r"\s+", " ", text).strip()
    return text[:limit]


def _dt(value: Any) -> Optional[datetime]:
    if not value:
        return None
    if isinstance(value, str) and value.rstrip().endswith(" UT"):  # RFC 822 "UT" = UTC (Business Wire)
        value = value.rstrip()[:-3] + " +0000"
    try:
        d = dtparser.parse(value) if isinstance(value, str) else value
    except (ValueError, OverflowError):
        return None
    if d.tzinfo is None:
        d = d.replace(tzinfo=timezone.utc)
    return d.astimezone(timezone.utc)


def _get(http: httpx.Client, url: str, **kw) -> httpx.Response:
    try:
        r = http.get(url, **kw)
    except httpx.HTTPError as e:
        raise SourceError(f"{url.split('?')[0]}: {e.__class__.__name__}")
    if r.status_code >= 400:
        raise SourceError(f"{url.split('?')[0]}: HTTP {r.status_code}")
    return r


# ---------------------------------------------------------------------------
# SEC EDGAR
# ---------------------------------------------------------------------------
_cik_cache: Dict[str, Any] = {"at": 0.0, "map": {}, "names": {}}


def sec_cik_map(http: httpx.Client, user_agent: str) -> Dict[int, Dict[str, str]]:
    """cik -> {ticker, title}. Cached for 12 hours (one request)."""
    if _cik_cache["map"] and time.time() - _cik_cache["at"] < 12 * 3600:
        return _cik_cache["map"]
    r = _get(http, SEC_TICKERS, headers={"User-Agent": user_agent})
    m: Dict[int, Dict[str, str]] = {}
    for row in r.json().values():
        cik = int(row["cik_str"])
        if cik not in m:  # first listing = primary share class
            m[cik] = {"ticker": row["ticker"].upper(), "title": row["title"]}
    _cik_cache.update(at=time.time(), map=m)
    return m


_SEC_TITLE = re.compile(r"^(?P<form>[^\s]+(?:/A)?) - (?P<name>.+?) \((?P<cik>\d{10})\) \((?P<role>[^)]+)\)")


def parse_sec_atom(content: bytes, cik_map: Dict[int, Dict[str, str]]) -> List[RawItem]:
    feed = feedparser.parse(content)
    items = []
    for e in feed.entries:
        m = _SEC_TITLE.match(e.get("title", ""))
        if not m or m.group("role") not in ("Filer", "Subject"):
            continue
        cik = int(m.group("cik"))
        info = cik_map.get(cik)
        summary = _clean(e.get("summary", ""), 300)  # item codes are read from the full summary below
        found_items = re.findall(r"Item (\d\.\d\d)", e.get("summary", ""))
        form = m.group("form")
        material = [f"{i} {MATERIAL_8K_ITEMS[i]}" for i in found_items if i in MATERIAL_8K_ITEMS]
        headline = f"{form} filed by {m.group('name')}" + (f": {', '.join(material)}" if material else "")
        acc = (e.get("id") or "").split("accession-number=")[-1]
        items.append(RawItem(
            source_key="sec_edgar", source_name="SEC EDGAR", category="regulatory",
            external_id=acc or e.get("link"), headline=headline, url=e.get("link"), excerpt=summary,
            published_at=_dt(e.get("updated")), event_at=_dt(e.get("updated")),
            company=m.group("name"), ticker=info["ticker"] if info else None,
            classification=form if not found_items else f"{form}:" + ",".join(found_items),
            raw={"cik": cik, "form": form, "items": found_items},
        ))
    return items


def fetch_sec(http: httpx.Client, user_agent: str, forms=("8-K", "10-Q", "10-K")) -> List[RawItem]:
    cik_map = sec_cik_map(http, user_agent)
    out: List[RawItem] = []
    for form in forms:
        r = _get(http, SEC_CURRENT.format(form=form), headers={"User-Agent": user_agent})
        out.extend(parse_sec_atom(r.content, cik_map))
        time.sleep(0.2)  # well under SEC's 10 req/s fair-access limit
    return out


# ---------------------------------------------------------------------------
# RSS (Company IR, Federal Reserve, supplementary media)
# ---------------------------------------------------------------------------
_WIRE_LANG = re.compile(r"businesswire\.com/news/home/\d+/([A-Za-z]{2}(?:-[A-Za-z]{2,4})?)/")


def _wire_link(link: str) -> Optional[str]:
    """Business Wire publishes translated copies of each release; keep the English original only (None = skip),
    and drop its per-feed tracking query so the same release always has the same URL."""
    m = _WIRE_LANG.search(link)
    if not m:
        return link
    if m.group(1).lower() != "en":
        return None
    return link.split("?", 1)[0]


def parse_rss(content: bytes, source_key: str, source_name: str, category: str,
              ticker: Optional[str] = None, company: Optional[str] = None,
              classification: Optional[str] = None, is_macro: bool = False) -> List[RawItem]:
    feed = feedparser.parse(content)
    if feed.bozo and not feed.entries:
        raise SourceError(f"{source_name}: unparseable feed")
    items = []
    for e in feed.entries[:50]:
        link = e.get("link")
        title = _clean(e.get("title", ""), 300)
        if not link or not title:
            continue
        link = _wire_link(link)
        if link is None:
            continue
        # PR Newswire (and other feeds) tag each release's language (en-US, de, fr, es...): a translated copy of the
        # same release must not count as a second source, so keep English only. Items with no tag are kept.
        lang = (e.get("language") or "").strip().lower()
        if lang and not lang.startswith("en"):
            continue
        pub = _dt(e.get("published") or e.get("updated"))
        items.append(RawItem(
            source_key=source_key, source_name=source_name, category=category,
            external_id=e.get("id") or link, headline=title, url=link,
            excerpt=_clean(e.get("summary", ""), 300), published_at=pub, event_at=pub,
            company=company, classification=classification, is_macro=is_macro,
            # a wire release often names its "(NYSE: X)" ticker past the short excerpt we keep: look in the full
            # feed summary for it (only the 300-char excerpt is stored)
            ticker=ticker or (_exchange_ticker(f"{title} {_clean(e.get('summary', ''), 5000)}")
                              if category == "press_release" else None),
        ))
    return items


def fetch_rss(http: httpx.Client, url: str, **kw) -> List[RawItem]:
    r = _get(http, url, headers={"User-Agent": "Mozilla/5.0 (compatible; AnchorlineResearch/1.0)"},
             follow_redirects=True)
    return parse_rss(r.content, **kw)


def fetch_fed(http: httpx.Client) -> List[RawItem]:
    out: List[RawItem] = []
    seen = set()
    for name, url in FED_FEEDS.items():
        for it in fetch_rss(http, url, source_key="federal_reserve", source_name="Federal Reserve",
                            category="central_bank", classification=f"fed_{name}", is_macro=True):
            if it.url in seen:
                continue
            seen.add(it.url)
            low = it.headline.lower()
            if "fomc" in low or "federal open market committee" in low:
                it.classification = "fomc_statement"
            elif "enforcement action" in low:
                it.classification = "fed_enforcement"
            out.append(it)
    return out


# ---------------------------------------------------------------------------
# FRED and BLS — economic data. One event per NEW observation; informational by default.
# ---------------------------------------------------------------------------
def fetch_fred(http: httpx.Client, api_key: str) -> List[RawItem]:
    out = []
    start = (datetime.now(timezone.utc) - timedelta(days=120)).date().isoformat()
    for sid, title in FRED_SERIES.items():
        r = _get(http, FRED_OBS, params={"series_id": sid, "api_key": api_key, "file_type": "json",
                                         "observation_start": start, "sort_order": "desc", "limit": 2})
        obs = [o for o in r.json().get("observations", []) if o.get("value") not in (".", None)]
        if not obs:
            continue
        latest = obs[0]
        prev = obs[1]["value"] if len(obs) > 1 else None
        rt = _dt(latest.get("realtime_start"))
        out.append(RawItem(
            source_key="fred", source_name="FRED (St. Louis Fed)", category="economic_data",
            external_id=f"{sid}:{latest['date']}",
            headline=f"{title}: {latest['value']} for {latest['date']}" + (f" (prior {prev})" if prev else ""),
            url=f"https://fred.stlouisfed.org/series/{sid}", published_at=rt,
            event_at=_dt(latest["date"]), classification=f"fred_{sid}", is_macro=True,
            raw={"series": sid, "value": latest["value"], "prior": prev},
        ))
    return out


def fetch_bls(http: httpx.Client, api_key: Optional[str]) -> List[RawItem]:
    year = datetime.now(timezone.utc).year
    body: Dict[str, Any] = {"seriesid": list(BLS_SERIES), "startyear": str(year - 1), "endyear": str(year)}
    if api_key:
        body["registrationkey"] = api_key
    try:
        r = http.post(BLS_API, json=body, headers={"User-Agent": UA_DEFAULT})
    except httpx.HTTPError as e:
        raise SourceError(f"BLS: {e.__class__.__name__}")
    data = r.json()
    if data.get("status") != "REQUEST_SUCCEEDED":
        raise SourceError(f"BLS: {data.get('status')} {data.get('message')}")
    out = []
    for s in data.get("Results", {}).get("series", []):
        sid = s["seriesID"]
        rows = s.get("data") or []
        if not rows:
            continue
        latest = rows[0]
        prior = rows[1]["value"] if len(rows) > 1 else None
        period = f"{latest['periodName']} {latest['year']}"
        out.append(RawItem(
            source_key="bls", source_name="Bureau of Labor Statistics", category="economic_data",
            external_id=f"{sid}:{latest['year']}:{latest['period']}",
            headline=f"{BLS_SERIES.get(sid, sid)}: {latest['value']} for {period}" + (f" (prior {prior})" if prior else ""),
            url=f"https://data.bls.gov/timeseries/{sid}", published_at=datetime.now(timezone.utc),
            classification=f"bls_{sid}", is_macro=True,
            raw={"series": sid, "value": latest["value"], "prior": prior, "period": period},
        ))
    return out


# ---------------------------------------------------------------------------
# Entity / ticker extraction for media items
# ---------------------------------------------------------------------------
_EXCH = re.compile(r"\((?:NASDAQ|NYSE|Nasdaq|NYSE American|Cboe)\s*:\s*([A-Z][A-Z.]{0,5})\)")
_CASHTAG = re.compile(r"\$([A-Z]{1,5})\b")


def _exchange_ticker(text: str) -> Optional[str]:
    m = _EXCH.search(text)
    return m.group(1).upper() if m else None


def extract_ticker(text: str, aliases: Dict[str, str]) -> Optional[str]:
    """aliases: lower-case company name -> ticker (watchlist only). Deterministic, conservative."""
    m = _EXCH.search(text) or _CASHTAG.search(text)
    if m:
        return m.group(1).upper()
    low = f" {text.lower()} "
    hits = {t for name, t in aliases.items() if re.search(rf"\b{re.escape(name)}\b", low)}
    return hits.pop() if len(hits) == 1 else None
