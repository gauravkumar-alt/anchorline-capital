from datetime import datetime, timedelta, timezone

import httpx
import pytest
from sqlalchemy import select

from anchorline import config_store as cs
from anchorline.analysis import analyse_event, prefilter
from anchorline.clients.gemini import GeminiBudgetExhausted
from anchorline.decision import decide
from anchorline.models import NewsAnalysis, NewsEvent, NewsEventRelationship, NewsSource, SystemEvent
from anchorline.news import sources as S
from anchorline.news.ingest import run_ingestion
from anchorline.risk import load_account_state
from anchorline.scoring import score_trade

from .conftest import good_analysis, make_event

UTC = timezone.utc
NOW = datetime(2026, 12, 15, 0, 30, tzinfo=UTC)

SEC_ATOM = b"""<?xml version="1.0" encoding="ISO-8859-1" ?>
<feed xmlns="http://www.w3.org/2005/Atom">
<entry><title>8-K - NVIDIA CORP (0001045810) (Filer)</title>
<link rel="alternate" type="text/html" href="https://www.sec.gov/Archives/edgar/data/1045810/000104581026000001/0001045810-26-000001-index.htm"/>
<summary type="html">&lt;b&gt;Filed:&lt;/b&gt; 2026-12-14 &lt;br&gt;Item 2.02: Results of Operations and Financial Condition&lt;br&gt;Item 9.01: Financial Statements and Exhibits</summary>
<updated>2026-12-14T19:05:00-05:00</updated><category scheme="https://www.sec.gov/" label="form type" term="8-K"/>
<id>urn:tag:sec.gov,2008:accession-number=0001045810-26-000001</id></entry>
<entry><title>4 - Someone (0009999999) (Reporting)</title>
<link rel="alternate" href="https://www.sec.gov/x"/><updated>2026-12-14T19:00:00-05:00</updated><id>urn:x</id></entry>
<entry><title>8-K - TINY CO (0000000001) (Filer)</title>
<link rel="alternate" href="https://www.sec.gov/tiny"/><summary type="html">Item 5.07: Submission of Matters</summary>
<updated>2026-12-14T19:00:00-05:00</updated><id>urn:tag:sec.gov,2008:accession-number=0000000001-26-000002</id></entry>
</feed>"""

RSS = b"""<?xml version="1.0"?><rss version="2.0"><channel><title>t</title>
<item><title>NVIDIA Announces Record Data Center Partnership</title><link>https://nvidianews.nvidia.com/news/a?utm_source=x</link>
<pubDate>Tue, 15 Dec 2026 00:00:00 GMT</pubDate><description>NVIDIA (NASDAQ: NVDA) today...</description></item>
<item><title>Old release</title><link>https://nvidianews.nvidia.com/news/old</link><pubDate>Mon, 01 Dec 2026 00:00:00 GMT</pubDate></item>
</channel></rss>"""

FED = b"""<?xml version="1.0"?><rss version="2.0"><channel><title>fed</title>
<item><title>Federal Reserve issues FOMC statement</title><link>https://www.federalreserve.gov/newsevents/pressreleases/monetary20261209a.htm</link>
<pubDate>Wed, 09 Dec 2026 19:00:00 GMT</pubDate></item></channel></rss>"""


# ------------------------------------------------------------------ source parsers
def test_sec_edgar_ingestion_maps_ticker_and_items():
    items = S.parse_sec_atom(SEC_ATOM, {1045810: {"ticker": "NVDA", "title": "NVIDIA CORP"}})
    assert len(items) == 2  # 'Reporting' (insider) entry excluded
    nv = items[0]
    assert nv.ticker == "NVDA" and nv.raw["items"] == ["2.02", "9.01"]
    assert "results of operations" in nv.headline and nv.url.startswith("https://www.sec.gov/Archives")
    assert nv.published_at == datetime(2026, 12, 15, 0, 5, tzinfo=UTC)
    assert items[1].ticker is None  # unmapped CIK -> no ticker


