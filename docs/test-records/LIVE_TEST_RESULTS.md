# Anchorline: live end-to-end test results

Run on **16 Dec 2026, 16:10–16:25 IST**, against the live system: Alpaca Paper, Render API, Supabase, Vercel site and Gmail relay.
The plan is in [LIVE_TEST_PLAN.md](LIVE_TEST_PLAN.md). No order was placed and no setting was changed by the tests.

**Summary:**
- **46 passed.**
- **2 fixed during the run** (SRC-06, LOAD-03).
- **7 waiting:**
  - 4 need emails sent from squad_1 or another address (MAIL-04 to MAIL-07);
  - 1 is BLS's first keyed fetch, about 17:00 IST (SRC-03);
  - 2 are tonight's report: RPT-01 to RPT-03, E2E-07 and MAIL-08 all come from the same 19:00 IST report.
- **2 not applicable today** (E2E-05, E2E-06: nothing qualified, so there is nothing to buy or exit).
- **1 not run by decision** (INT-08: no order placed).

## Alpaca ↔ backend ↔ database

| ID | Result | Evidence |
|---|---|---|
| INT-01 | PASS | Base URL `paper-api.alpaca.markets`; a client pointed at `api.alpaca.markets` is refused ("Refusing non-paper Alpaca endpoint"); account verified as paper |
| INT-02 | PASS | Account ACTIVE, equity $100,000, cash $100,000, buying power $200,000, not blocked: same as the dashboard |
| INT-03 | PASS | Alpaca calendar and our `market_calendar` agree for 16, 17, 18 Dec (09:30–16:00 New York) |
| INT-04 | PASS | Snapshots returned for AAPL $327.67, MSFT $422.34, NVDA $118.86 (last trades of 15 Dec, timestamped) |
| INT-05 | PASS | AAPL tradable and shortable; the invalid symbol ZZZZZQ returns nothing, with no crash |
| INT-06 | PASS | Broker positions 0, open orders 0; database positions 0, open orders 0; last reconciliation ok, no mismatches |
| INT-07 | PASS | Latest snapshot $100,000 / $100,000 / $200,000 equals Alpaca |
| INT-08 | NOT RUN | By decision: read-only checks only, no order |

## Database

