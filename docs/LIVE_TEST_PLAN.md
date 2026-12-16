# Anchorline: full live test plan

Status: **plan only, nothing run yet.** Tests start when the owner gives the command.
Target system: Render backend, Supabase database, Alpaca Paper, Gmail relay, Vercel dashboard.
Suggested window: 16:00–18:30 IST, so tests don't overlap the 19:00 IST report or the 20:00 IST market open.

Every result is recorded as PASS / FAIL / BLOCKED, with evidence (a response, a database row, a screenshot, a Gmail id).
Nothing is assumed: if a check cannot be made, it is reported as not run.

---

## 1. Integration: Alpaca ↔ backend ↔ database

| ID | Test | Pass when |
|---|---|---|
| INT-01 | Broker client is on the paper endpoint only | Base URL is `paper-api.alpaca.markets`; the live endpoint and live keys are refused |
| INT-02 | Account read | Equity, cash and buying power returned and match the dashboard |
| INT-03 | Market clock and calendar | Alpaca's clock and calendar match the `market_calendar` table for 16–18 Dec |
| INT-04 | Market data | Latest quote and snapshot returned for AAPL, MSFT, NVDA, with timestamps |
| INT-05 | Asset lookup | Tradable/shortable flags returned; an invalid symbol is rejected cleanly |
| INT-06 | Reconciliation | Positions and open orders in the database equal Alpaca's (both empty today) |
| INT-07 | Snapshot write path | The latest `portfolio_snapshots` row equals Alpaca's account values |
| INT-08 | Order path (**decision needed**) | See "Decisions" below |

## 2. Database: tables, columns and rows

| ID | Test | Pass when |
|---|---|---|
| DB-01 | Every table exists | All tables in the code's models exist in Supabase |
| DB-02 | Column match | Each column in the code exists in the database with a compatible type and nullability (catches any missed migration, e.g. 003) |
| DB-03 | Keys and constraints | Primary keys, unique keys (one analysis per news cluster, one decision per cluster, unique config version) and foreign keys are present |
| DB-04 | Row-level security | RLS on for every table; no anonymous read of data through Supabase's public API |
| DB-05 | Row counts | Count per table, reported, and compared with what the dashboard shows |
| DB-06 | Data integrity | No orphan rows (decisions without news, orders without decisions, replies without emails); exactly one current config; every BUY/SELL decision has a catalyst URL and thesis |
| DB-07 | No secrets in data | No API keys or passwords stored in any table |
| DB-08 | Config history | Versions 1–5 are complete, in order, each with who, why and what changed |

## 3. News sources: what is read, and access to each

The agent does **not scrape web pages**. It reads public RSS feeds and official APIs only. 12 sources, 16 addresses, 10 websites:

| Source | Address(es) | Method |
|---|---|---|
| SEC EDGAR | sec.gov (latest filings feed + company ticker list) | Atom feed + JSON, with the required contact User-Agent |
| Federal Reserve | federalreserve.gov (3 feeds: monetary policy, all press, speeches) | RSS |
| FRED | api.stlouisfed.org | API with key |
| BLS | api.bls.gov | API with key (added 16 Dec) |
| Apple, Microsoft, Nvidia IR | apple.com, news.microsoft.com, nvidianews.nvidia.com | RSS |
| Business Wire | feed.businesswire.com | RSS |
| PR Newswire Earnings, M&A, Health | prnewswire.com (3 feeds) | RSS |
| CNBC Earnings | cnbc.com | RSS |

| ID | Test | Pass when |
|---|---|---|
| SRC-01 | Reachability from this Mac | Every address answers 200 with a parseable feed |
| SRC-02 | Reachability from Render (where the agent runs) | Every source's last fetch on the live system succeeded, with its time |
| SRC-03 | Access and keys | FRED and BLS accept their keys (BLS: first keyed fetch at ~16:58 IST) |
| SRC-04 | Items and tickers | Items fetched per source in the last 24 h, and how many carried a ticker |
| SRC-05 | Polite use | Each source is fetched no more often than its set interval; no source has been blocked (403/429) |
| SRC-06 | Storage rule | Only headline, ≤300-character excerpt and link are stored, never full articles |

## 4. End-to-end functional test (live, no forced trade)