def test_company_ir_rss_ingestion():
    items = S.parse_rss(RSS, source_key="ir:NVDA", source_name="NVDA IR", category="company_ir", ticker="NVDA")
    assert items[0].ticker == "NVDA" and items[0].headline.startswith("NVIDIA Announces")


def test_fed_feed_classifies_fomc(monkeypatch):
    http = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, content=FED)))
    items = S.fetch_fed(http)
    assert items[0].classification == "fomc_statement" and items[0].is_macro and len(items) == 1  # de-duplicated across feeds


def test_fred_ingestion_emits_only_observations():
    def h(r):
        assert r.url.params["api_key"] == "k"
        return httpx.Response(200, json={"observations": [{"date": "2026-12-01", "value": "4.33", "realtime_start": "2026-12-10"},
                                                          {"date": "2026-11-01", "value": "4.40"}]})
    items = S.fetch_fred(httpx.Client(transport=httpx.MockTransport(h)), "k")
    assert len(items) == len(S.FRED_SERIES)
    assert items[0].is_macro and items[0].external_id.endswith(":2026-12-01") and "prior 4.40" in items[0].headline


def test_bls_ingestion_and_error():
    ok = {"status": "REQUEST_SUCCEEDED", "Results": {"series": [{"seriesID": "CUUR0000SA0", "data": [
        {"year": "2026", "period": "M11", "periodName": "November", "value": "325.1"},
        {"year": "2026", "period": "M10", "periodName": "October", "value": "324.0"}]}]}}
    items = S.fetch_bls(httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, json=ok))), None)
    assert items[0].external_id == "CUUR0000SA0:2026:M11" and items[0].classification == "bls_CUUR0000SA0"
    bad = {"status": "REQUEST_NOT_PROCESSED", "message": ["daily threshold"]}
    with pytest.raises(S.SourceError):
        S.fetch_bls(httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, json=bad))), None)


def test_ticker_extraction_and_invalid_ticker():
    aliases = {"nvidia": "NVDA", "apple": "AAPL"}
    assert S.extract_ticker("Shares of Nvidia jump", aliases) == "NVDA"
    assert S.extract_ticker("Acme (NYSE: ACME) beats", aliases) == "ACME"
    assert S.extract_ticker("Markets wrap: stocks mixed", aliases) is None
    assert S.extract_ticker("Apple and Nvidia lead", aliases) is None  # ambiguous -> no guess


# ------------------------------------------------------------------ ingestion pipeline
def _fetchers(items_by_key):
    return {k: (lambda v=v: v) for k, v in items_by_key.items()}


def _item(key, cat, url, headline, ticker="NVDA", pub=None, **kw):
    return S.RawItem(source_key=key, source_name=key, category=cat, external_id=url, headline=headline, url=url,
                     published_at=pub or NOW - timedelta(minutes=20), ticker=ticker, **kw)


def test_duplicate_detection_and_corroboration(db, settings):
    _, cfg = cs.current_config(db)
    a = _item("ir:NVDA", "company_ir", "https://nvidianews.nvidia.com/news/a", "NVIDIA announces record data center partnership with Acme")
    dup = _item("ir:NVDA", "company_ir", "https://nvidianews.nvidia.com/news/a?utm_source=rss", "same story")
    media = _item("cnbc_business", "media", "https://www.cnbc.com/2026/12/15/nvidia.html", "Nvidia announces record data center partnership with Acme, shares rise")
    stats = run_ingestion(db, cfg, None, settings, NOW, fetchers=_fetchers({"ir:NVDA": [a, dup], "cnbc_business": [media]}), force=True)
    assert stats["new"] == 2  # utm variant of the same URL is the same event
    evs = db.execute(select(NewsEvent).order_by(NewsEvent.id)).scalars().all()
    assert evs[0].cluster_id == evs[1].cluster_id and evs[1].duplicate_status == "corroborating"
    assert evs[0].verification_status == "corroborated"
    rel = db.execute(select(NewsEventRelationship)).scalar_one()
    assert rel.relation == "corroborates"
    # rerun: nothing new (persistent dedupe)
    assert run_ingestion(db, cfg, None, settings, NOW, fetchers=_fetchers({"ir:NVDA": [a]}), force=True)["new"] == 0


