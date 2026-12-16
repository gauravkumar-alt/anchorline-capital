# BUILD_STATUS: Anchorline Capital autonomous paper-trading system

_Last updated: 16 Dec 2026, IST._

## Summary
- **Code: complete.** Backend (FastAPI), frontend (Next.js), schema and scheduler are built and tested.
- **Tests:** 107 automated tests, **107 PASS**. A live end-to-end test of the deployed system ran on 16 Dec (`docs/test-records/`). See `docs/ACCEPTANCE_TESTS.md`.
- **Deployment: live.** Backend on Render, dashboards on Vercel, database and scheduler on Supabase, email through a Gmail relay (details below).
- **Trades:** counted only from broker-confirmed fills; see the Karthik dashboard for the live count. The 14 Dec session was before the system went live, and nothing has been or will be backfilled.

## Completed components
| Component | Location |
|---|---|
| Settings, immutable constraints (paper URL, 10% cap, 3-session exit, $100k, authorised sender) | `backend/anchorline/settings.py` |
| 26-table schema (23 required + `market_calendar`, `job_locks`, `system_state`), RLS on | `backend/anchorline/models.py`, `backend/migrations/001_schema.sql` |
| Versioned config + deterministic validator | `config_store.py` |
| Alpaca paper client (fails closed on live URL / AK key / inactive account) | `clients/alpaca.py` |
| Gemini client (JSON schema, retries, budget, token tracking) | `clients/gemini.py` |
| Gmail transport via Apps Script relay (default; works on free Render) | `clients/gmail_relay.py`, `gmail-relay/Code.gs`, `/internal/mail/*` |
| Resend client + Svix webhook verification (optional alternative) | `clients/resend.py` |
| News sources (12 active): SEC EDGAR, Federal Reserve, BLS, FRED, Company IR (AAPL, NVDA, MSFT), Business Wire, PR Newswire Earnings / M&A / Health, CNBC Earnings | `news/sources.py`, `config_store.py` |
| Ingestion, URL canonicalisation, dedupe, clustering/corroboration, stale rejection, ticker mapping | `news/ingest.py` |
| Prefilter + 25-field Gemini analysis with link/ticker validation | `analysis.py` |
| Market confirmation (price, change, rel. volume, volatility, trend) | `market.py` |
| 100-point explained quality score | `scoring.py` |
| Decision engine (long-only; SELL = exit flag, never short) | `decision.py` |
| Independent risk engine (20+ checks, live broker reads) | `risk.py` |
| Execution: idempotent orders, timeouts, partial fills, cancels, fills, positions, exits, reconciliation | `execution.py` |
| Source learning (7 dimensions, Beta posteriors, min sample 3, bounded step) | `learning.py` |
| Email command engine (sender + DMARC/DKIM, Gemini parse, fallback parser, atomic apply, threaded ack/reject, answers to questions from records) | `email_commands.py` |
| Daily report with mandatory quiet-day text | `reports.py` |
| Autonomous tick: lock, slots, every scheduled job | `pipeline.py` |
| Role-checked API, webhook, tick endpoint | `main.py`, `auth.py`, `views.py` |
| Admin CLI | `cli.py` |
| Dashboards: Karthik (7 tabs incl. Tests + decision drawer), Family, Owner | `frontend/app/*` |
| Scheduler: pg_cron every minute (optional GitHub Actions backup) | `migrations/002_scheduler.sql`, `docs/github-workflows/tick.yml` |
| CI workflow (pytest + Next build), optional | `docs/github-workflows/ci.yml` |

