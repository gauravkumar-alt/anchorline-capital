# BUILD_STATUS: Anchorline Capital autonomous paper-trading system

_Last updated: 15 Dec 2026, IST (before the 15 Dec US session)._

## Summary
- **Code: complete.** Backend (FastAPI), frontend (Next.js), schema, scheduler and CI are written and tested locally.
- **Tests:** 94 automated tests, **94 PASS**. Live on 15 Dec: Alpaca paper verified, Gemini analysis working, Supabase schema created, a full cycle ran against the real services. Live news ingestion was verified against the real sources. See `docs/ACCEPTANCE_TESTS.md`.
- **Deployment: NOT DEPLOYED.** It is blocked on your credentials and accounts (`docs/SETUP.md`).
- **Trades: 0 completed.** Nothing has been placed. The 14 Dec session was missed, and no activity has been or will be backfilled.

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
| News sources (owner's choice, 16 Dec, config v4, 12 active): SEC EDGAR, Federal Reserve, BLS, FRED, Company IR (AAPL, NVDA, MSFT), Business Wire, PR Newswire Earnings / M&A / Health, CNBC Earnings. CNBC Business and PR Newswire Contracts stay in code, switched off | `news/sources.py`, `config_store.py` |
| Ingestion, URL canonicalisation, dedupe, clustering/corroboration, stale rejection, ticker mapping | `news/ingest.py` |
| Prefilter + 25-field Gemini analysis with link/ticker validation | `analysis.py` |
| Market confirmation (price, change, rel. volume, volatility, trend) | `market.py` |
| 100-point explained quality score | `scoring.py` |
| Decision engine (long-only; SELL = exit flag, never short) | `decision.py` |
| Independent risk engine (20+ checks, live broker reads) | `risk.py` |
| Execution: idempotent orders, timeouts, partial fills, cancels, fills, positions, exits, reconciliation | `execution.py` |
| Source learning (7 dimensions, Beta posteriors, min sample 3, bounded step) | `learning.py` |
| Email command engine (sender + DMARC/DKIM, Gemini parse, fallback parser, atomic apply, ack/reject) | `email_commands.py` |
| Daily report with mandatory quiet-day text | `reports.py` |
| Autonomous tick: lock, slots, all 14 jobs | `pipeline.py` |
| Role-checked API, webhook, tick endpoint | `main.py`, `auth.py`, `views.py` |
| Admin CLI | `cli.py` |
| Dashboards: Karthik (6 tabs + decision drawer), Family, Owner | `frontend/app/*` |
| Scheduler: pg_cron every minute + GitHub Actions backup every 5 min | `migrations/002_scheduler.sql`, `.github/workflows/tick.yml` |
| CI (pytest + Next build) | `.github/workflows/ci.yml` |

## Pending (needs you): see `docs/SETUP.md`
1. Alpaca paper keys · 2. Gemini key · 3. FRED key + SEC contact · 4. Supabase project · 5. Gmail account + Apps Script relay install · 6. GitHub repo push · 7. Render deploy · 8. pg_cron + Actions secrets · 9. Vercel deploy · 10. live acceptance checks.

## Known issues and limitations
- **Gemini free quota** is small (reported ~20–250 requests/day). It limits analyses to roughly 15 events/day. Liquidity screening and watchlist priority are applied *before* any Gemini call.
- **IEX data feed** (free) is a single venue (~2–3% of US volume), so volume and relative volume are partial. **Fixed 16 Dec:** the liquidity screen compared IEX-only volume against a whole-market threshold (1M shares), which blocked nearly every stock outside the largest caps (89 of 241 items on 15 Dec, e.g. Apple showed 1.4M vs ~50M real). The threshold is now scaled by IEX's share (1M × 0.025 = 25,000 IEX shares); the skip reason shows both numbers. `test_liquidity_threshold_scales_for_iex_only_volume`.
- **Render free** sleeps after 15 min idle. It is kept awake by the 1-minute pg_cron tick (744 h of 750 free hours in December). The first request after a sleep takes ~1 min.
- **Dashboard sign-in switched off** at the owner's request (15 Dec). The brief asks for backend-enforced role access; with `REQUIRE_LOGIN=false` anyone with the link can view all three dashboards (read-only). `REQUIRE_LOGIN=true` restores it.
- **Email provider changed to Gmail** at the user's request (the brief names Resend). Free Render blocks SMTP, so a Google Apps Script relay in the Gmail account sends and receives over HTTPS. Delivery is confirmed only by a Gmail message id.
- **Inbound authentication** relies on Gmail's DMARC/DKIM results for the school domain. This is unverified until a real email is sent.
- **IR feeds**: only AAPL, NVDA and MSFT feeds are verified to work. Amazon, Meta, Netflix and Broadcom feeds failed (404/403) and were not added. More can be added by email instruction (`ir_feeds`).
- **News sources** chosen by the owner (16 Dec, config v4): see compliance row 4.
- **Email questions (16 Dec):** squad_1 can ask questions by email; Gemini answers in the same Gmail thread using only facts from the database (trades, decisions, positions, account snapshot, settings), and says when the records do not show the answer. Nothing is traded or changed by a question. Setting-change replies are also threaded now. Every other genuine squad_1 email (thanks, chit-chat, forwarded messages) gets a fixed-text acknowledgement in its thread that says nothing was traded or changed and how to ask or instruct. Emails from anyone else, or failing DKIM/DMARC, still get no reply.
- **Owner BCC (16 Dec):** every email to squad_1 is blind-copied to the owner (`squad_email_bcc`, stored in the database, not in code). A BCC is recorded as delivered only when the relay confirms it (`bcc_confirmed`). Requires relay script version 2 (`gmail-relay/Code.gs`).
- **20-trade target** is unlikely in 4 remaining sessions under conservative gates and quota. It is tracked honestly.
- FastAPI `on_event` deprecation warning (harmless).

## Test results
`backend/tests`: 105 passed (news 14, AI 10, trading 29, learning 5, email 19, Gmail relay 11, dashboards and access 5, recovery/scheduling/reporting 7). Full list: `docs/ACCEPTANCE_TESTS.md`.

## Deployment status (verified live 15–16 Dec)
| Part | Status |
|---|---|
| Backend (Render, Frankfurt) | Live: `https://anchorline-api.onrender.com`, `/health` reports `alpaca_paper_only` |
| Frontend (Vercel, team MESA-AI CLASS) | Live: `https://anchorline-capital-six.vercel.app` (note: `anchorline-capital.vercel.app` is an unrelated project) |
| Database (Supabase, eu-west-1) | Live: 26 tables, RLS on all |
| Scheduler (Supabase pg_cron) | Active since 15 Dec 18:03 IST: tick every minute, secret in Vault; 720 runs on 15–16 Dec, 0 errors |
| Gmail relay (Apps Script) | Active since 15 Dec 18:17 IST; first daily report sent 19:04 IST with Gmail message id |
| GitHub | Private repo `gauravkumar-alt/anchorline-capital`. Workflow files kept in `docs/github-workflows/` (the Mac's token lacks `workflow` scope) |

---|---|
| Backend (Render) | Not deployed: config ready (`render.yaml`) |
| Frontend (Vercel) | Not deployed: production build passes |
| Database (Supabase) | Not created: migration SQL ready |
| Scheduler | Not active: SQL + workflow ready |
| GitHub | Not pushed: `gh` not logged in |

---

# Final compliance matrix

Status key: **Built+tested** = implemented and covered by automated tests · **Built, live-unverified** = implemented, needs credentials to prove live · **Blocked** = external action required · **Not met (yet)**.

| # | Requirement | Status | Evidence |
|---|---|---|---|
| 2.1 | $100k paper, Alpaca paper only, fail closed | Built+tested (live-unverified) | `test_live_endpoint_refused`, `test_live_key_refused`, `test_missing_credentials_fail_closed` |
| 2.2 | Pilot 14–18 Dec, calendar/DST/holidays from broker | Built+tested | `test_exit_deadline_uses_trading_calendar`, `test_calendar_handles_dst_and_early_close`, `within_pilot_window` check |
| 2.2 | No backdated activity | Met | No trades exist. 14 Dec missed and documented |
| 2.3 | Every position from a news event, thesis, URL | Built+tested | `news_catalyst_documented` mandatory check; end-to-end test asserts URL in thesis |
| 2.3 | Close within 3 subsequent sessions | Built+tested | `test_mandatory_deadline_exit_is_submitted` |
| 2.3 | ≤10% per stock incl. pending | Built+tested | `test_single_stock_exposure_above_10pct_rejected`, `test_existing_holding_plus_pending_counts_toward_cap` |
| 2.3 | Never run out of cash | Built+tested | `test_insufficient_cash_rejected`; cash buffer; no margin |
| 2.3 | No duplicate orders | Built+tested | `test_duplicate_event_produces_single_decision`, `test_duplicate_submission_is_idempotent` |
| 2.3 | 20 completed round trips | Not met (yet) | 0. Depends on deployment and the market. Never forced |
| 2.4 | Full autonomy, restart recovery | Built+tested (live-unverified) | `test_valid_buy_then_take_profit_exit_end_to_end`, `test_restart_recovers_pending_email_and_state`, lock tests |
| 2.5 / 12 | Email instructions: verified webhook, sender auth, Gemini → schema → validator, history, ack/reject | Built+tested (live-unverified) | 19 email tests |
| 2.6 / 13 | Daily report incl. quiet-day statement, honest delivery | Built+tested (live-unverified) | `test_quiet_day_report_sent_once`, `test_report_not_marked_sent_when_resend_fails` |
| 3 | Gemini, FastAPI, Next.js, Tailwind, Supabase, Alpaca, Resend, Recharts, GitHub | Built, with one deviation | Gmail (Apps Script relay) is the default email transport at the user's request; Resend kept as an option |
| 3.5 | Free tiers verified + cost tracking | Built | `docs/ARCHITECTURE.md` §11; `operating_costs` table; Operations tab |
| 4 | Five primary sources + supplementary | Built+tested; **all 5 primary types live-verified 16 Dec** | SEC, Company IR, Federal Reserve, BLS and FRED all fetching live (FRED first data 16 Dec 14:34 IST: unemployment, CPI, Treasury yields). Supplementary: Business Wire, PR Newswire ×3, CNBC Earnings. Source changes recorded as config v2–v4 |
| 4.3–4.4 | Event fields, dedupe, stale, attribution, corroboration | Built+tested | `test_duplicate_detection_and_corroboration`, `test_stale_news_rejected_and_attributed` |
| 5 | 25-field analysis, no invented info, contradictions | Built+tested | schema + `test_unsupported_ticker_claim_forces_no_trade`, link stripping, contradiction test |
| 5.2 | Market confirmation | Built+tested | `market.py`, score component |
| 6 | 100-point explained, configurable, versioned score | Built+tested | `test_missing_evidence_scores_zero`; weights editable by validated email |
| 7 | Decision engine fields, long-only | Built+tested | `trade_decisions` table; SELL tests |
| 8 | Independent risk engine, rejection records | Built+tested | risk tests; rejections stored with rule + values |
| 9 | Idempotent execution, partial/timeout/reject, reconciliation halt | Built+tested | 5 execution tests + `test_reconciliation_mismatch_halts_entries` |
| 10 | Monitoring, stops, exits, never falsely closed | Built+tested | `test_exit_blocked_when_market_closed_is_not_reported_closed` |
| 11 | Learning: separate dimensions, min sample, no punishing for market moves | Built+tested | 5 learning tests |
| 14 | Three dashboards, backend-enforced roles, family isolation | Built+tested; **sign-in off by owner's choice** | role enforcement works with `REQUIRE_LOGIN=true` (5 access tests); open mode tested separately and browser-checked |
| 15 | 23 tables, FKs, constraints, UTC, RLS | Built | `001_schema.sql` (26 tables) |
| 16 | Scheduler: calendar, dedupe, crash resume, logging, alerts | Built+tested (live-unverified) | lock/slot tests; pg_cron + Actions |
| 17 | Secrets via env, `.env.example`, `.gitignore`, webhook sigs, RBAC | Built+tested | token forgery test, Svix tests, secret scrubber |
| 18 | Professional UI with real data / explicit unavailable states | Built, browser-checked | local screenshots |
| 19 | Acceptance report PASS/FAIL/NOT TESTED | Done | `docs/ACCEPTANCE_TESTS.md` |
| 20 | Public URL, GitHub URL, live orders, emails | Blocked | `docs/SETUP.md` steps 1–10 |