def test_stale_news_rejected_and_attributed(db, settings):
    _, cfg = cs.current_config(db)
    old = _item("ir:NVDA", "company_ir", "https://nvidianews.nvidia.com/news/old", "Old release", pub=NOW - timedelta(days=10))
    run_ingestion(db, cfg, None, settings, NOW, fetchers=_fetchers({"ir:NVDA": [old]}), force=True)
    ev = db.execute(select(NewsEvent)).scalar_one()
    assert ev.is_stale and ev.prefilter_status == "skipped" and "stale" in ev.prefilter_reason
    assert ev.source.name == "NVDA Investor Relations" and ev.url == "https://nvidianews.nvidia.com/news/old"
    assert ev.source_reliability == ev.source.credibility and ev.event_uid and ev.ingested_at


def test_source_failure_is_isolated_and_logged(db, settings):
    _, cfg = cs.current_config(db)

    def boom():
        raise S.SourceError("HTTP 503")
    good = _item("ir:NVDA", "company_ir", "https://nvidianews.nvidia.com/news/z", "NVIDIA unveils new chip")
    stats = run_ingestion(db, cfg, None, settings, NOW, fetchers={"federal_reserve": boom, "ir:NVDA": lambda: [good]}, force=True)
    assert stats["new"] == 1 and "federal_reserve" in stats["errors"]
    fed = db.execute(select(NewsSource).where(NewsSource.key == "federal_reserve")).scalar_one()
    assert fed.consecutive_failures == 1 and fed.last_error
    assert db.execute(select(SystemEvent).where(SystemEvent.component == "news")).first()


def test_long_filing_classification_and_bad_item_do_not_block_feed(db, settings, monkeypatch):
    _, cfg = cs.current_config(db)
    long_cls = "8-K:" + ",".join(["1.01", "1.02", "2.01", "2.03", "3.02", "3.03", "4.01", "5.01", "5.02", "5.03", "5.06", "7.01", "9.01"])
    assert len(long_cls) > 64
    big = _item("sec_edgar", "regulatory", "https://sec/long", "8-K filed by Many Items Inc", classification=long_cls)
    bad = _item("sec_edgar", "regulatory", "https://sec/bad", "8-K filed by Broken Inc")
    after = _item("sec_edgar", "regulatory", "https://sec/after", "8-K filed by Later Inc")
    from anchorline.news import ingest as I
    real = I.store_item

    def flaky(db_, src, it, cfg_, now):
        if it.url == "https://sec/bad":
            raise ValueError("simulated database rejection")
        return real(db_, src, it, cfg_, now)
    monkeypatch.setattr(I, "store_item", flaky)
    stats = run_ingestion(db, cfg, None, settings, NOW, fetchers=_fetchers({"sec_edgar": [big, bad, after]}), force=True)
    assert stats["new"] == 2
    evs = {e.url: e for e in db.execute(select(NewsEvent)).scalars().all()}
    assert len(evs["https://sec/long"].classification) <= 64 and "https://sec/after" in evs
    assert db.execute(select(SystemEvent).where(SystemEvent.message.like("Skipped one item from sec_edgar%"))).first()