## Known issues and limitations
- **Gemini free quota** is small (reported ~20–250 requests/day). It limits analyses to roughly 15 events/day. Liquidity screening and watchlist priority are applied *before* any Gemini call.
- **IEX data feed** (free) is a single venue (~2–3% of US volume), so volume and relative volume are partial. The liquidity screen therefore scales its whole-market threshold by IEX's share (1M × 0.025 = 25,000 IEX shares); the skip reason shows both numbers. `test_liquidity_threshold_scales_for_iex_only_volume`.
- **Render free** sleeps after 15 min idle. It is kept awake by the 1-minute pg_cron tick (744 h of 750 free hours in December). The first request after a sleep takes ~1 min.
- **Dashboard sign-in is off** (`REQUIRE_LOGIN=false`). The brief asks for backend-enforced role access; with `REQUIRE_LOGIN=false` anyone with the link can view all three dashboards (read-only). `REQUIRE_LOGIN=true` restores it.
- **Email provider is Gmail** (the brief names Resend, which needs a verified domain to reach the authorised sender). Free Render blocks SMTP, so a Google Apps Script relay in the Gmail account sends and receives over HTTPS. Delivery is confirmed only by a Gmail message id.
- **Inbound authentication** relies on Gmail's DMARC/DKIM results for the school domain.
- **IR feeds**: only AAPL, NVDA and MSFT feeds are verified to work. Amazon, Meta, Netflix and Broadcom feeds failed (404/403) and were not added. More can be added by email instruction (`ir_feeds`).
- **Email questions:** squad_1 can ask questions by email; Gemini answers in the same Gmail thread using only facts from the database (trades, decisions, positions, account snapshot, settings), and says when the records do not show the answer. Nothing is traded or changed by a question. Setting-change replies are threaded too. Every other genuine squad_1 email (thanks, chit-chat, forwarded messages) gets a fixed-text acknowledgement in its thread that says nothing was traded or changed and how to ask or instruct. Emails from anyone else, or failing DKIM/DMARC, still get no reply.
- **Owner BCC:** every email to squad_1 can be blind-copied to configured addresses (`squad_email_bcc`, stored in the database, never in code, and hidden from the dashboards). A BCC is recorded as delivered only when the relay confirms it (`bcc_confirmed`). Requires relay script version 2 (`gmail-relay/Code.gs`).
- **20-trade target** is unlikely in 4 live sessions under conservative gates and quota. It is tracked honestly.
- **Dashboard API speed:** with about 20 simultaneous viewers on Render's free plan, the Karthik overview and owner summary take about 4 s (load test, 16 Dec).
- FastAPI `on_event` deprecation warning (harmless).

## Test results
`backend/tests`: 107 passed (news and AI 25, trading 28, learning 5, email 19, Gmail relay 16, dashboards, access and recovery 14). Full list: `docs/ACCEPTANCE_TESTS.md`.

## Deployment status (verified live 16 Dec)
| Part | Status |
|---|---|
| Backend (Render, Frankfurt) | Live: `https://anchorline-api.onrender.com`, `/health` reports `alpaca_paper_only` |
| Frontend (Vercel) | Live: `https://anchorline-capital-six.vercel.app`, redeployed automatically on every push to `main` (Root Directory `frontend`); (`anchorline-capital.vercel.app` belongs to an unrelated project) |
| Database (Supabase, eu-west-1) | Live: 26 tables, RLS on all |
| Scheduler (Supabase pg_cron) | Active since 15 Dec: tick every minute, secret in Vault, all ticks ok in the 16 Dec live test |
| Gmail relay (Apps Script) | Active since 15 Dec; daily reports and replies sent with Gmail message ids; BCC confirmed 16 Dec |
| GitHub | Private repository. Optional workflow files are in `docs/github-workflows/` |

---

# Final compliance matrix

Status key: **Built+tested** = implemented and covered by automated tests · **Built, live-unverified** = implemented, needs credentials to prove live · **Blocked** = external action required · **Not met (yet)**.