| ID | Test | Pass when |
|---|---|---|
| E2E-01 | Scheduler | pg_cron fires every minute; each tick records status ok, with no overlap |
| E2E-02 | News → screen | New items move from ingested to analysed or skipped, each with a reason |
| E2E-03 | Screen → Gemini | One live analysis runs on a real candidate (if any), and the JSON is valid and stored (**uses Gemini budget**) |
| E2E-04 | Gemini → decision | The decision is made by the rules (score, risk checks), shown on the dashboard with its reasons |
| E2E-05 | Decision → broker | Only if a real candidate passes at the market open; otherwise reported as "no qualifying news" (never forced) |
| E2E-06 | Exit rules | Exit deadlines calculated for any open position (none at present) |
| E2E-07 | Report pipeline | Today's 19:00 IST report is created, sent, with a Gmail id, and contains real figures |
| E2E-08 | Full automated suite | All 105 automated tests pass on the current code |

## 5. Email loop

| ID | Test | Pass when |
|---|---|---|
| MAIL-01 | Relay is alive | The Gmail relay checks in every 5 minutes |
| MAIL-02 | Outbound | A labelled test email to squad_1 is sent, with a Gmail id (**needs your OK**) |
| MAIL-03 | BCC | You receive the BCC copy, and the database marks it confirmed |
| MAIL-04 | Question | squad_1 asks a question; the reply lands **in the same thread** within ~5 min and uses only real figures |
| MAIL-05 | Rejected instruction | squad_1 asks for something forbidden (e.g. "raise max per stock to 12%"); reply explains the rejection; **no setting changes** |
| MAIL-06 | Acknowledgement | squad_1 sends "Thanks"; reply in thread says nothing was traded or changed |
| MAIL-07 | Outsider ignored | An email from any other address gets no reply and changes nothing |
| MAIL-08 | Daily report email | Tonight's 19:00 report arrives at squad_1 with your BCC |

Each squad_1 test email uses 1–2 Gemini calls (MAIL-04/05). Tonight the agent has only 4 analyses left, so email tests reduce how much news it can analyse during the session.

## 6. Dashboard: every page and tab (each "frame")

Checked in a browser on the live site, desktop and phone width, with console errors recorded:

| ID | Page / tab | Pass when |
|---|---|---|
| UI-01 | Home (role picker) | Loads; each role opens its dashboard |
| UI-02 | Karthik · Overview | Live equity, pilot week, session checklist, risk limits, agent status |
| UI-03 | Karthik · Trades & decisions | All decisions listed; a decision opens with its thesis, source link and risk checks |
| UI-04 | Karthik · News intelligence | Feed loads; skip reasons shown |
| UI-05 | Karthik · Sources & learning | 12 sources with trust scores |
| UI-06 | Karthik · Configuration & email | Versions 1–5 and incoming emails |
| UI-07 | Karthik · Operations | Health tiles, costs, emails, events, job runs |
| UI-08 | Karthik · Tests | 60 cases; filters and row details work |
| UI-09 | Owner | Portfolio, at a glance, sources, news |
| UI-10 | Family | Demo allocation clearly labelled; only that family's data |
| UI-11 | Numbers match | Figures on screen equal the database and Alpaca |
| UI-12 | No errors | No console errors or failed requests on any page |

## 7. Load test (read-only)

| ID | Test | Pass when |
|---|---|---|
| LOAD-01 | Dashboard API under load | ~20 users at once, ~600 requests over ~2 min to the read-only dashboard APIs: no errors, median and 95th-percentile times reported |
| LOAD-02 | Website under load | The same for the Vercel pages |
| LOAD-03 | Agent unaffected | Scheduler ticks stay on time and ok during the load |

Load is kept on read-only endpoints. It never calls Gemini, the broker or email, and it stops automatically if errors pass 5%.

## 8. Report correctness (added by the owner)

| ID | Test | Pass when |
|---|---|---|
| RPT-01 | Report figures | Every number in tonight's report (equity, cash, trades, decisions, news counts) matches the database and Alpaca at the time it was written |
| RPT-02 | Quiet-day wording | If no trade was filled, the report says "No trade executed today" and gives the real reasons |
| RPT-03 | Links and theses | Every trade in the report has its news link and thesis |

Not included, by the owner's choice: security, free-tier usage, recovery and time-zone checks.

## Decisions (confirmed by the owner, 16 Dec)

1. **Alpaca:** read-only live checks (INT-01 to INT-07). INT-08 is not run: no order is placed, because the brief forbids orders without a news catalyst. The order flow is covered by the automated tests.
2. **Email:** full loop. I send one labelled test email to squad_1 (with your BCC). Then someone with squad_1 access sends 3 emails: a question, a forbidden change, and "Thanks". MAIL-07 (outsider) needs one email from any other address.
3. **Load:** moderate, read-only, auto-stop above 5% errors.

**Runs only on the owner's command.**