def test_prefilter_rules(db, settings):
    _, cfg = cs.current_config(db)
    items = {
        "sec_edgar": [_item("sec_edgar", "regulatory", "https://sec/1", "8-K filed by NVIDIA", raw={"form": "8-K", "items": ["5.07", "9.01"]}),
                      _item("sec_edgar", "regulatory", "https://sec/2", "8-K filed by Apple: results", ticker="AAPL", raw={"form": "8-K", "items": ["2.02"]})],
        "fred": [_item("fred", "economic_data", "https://fred/1", "CPI 3.1", ticker=None, is_macro=True)],
        "cnbc_business": [_item("cnbc_business", "media", "https://cnbc/1", "Stocks mixed", ticker=None)],
    }
    run_ingestion(db, cfg, None, settings, NOW, fetchers=_fetchers(items), force=True)
    sel = prefilter(db, cfg, limit=5)
    assert [e.ticker for e in sel] == ["AAPL"]
    reasons = {e.url: e.prefilter_reason for e in db.execute(select(NewsEvent)).scalars()}
    assert "not in the material set" in reasons["https://sec/1"]
    assert "macro" in reasons["https://fred/1"]
    assert "no identifiable" in reasons["https://cnbc/1"]


# ------------------------------------------------------------------ Gemini analysis
def test_gemini_schema_valid_and_tokens_tracked(db, gemini, gem_script, clock):
    ev = make_event(db, "NVDA", now=clock())
    gem_script.responses = [good_analysis("NVDA")]
    an = analyse_event(db, gemini, ev, None, budget=10)
    assert an.status == "ok" and an.analysis["recommended_decision"] == "BUY"
    assert an.prompt_tokens == 800 and ev.url in an.analysis["evidence_links"]
    body = gem_script.requests[0]
    assert body["generationConfig"]["responseMimeType"] == "application/json" and "responseSchema" in body["generationConfig"]


def test_gemini_incorrect_json_is_retried_then_no_trade(db, gemini, gem_script, alpaca, clock):
    ev = make_event(db, "NVDA", now=clock())
    gem_script.responses = ["{not json", {"headline": "missing fields"}]
    an = analyse_event(db, gemini, ev, None, budget=10)
    assert an.status == "invalid_schema" and len(gem_script.requests) == 2
    v, cfg = cs.current_config(db)
    d = decide(db, ev, an, None, load_account_state(alpaca), cfg, v, True, clock())
    assert d.decision == "NO_TRADE" and "never trade without a validated analysis" in d.rejection_reason


def test_gemini_rate_limit_keeps_event_pending(db, gemini, gem_script, clock):
    ev = make_event(db, "NVDA", now=clock())
    ev.prefilter_status = "selected"
    gem_script.responses = [429]
    an = analyse_event(db, gemini, ev, None, budget=10)
    assert an.status == "unavailable" and ev.prefilter_status == "pending"
    assert not db.execute(select(NewsAnalysis)).first()  # nothing persisted as an analysis


def test_gemini_outage(db, gemini, gem_script, clock, monkeypatch):
    monkeypatch.setattr("anchorline.clients.gemini.time.sleep", lambda s: None)
    ev = make_event(db, "NVDA", now=clock())
    gem_script.responses = [500, 503]
    an = analyse_event(db, gemini, ev, None, budget=10)
    assert an.status == "unavailable" and an.recommended_decision == "NO_TRADE"


def test_gemini_budget_enforced(db, gemini, gem_script, clock):
    from anchorline.ops import add_usage
    from anchorline.clients.gemini import pacific_day
    add_usage(db, "gemini", "requests", 10, day=pacific_day())
    with pytest.raises(GeminiBudgetExhausted):
        gemini.generate_json(db, "x", {}, NewsAnalysis, daily_budget=10)
    assert gem_script.requests == []


def test_unsupported_ticker_claim_forces_no_trade(db, gemini, gem_script, clock):
    ev = make_event(db, "NVDA", now=clock())
    gem_script.responses = [good_analysis("AMD")]
    an = analyse_event(db, gemini, ev, None, budget=10)
    assert an.recommended_decision == "NO_TRADE" and any("forcing NO_TRADE" in f for f in an.analysis["validation_flags"])