| # | Requirement | Status | Evidence |
|---|---|---|---|
| 2.1 | $100k paper, Alpaca paper only, fail closed | Built+tested, live-verified | `test_live_endpoint_refused`, `test_live_key_refused`, `test_missing_credentials_fail_closed` |
| 2.2 | Pilot 14–18 Dec, calendar/DST/holidays from broker | Built+tested | `test_exit_deadline_uses_trading_calendar`, `test_calendar_handles_dst_and_early_close`, `within_pilot_window` check |
| 2.2 | No backdated activity | Met | Nothing backfilled; 14 Dec documented as before go-live |
| 2.3 | Every position from a news event, thesis, URL | Built+tested | `news_catalyst_documented` mandatory check; end-to-end test asserts URL in thesis |
| 2.3 | Close within 3 subsequent sessions | Built+tested | `test_mandatory_deadline_exit_is_submitted` |
| 2.3 | ≤10% per stock incl. pending | Built+tested | `test_single_stock_exposure_above_10pct_rejected`, `test_existing_holding_plus_pending_counts_toward_cap` |
| 2.3 | Never run out of cash | Built+tested | `test_insufficient_cash_rejected`; cash buffer; no margin |
| 2.3 | No duplicate orders | Built+tested | `test_duplicate_event_produces_single_decision`, `test_duplicate_submission_is_idempotent` |
| 2.3 | 20 completed round trips | Not met (yet) | Tracked live on the dashboards; never forced |
| 2.4 | Full autonomy, restart recovery | Built+tested, live-verified (pg_cron) | `test_valid_buy_then_take_profit_exit_end_to_end`, `test_restart_recovers_pending_email_and_state`, lock tests |
| 2.5 / 12 | Email instructions: sender auth, Gemini → schema → validator, history, threaded ack/reject | Built+tested | 19 email tests + 16 Gmail relay tests |
| 2.6 / 13 | Daily report incl. quiet-day statement, honest delivery | Built+tested, live-verified | `test_quiet_day_report_sent_once`, `test_report_not_marked_sent_when_send_fails`; reports sent with Gmail ids |
| 3 | Gemini, FastAPI, Next.js, Tailwind, Supabase, Alpaca, Resend, Recharts, GitHub | Built, with one deviation | Gmail (Apps Script relay) is the default email transport; Resend kept as an option |
| 3.5 | Free tiers verified + cost tracking | Built | `docs/ARCHITECTURE.md` §11; `operating_costs` table; Operations tab |
| 4 | Five primary sources + supplementary | Built+tested, live-verified | SEC, Company IR, Federal Reserve, BLS and FRED fetching live. Supplementary: Business Wire, PR Newswire ×3, CNBC Earnings. Source changes are recorded as configuration versions |
| 4.3–4.4 | Event fields, dedupe, stale, attribution, corroboration | Built+tested | `test_duplicate_detection_and_corroboration`, `test_stale_news_rejected_and_attributed` |
| 5 | 25-field analysis, no invented info, contradictions | Built+tested | schema + `test_unsupported_ticker_claim_forces_no_trade`, link stripping, contradiction test |
| 5.2 | Market confirmation | Built+tested | `market.py`, score component |
| 6 | 100-point explained, configurable, versioned score | Built+tested | `test_missing_evidence_scores_zero`; weights editable by validated email |
| 7 | Decision engine fields, long-only | Built+tested | `trade_decisions` table; SELL tests |
| 8 | Independent risk engine, rejection records | Built+tested | risk tests; rejections stored with rule + values |
| 9 | Idempotent execution, partial/timeout/reject, reconciliation halt | Built+tested | 5 execution tests + `test_reconciliation_mismatch_halts_entries` |
| 10 | Monitoring, stops, exits, never falsely closed | Built+tested | `test_exit_blocked_when_market_closed_is_not_reported_closed` |
| 11 | Learning: separate dimensions, min sample, no punishing for market moves | Built+tested | 5 learning tests |
| 14 | Three dashboards, backend-enforced roles, family isolation | Built+tested; **sign-in off** (`REQUIRE_LOGIN=false`) | role enforcement works with `REQUIRE_LOGIN=true` (5 access tests); open mode tested separately and browser-checked |
| 15 | 23 tables, FKs, constraints, UTC, RLS | Built | `001_schema.sql` (26 tables) |
| 16 | Scheduler: calendar, dedupe, crash resume, logging, alerts | Built+tested, live-verified | lock/slot tests; pg_cron |
| 17 | Secrets via env, `.env.example`, `.gitignore`, webhook sigs, RBAC | Built+tested | token forgery test, Svix tests, secret scrubber |
| 18 | Professional UI with real data / explicit unavailable states | Built, browser-checked | live site checked at desktop and phone width, 16 Dec |
| 19 | Acceptance report PASS/FAIL/NOT TESTED | Done | `docs/ACCEPTANCE_TESTS.md` |
| 20 | Public URL, GitHub URL, live orders, emails | Done (orders only when news qualifies) | Deployment status table above |