| ID | Result | Evidence |
|---|---|---|
| DB-01 | PASS | 26 tables in the code, 26 in Supabase, none missing or extra |
| DB-02 | PASS | 300 columns checked: none missing (including migration 003's `bcc`, `bcc_confirmed`, `thread_gmail_id`), no NOT NULL mismatch. Date-time columns are `timestamp with time zone` (correct) |
| DB-03 | PASS | 26 primary keys, 22 foreign keys, 169 checks, 18 unique indexes: one analysis per news cluster, one entry decision per cluster, unique order ids, unique config version, unique job slot |
| DB-04 | PASS | Row-level security on for all 26 tables with no public policies, so Supabase's public API returns nothing |
| DB-05 | PASS | 689 news items, 20 analyses, 11 decisions, 0 orders, 0 fills, 91 snapshots, 1,424 job runs, 5 config versions, 2 emails. These match the dashboard (689 news · 11 decisions) |
| DB-06 | PASS | No orphan rows; exactly 1 current config; no BUY/SELL without link and thesis; no duplicate decisions |
| DB-07 | PASS | No API keys, tokens or database passwords found in any text or JSON column |
| DB-08 | PASS | Versions 1–5 in order, each with who, why and what changed |

## News sources

| ID | Result | Evidence |
|---|---|---|
| SRC-01 | PASS | All 15 addresses answered from a test machine in 0.05–3 s: 13 feeds returned items, FRED answered (400 without a key, as expected), BLS answered |
| SRC-02 | PASS | On the live system, 12/12 active sources up with recent successes. Earlier one-off errors (SEC timeout, one Fed 404) recovered with 0 failures since |
| SRC-03 | FRED PASS · BLS PENDING at time of writing | FRED: 6 items with the key. BLS: last error was the keyless daily limit; first keyed fetch due about 17:00 IST |
| SRC-04 | PASS | Last 24 h: SEC 408 items (367 with ticker), Fed 46, CNBC 29, Business Wire 29, PR Newswire 62, company newsrooms 52, FRED 6, BLS 5 |
| SRC-05 | PASS | Fetched at set intervals (SEC 5 min; press 10 min; company and Fed 15 min; FRED/BLS 6 h). Never blocked: 0 × 403/429 |
| SRC-06 | **FIXED** | 19 SEC items had excerpts of 304–600 characters (filing metadata, not articles). Now capped at 300 for every source; the 19 rows were trimmed and a test added. Commit `33480ca` |

**Websites read:**
- 10 websites, 15 addresses in all: sec.gov, federalreserve.gov, stlouisfed.org, bls.gov, apple.com, nvidianews.nvidia.com, news.microsoft.com, cnbc.com, businesswire.com and prnewswire.com.
- All are public RSS feeds or official APIs. Nothing is scraped from web pages.

## End to end

| ID | Result | Evidence |
|---|---|---|
| E2E-01 | PASS | 118/118 ticks ok in the last 2 h, never two in one minute. One missed minute in 6 h (14:33 IST) was the Render redeploy for FRED |
| E2E-02 | PASS | Last 24 h: 20 selected, 669 skipped, every skip with a reason |
| E2E-03 | PASS | 20 stored analyses, all valid (13 on gemini-3.5-flash-lite, 7 on the fallback). No new call was spent: the email tests will use Gemini |
| E2E-04 | PASS | 11 decisions, all NO_TRADE with reasons (score below 65, stale news, SELL with nothing held, owner cancelled) |
| E2E-05 | N/A today | Nothing qualifies yet; the agent will act at 20:00 IST only if it does |
| E2E-06 | N/A today | No open positions |
| E2E-07 | PENDING at time of writing | Tonight's 19:00 IST report |
| E2E-08 | PASS | **106/106** automated tests pass (105 + the new excerpt test) |

## Email loop

| ID | Result | Evidence |
|---|---|---|
| MAIL-01 | PASS | Relay checking in (last 16:14 IST) |
| MAIL-02 | PASS | "[TEST] Anchorline live test…" queued 16:10, sent 16:14 IST with Gmail id `1a27e73c66350af4` |
| MAIL-03 | PASS | Relay confirmed the BCC; the owner confirmed the copy arrived at 16:14 IST |
| MAIL-04 | PENDING at time of writing | Needs squad_1 to ask a question |
| MAIL-05 | PENDING at time of writing | Needs squad_1 to send "Raise the max per stock to 12%" |
| MAIL-06 | PENDING at time of writing | Needs squad_1 to send "Thanks" |
| MAIL-07 | PENDING at time of writing | Needs one email from any other address |
| MAIL-08 | PENDING at time of writing | Tonight's 19:00 IST report |

## Dashboards (live site, desktop and 375 px phone width)

| ID | Result | Evidence |
|---|---|---|
| UI-01 | PASS | Home shows the three roles |
| UI-02 | PASS | Overview: $100,000, 0/20 round trips, pilot week, session times, risk limits, agent status, 12/12 sources |
| UI-03 | PASS | 11 decisions listed; ORCL opens with source link, thesis, entry/exit plan and score breakdown |
| UI-04 | PASS | News feed loads with skip reasons |
| UI-05 | PASS | 12 sources with trust scores, last success and last error |
| UI-06 | PASS | Config v5 and history v1–v5 |
| UI-07 | PASS | Health tiles, $0.00 cost, both emails with Gmail ids, events |
| UI-08 | PASS | 60 cases, filters and row details |
| UI-09 | PASS | Owner: $100,000, 0/20, sources, recent news |
| UI-10 | PASS | Family: "Demo allocation: real family weights were not supplied", 1/14 = $7,142.90 |
| UI-11 | PASS | Screen figures equal the database and Alpaca |
| UI-12 | PASS | No console errors on any page. No sideways scrolling at phone width on Karthik, Owner and Family |

## Load (20 users, 600 requests, 200 s, read-only)

| ID | Result | Evidence |
|---|---|---|
| LOAD-01 | PASS, slow | API: 2 of 358 requests timed out at 30 s (0.6%). Median: /health 0.4 s, /access 0.2 s, news 1.1 s, family 1.7 s, **overview 4.4 s, owner 4.2 s** |
| LOAD-02 | PASS | Website pages: 0 errors, median 0.05 s, max 0.3 s |
| LOAD-03 | **FIXED** | Every tick during the load ran ok (2–12 s). The cron caller gave up after 5 s and logged "timed out" (115 of 360 calls in 24 h) though the work finished; raised to 30 s |

## Report (after 19:00 IST)

| ID | Result |
|---|---|
| RPT-01 | PENDING at time of writing |
| RPT-02 | PENDING at time of writing |
| RPT-03 | PENDING at time of writing |

## Things found

1. **Fixed:** SEC excerpts over 300 characters (SRC-06).
2. **Fixed:** the cron caller's 5 s timeout made good ticks look timed out (LOAD-03).
3. **Open, not urgent:**
   - The overview and owner APIs take about 4 s with 20 people at once on Render's free plan.
   - Fine for a few viewers. Caching those two answers for 30 s would bring them under 1 s.
4. **Fixed after the run:** the dashboard API showed a personal email address (the BCC setting) and a name in configuration history. The API now hides private addresses and shows roles only; the database record is unchanged.