def test_contradictory_sources_low_confidence_no_trade(db, alpaca, clock):
    alpaca.prices["NVDA"] = 100.0
    ev = make_event(db, "NVDA", now=clock())
    an = NewsAnalysis(event_id=ev.id, cluster_id=ev.cluster_id, status="ok", recommended_decision="BUY", confidence=0.7,
                      analysis=good_analysis("NVDA", confidence=0.7, contradictory_evidence=["Reuters says deal not final"]))
    db.add(an); db.flush()
    from anchorline.market import take_snapshot
    snap = take_snapshot(db, alpaca, "NVDA", now=clock())
    v, cfg = cs.current_config(db)
    d = decide(db, ev, an, snap, load_account_state(alpaca), cfg, v, True, clock())
    assert d.decision == "NO_TRADE" and "contradictory" in d.rejection_reason


def test_missing_evidence_scores_zero(db, clock):
    ev = make_event(db, "NVDA", now=clock())
    _, cfg = cs.current_config(db)
    s = score_trade(ev, ev.source, None, None, cfg, clock())
    for k in ("materiality", "novelty", "market_confirmation", "risk_reward"):
        assert s["components"][k]["points"] == 0, k
    assert s["total"] < cfg["min_quality_score"]
    assert all(c["evidence"] for c in s["components"].values())  # every score is explained


def test_low_confidence_no_trade(db, alpaca, clock):
    alpaca.prices["NVDA"] = 100.0
    ev = make_event(db, "NVDA", now=clock())
    an = NewsAnalysis(event_id=ev.id, cluster_id=ev.cluster_id, status="ok", recommended_decision="BUY", confidence=0.3,
                      analysis=good_analysis("NVDA", confidence=0.3))
    db.add(an); db.flush()
    from anchorline.market import take_snapshot
    v, cfg = cs.current_config(db)
    d = decide(db, ev, an, take_snapshot(db, alpaca, "NVDA", now=clock()), load_account_state(alpaca), cfg, v, True, clock())
    assert d.decision == "NO_TRADE"


def test_gemini_overload_retries_on_fallback_model(db, gemini, gem_script, monkeypatch):
    from pydantic import BaseModel
    monkeypatch.setattr("anchorline.clients.gemini.time.sleep", lambda s: None)
    gemini.model, gemini.fallback_model = "primary-model", "backup-model"

    class R(BaseModel):
        ok: bool
    gem_script.responses = [503, {"ok": True}]
    res, _ = gemini.generate_json(db, "p", {"type": "OBJECT"}, R, daily_budget=10)
    assert res.ok and "primary-model" in gem_script.urls[0] and "backup-model" in gem_script.urls[1]
    assert gemini.last_model == "backup-model"


PR_RSS = b"""<?xml version="1.0"?><rss version="2.0"><channel><title>Business Wire</title>
<item><title>Acme Robotics Wins $400 Million Defense Contract</title>
<link>https://www.businesswire.com/news/home/20261215000001/en/</link>
<description>BOSTON--(BUSINESS WIRE)--Acme Robotics, Inc. (NYSE: ACME) today announced a five-year contract...</description>
<pubDate>Tue, 15 Dec 2026 00:10:00 GMT</pubDate><guid>bw-1</guid></item>
<item><title>Local Bakery Opens Second Store</title>
<link>https://www.businesswire.com/news/home/20261215000002/en/</link>
<description>A privately held bakery announced...</description>
<pubDate>Tue, 15 Dec 2026 00:12:00 GMT</pubDate><guid>bw-2</guid></item>
</channel></rss>"""


def test_press_release_feeds_ingested_with_ticker_and_trust(db, settings):
    _, cfg = cs.current_config(db)
    assert {f["key"] for f in cfg["press_release_feeds"]} >= {"pr_businesswire", "pr_prn_earnings"}
    items = S.parse_rss(PR_RSS, source_key="pr_businesswire", source_name="Business Wire", category="press_release",
                        classification="company_release")
    stats = run_ingestion(db, cfg, None, settings, NOW, fetchers=_fetchers({"pr_businesswire": items}), force=True)
    assert stats["new"] == 2
    acme, bakery = db.execute(select(NewsEvent).order_by(NewsEvent.id)).scalars().all()
    assert acme.ticker == "ACME" and acme.source_category == "press_release"  # "(NYSE: ACME)" in the excerpt
    assert bakery.ticker is None  # private company: never guessed, later skipped by the prefilter
    src = db.execute(select(NewsSource).where(NewsSource.key == "pr_businesswire")).scalar_one()
    assert src.category == "press_release" and src.credibility == 0.75 and src.name == "Business Wire"
    assert len(acme.excerpt) <= 300  # headline + short excerpt + link only, never the full article


def test_business_wire_keeps_english_original_only():
    rss = b"""<?xml version="1.0"?><rss version="2.0"><channel><title>Business Wire</title>
<item><title>Acme Robotics Wins Contract</title><link>http://www.businesswire.com/news/home/20261214000001/en/Acme-Robotics?feedref=abc</link>
<description>(NYSE: ACME) announced</description><pubDate>Wed, 16 Dec 2026 06:10:00 UT</pubDate><guid>20261214000001en</guid></item>
<item><title>Riassunto: Acme Robotics vince un contratto</title><link>http://www.businesswire.com/news/home/20261214000002/it/?feedref=abc</link>
<description>(NYSE: ACME)</description><pubDate>Wed, 16 Dec 2026 06:11:00 UT</pubDate><guid>20261214000002it</guid></item>
</channel></rss>"""
    items = S.parse_rss(rss, source_key="pr_businesswire", source_name="Business Wire", category="press_release")
    assert [i.headline for i in items] == ["Acme Robotics Wins Contract"]  # translation dropped: not a second source
    assert items[0].url == "http://www.businesswire.com/news/home/20261214000001/en/Acme-Robotics"  # tracking removed
    assert items[0].published_at == datetime(2026, 12, 16, 6, 10, tzinfo=UTC)  # "UT" read as UTC


def test_owner_source_set_reads_only_the_chosen_sources(db, settings):
    from anchorline.news.ingest import active_source_keys
    from anchorline.views import sources_list
    assert active_source_keys(cs.DEFAULTS) == {"sec_edgar", "federal_reserve", "bls", "fred", "ir:AAPL", "ir:NVDA", "ir:MSFT",
                                               "pr_businesswire", "pr_prn_earnings", "pr_prn_mergers", "pr_prn_health",
                                               "cnbc_earnings"}
    # apply the default source set as a new config version
    _, cur = cs.current_config(db)
    keys = ("ir_feeds", "supplementary_feeds", "press_release_feeds", "disabled_sources")
    proposed = {**cur, **{k: cs.DEFAULTS[k] for k in keys}}
    cs.apply_config(db, proposed, [cs.ChangeResult(k, cs.DEFAULTS[k], True, "owner", cs.DEFAULTS[k], cur.get(k)) for k in keys],
                    "owner", "apply the default source set")
    db.commit()
    _, cfg = cs.current_config(db)
    called = []
    fetch = {k: (lambda k=k: called.append(k) or []) for k in ("fred", "ir:NVDA", "cnbc_business", "sec_edgar", "pr_businesswire")}
    run_ingestion(db, cfg, None, settings, NOW, fetchers=fetch, force=True)
    assert set(called) == {"sec_edgar", "pr_businesswire", "ir:NVDA", "fred"}  # cnbc_business is off: never fetched
    # a built-in source can be switched off by configuration
    cs.apply_config(db, {**cfg, "disabled_sources": ["fred"]}, [], "test", "switch FRED off"); db.commit()
    _, cfg = cs.current_config(db); called.clear()
    run_ingestion(db, cfg, None, settings, NOW, fetchers=fetch, force=True)
    assert "fred" not in called and "fred" not in active_source_keys(cfg)
    assert {s["key"] for s in sources_list(db)} == active_source_keys(cfg)  # dashboards list only active sources


def test_pr_newswire_translations_are_dropped():
    from anchorline.news import sources as S
    feed = b"""<?xml version="1.0"?><rss version="2.0" xmlns:dc="http://purl.org/dc/elements/1.1/"><channel>
<item><title>Cognizant launches AI mortgage platform (NASDAQ: CTSH)</title>
<link>https://www.prnewswire.com/news-releases/cognizant-launches-1.html</link><dc:language>en-US</dc:language>
<pubDate>Tue, 15 Dec 2026 23:51:00 +0000</pubDate></item>
<item><title>Cognizant fuehrt KI-gestuetzte Hypothekenplattform ein (NASDAQ: CTSH)</title>
<link>https://www.prnewswire.com/news-releases/cognizant-fuhrt-2.html</link><dc:language>de</dc:language>
<pubDate>Tue, 15 Dec 2026 23:51:00 +0000</pubDate></item>
<item><title>Cognizant lance un service hypothecaire (NASDAQ: CTSH)</title>
<link>https://www.prnewswire.com/news-releases/cognizant-lance-3.html</link><dc:language>fr</dc:language>
<pubDate>Tue, 15 Dec 2026 23:51:00 +0000</pubDate></item>
<item><title>Untagged release (NYSE: XYZ)</title><link>https://www.prnewswire.com/news-releases/untagged-4.html</link>
<pubDate>Tue, 15 Dec 2026 23:51:00 +0000</pubDate></item>
</channel></rss>"""
    items = S.parse_rss(feed, source_key="pr_prn_mergers", source_name="PR Newswire", category="press_release",
                        classification="company_release")
    assert [i.headline.split()[0] for i in items] == ["Cognizant", "Untagged"]
    assert items[0].ticker == "CTSH" and "launches" in items[0].headline


def test_every_stored_excerpt_is_at_most_300_chars(db, settings):
    from anchorline.news import sources as S
    from anchorline.news.ingest import run_ingestion
    from anchorline.models import NewsEvent
    from anchorline import config_store as cs
    long = "Filed: 2026-12-15 AccNo: 1 Size: 5 KB " + "Item 5.02: Departure of Directors " * 30
    item = S.RawItem(source_key="sec_edgar", source_name="SEC EDGAR", category="regulatory", external_id="x1",
                     headline="8-K filed by TEST CORP", url="https://www.sec.gov/x1", excerpt=long,
                     published_at=NOW, event_at=NOW, ticker="AAPL")
    _, cfg = cs.current_config(db)
    run_ingestion(db, cfg, None, settings, NOW, fetchers={"sec_edgar": lambda: [item]}, force=True)
    ev = db.execute(select(NewsEvent).where(NewsEvent.external_id == "x1")).scalar_one()
    assert len(ev.excerpt) <= 300


def test_source_error_never_stores_an_api_key(db, settings, monkeypatch):
    from anchorline.news.ingest import run_ingestion
    from anchorline.ops import scrub
    from anchorline import config_store as cs
    monkeypatch.setattr(settings, "bls_api_key", "abcdef0123456789abcdef0123456789")
    assert "abcdef0123456789" not in scrub("The key:abcdef0123456789abcdef0123456789 provided by the User is invalid")
    assert "zz99" not in scrub("BLS: 'The key: zz99yy88xx77ww66 provided is invalid'")

    def bad():
        raise RuntimeError("BLS: REQUEST_NOT_PROCESSED ['The key:abcdef0123456789abcdef0123456789 provided by the User is invalid']")
    _, cfg = cs.current_config(db)
    run_ingestion(db, cfg, None, settings, NOW, fetchers={"bls": bad}, force=True)
    src = db.execute(select(NewsSource).where(NewsSource.key == "bls")).scalar_one()
    ev = db.execute(select(SystemEvent).order_by(SystemEvent.id.desc())).scalars().first()
    assert "abcdef0123456789" not in (src.last_error or "") and "abcdef0123456789" not in ev.message
    assert "invalid" in src.last_error
