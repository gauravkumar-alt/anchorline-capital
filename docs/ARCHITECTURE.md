# Anchorline Capital — Autonomous News-Driven Paper-Trading System

Architecture, audit and plan. Status of each item lives in `BUILD_STATUS.md`.

## 0. Phase 1 audit (15 Dec 2026, 11:30 IST)

| Item | Finding |
|---|---|
| Existing repository | None found on this machine. Built from scratch. |
| Existing deployment / database / credentials | None. No Alpaca, Gemini, Resend, Supabase, FRED, Render, Vercel or GitHub credentials are available to the build. GitHub CLI is not logged in. |
| Pilot state | Pilot = US sessions 14–18 Dec 2026. The 14 Dec session is over and **no trades were placed by this system on it**. Remaining sessions: 15, 16, 17, 18 Dec (opens ~20:00 IST, closes ~02:30 IST next day). Nothing will be backfilled. |
| Submission deadline | Stated as 13 Dec 2026, which is before the pilot starts and has passed. Flagged below. |

## 1. The business problem in plain language

Karthik spends two hours every evening (IST) reading filings and news before the US open and deciding what to buy or sell for 14 families. Mr Anand wants aggressive "buy what is hot" behaviour; Karthik and the committee want every decision explained, sourced, risk-controlled and reported. The system replaces the manual evening routine: it reads official and permitted news sources, asks Gemini to analyse what each event means, scores the opportunity, lets an independent rules engine approve or veto it, places paper orders on Alpaca, closes every position within three trading days, learns which sources are useful, and emails Karthik a daily report — with nobody pressing buttons. It is $100,000 of paper money only.

## 2. End-to-end workflow

```
 every tick (1 min, driven by Supabase pg_cron → POST /internal/tick; GitHub Actions every 5 min as backup)
   │
   ├─ ingest      SEC EDGAR · Company IR RSS · Federal Reserve RSS · FRED · BLS (+ CNBC RSS, press-release wires)
   │              → normalise → URL/hash dedupe → cluster same underlying event → stale reject → ticker map
   ├─ prefilter   deterministic: watchlist ticker? material form/category? fresh? not restricted?
   ├─ analyse     Gemini (structured JSON, schema-validated, budgeted) → 25-field analysis
   ├─ market      Alpaca IEX snapshot + daily bars → price, change, volume, rel. volume, volatility, trend
   ├─ score       100-point quality score, every component explained; missing evidence scores 0
   ├─ decide      BUY / SELL / HOLD / NO TRADE + thesis, entry/exit/invalidation, size proposal
   ├─ risk        independent deterministic engine re-reads live account → APPROVE or REJECT (logged)
   ├─ execute     idempotent client_order_id → Alpaca paper → poll status → fills from broker only
   ├─ monitor     stop-loss / take-profit / invalidation / deadline = 3rd subsequent session close
   ├─ reconcile   broker account·orders·positions vs DB; mismatch ⇒ trading halt + alert
   ├─ learn       on each closed trade: per-source Bayesian update across separate dimensions
   ├─ email-in    Resend webhook (Svix-verified) → fetch → SPF/DKIM/DMARC + sender check → Gemini parse
   │              → deterministic validator → versioned config → ack/reject email
   └─ report      once per session, before the open: daily report via Resend (delivery id recorded)
```

## 3. System architecture

```
                ┌────────────────────────── Vercel (Hobby, free) ──────────────────────────┐
 Evaluators ──► │ Next.js + React + Tailwind + Recharts                                    │
                │  /login  /karthik  /family  /owner   (data only from backend API)        │
                └──────────────────────────────┬───────────────────────────────────────────┘
                                               │ HTTPS, bearer token (role in signed token)
                ┌──────────────────────────────▼─── Render (free web service) ─────────────┐
 Resend ──────► │ FastAPI  /webhooks/resend (Svix verify)   /api/* (role-checked)          │
 (inbound)      │          /internal/tick (CRON_SECRET)     /health                        │
                │ engines: news · gemini · scoring · decision · risk · execution · monitor │
                │          reconcile · learning · email-commands · reports · costs         │
                └──────┬──────────────┬──────────────┬──────────────┬──────────────────────┘
                       │              │              │              │
             Supabase Postgres   Alpaca PAPER   Gemini API      Resend API
             (state, audit,      (orders, data, (analysis)      (send + receive)
              pg_cron ticker)     calendar)
                       ▲
 GitHub Actions cron ──┘ (backup tick + keep-alive, every 5 min)
```

Why this shape: Render free services sleep after 15 min without traffic and lose local disk, so nothing is held in memory or on disk; all state is in Postgres and every job is a short idempotent step triggered by an external tick. A 1-minute pg_cron HTTP call both drives the jobs and keeps the service awake (one service running 24×7 for December = 744 h, inside the 750 free instance-hours). GitHub Actions is a second, independent trigger in case pg_cron or Render misses.

## 4. Database structure (Postgres; `backend/migrations/001_schema.sql`)

All 23 required tables plus `market_calendar` and `job_locks`. Timestamps are `timestamptz` UTC. Key constraints:

| Table | Purpose / key constraints |
|---|---|
| users | role ∈ {investment_head, family_rep, owner}; family_id for family reps; pbkdf2 password hash |
| families / family_allocations | demo family flagged `is_demo`; allocation pct, effective dates |
| news_sources | name, category, base credibility, current credibility, availability status |
| news_events | UNIQUE(content_hash), UNIQUE(source_id, external_id); url, headline, published/event/ingested ts, ticker, classification, dedupe status, cluster_id, verification status, stale flag |
| news_event_relationships | (event_a, event_b, relation ∈ duplicate/corroborates/contradicts) |
| news_analysis | 25 analysis fields as JSON + model, tokens, schema_valid flag |
| market_snapshots | ticker, price, change, volume, rel. volume, volatility, trend, data timestamp |
| trade_decisions | UNIQUE(event_cluster, ticker, side) — one decision per underlying event; thesis, score breakdown, risk result, status |
| orders | UNIQUE(client_order_id); broker id, status, filled qty, avg price |
| fills | UNIQUE(broker_fill_id) from Alpaca account activities |
| positions | opened session, entry, qty, catalyst decision, stop, target, exit deadline, status |
| completed_trades | entry fill + exit fill, realised P&L, holding sessions; only created from broker fills |
| source_performance / learning_logs | per-source Beta posteriors per dimension, versioned with reason and evidence |
| portfolio_snapshots | equity, cash, buying power, exposure — from broker |
| email_reports | kind, recipient, resend id, status (`sent` only when Resend returns an id) |
| incoming_emails | UNIQUE(resend_email_id); raw metadata, auth results, classification, interpretation, validation, outcome |
| configuration / configuration_history | versioned key/value config; each version has effective_from, source email, diff |
| system_events | severity, component, message, context |
| operating_costs | service, metric, quantity, estimated vs actual charge |
| scheduler_runs | UNIQUE(job, slot) — a job slot can only run once; started/finished/status/error |
| job_locks | lease lock (holder, expires_at) to stop overlapping ticks |
| market_calendar | trading sessions from Alpaca `/v2/calendar` |

Row-level security is enabled on every table with no policies for `anon`/`authenticated`, so Supabase's public REST API exposes nothing; only the backend (direct Postgres connection with the service password) reads data, and role checks happen in FastAPI.

## 5. Free news ingestion (five primary sources)

| Source | Endpoint | Notes |
|---|---|---|
| SEC EDGAR | `data.sec.gov/submissions/CIK##########.json` per watchlist company; ticker→CIK via `sec.gov/files/company_tickers.json` | Free, no key. Fair access: ≤10 req/s, **must** send a `User-Agent` with a contact email (`SEC_USER_AGENT`). We stay well under 1 req/s. Forms 8-K, 10-Q, 10-K, 6-K, SC 13D. |
| Company IR | Per-ticker RSS/Atom URLs stored in config (`ir_feeds`) — editable, not hardcoded | Many IR sites expose RSS; unreachable feeds are marked unavailable rather than scraped. |
| Federal Reserve | `federalreserve.gov/feeds/press_all.xml`, `press_monetary.xml`, `speeches.xml` | Macro events; mapped to sector ETFs only if a rule says so (default: informational, no trade). |
| FRED | `api.stlouisfed.org/fred/series/observations` (free key) for DFF, DGS10, DGS2, T10Y2Y, CPIAUCSL, UNRATE | Treated as context. An event is only emitted when a **new observation date** appears, and macro events are informational by default. |
| BLS | `api.bls.gov/publicAPI/v2/timeseries/data/` (CPI CUUR0000SA0, payrolls CES0000000001, unemployment LNS14000000, PPI WPUFD4) | v2 with free key: 500 queries/day; v1 without key: 25/day. Release events only when a new period appears. |
| Supplementary | CNBC public RSS (configurable list) | Headline + link + short excerpt only; lower base credibility. Reuters has no free public RSS → not used. |
| Active set (owner, 16 Dec, config v3) | SEC EDGAR, Federal Reserve, BLS, Company IR (AAPL/NVDA/MSFT), Business Wire, PR Newswire Earnings / M&A / Health, CNBC Earnings | FRED is switched off (`disabled_sources: [fred]`) until its free key is set. CNBC Business and PR Newswire Contracts stay implemented but off. Dashboards and reports list only active sources. |
| Press releases (added 16 Dec) | Business Wire home RSS; PR Newswire Earnings, Mergers & Acquisitions, Contracts, Health RSS | Companies' own announcements. Base credibility 0.75 (below company IR 0.85, above media 0.60). Ticker only from an explicit "(NYSE/NASDAQ: X)" tag, never guessed. English originals only (Business Wire translations dropped so they cannot fake corroboration). GlobeNewswire refuses automated access (HTTP 403) → not used. |

Dedupe: (1) exact `content_hash` of canonical URL; (2) same ticker + headline token Jaccard ≥ 0.6 within 48 h ⇒ same cluster; SEC filing and IR release about the same ticker on the same day ⇒ `corroborates`. A cluster yields at most one trade decision. Stale: published > `max_news_age_hours` (default 18 h) ago is stored but never traded.

## 6. Gemini's responsibilities

Gemini (REST `generateContent`, `responseMimeType=application/json` + `responseSchema`, model from `GEMINI_MODEL`) does: event interpretation and classification, entity/ticker confirmation, materiality, expected impact, evidence for/against, contradiction notes, priced-in assessment, bull/bear case, thesis, entry/exit/invalidation text; email-instruction interpretation; the narrative paragraph of the daily report.

Gemini never: sizes orders, submits orders, changes config directly, or overrides the risk engine. Every response is validated with Pydantic; invalid JSON is retried once then treated as `NO TRADE`. Free-tier daily quota is small and uncertain (reported between ~20 and ~250 requests/day for Flash models), so: deterministic prefilter first, one call per event *cluster*, results cached by cluster, daily call budget (`gemini_daily_call_budget`, default 18) tracked in `operating_costs`, 429 ⇒ back off until next tick. If Gemini is unavailable, the decision is `NO TRADE` with reason "analysis unavailable" — the system never trades without analysis.

## 7. Alpaca execution and risk control

- Base URL is fixed in code to `https://paper-api.alpaca.markets`. Startup and every tick call `/v2/account`; trading is blocked unless the URL host is `paper-api.alpaca.markets`, the account status is `ACTIVE`, and `trading_blocked` is false. Any other URL in env ⇒ process refuses to trade (fail closed).
- Strategy: long-only, market-hours only, `day` limit orders at `ask × (1 + slippage_bps)`; exits are market orders (`day`) to guarantee closure.
- Idempotency: `client_order_id = "al-" + sha256(decision_id + side + attempt)[:24]`; DB UNIQUE constraint; before submitting, look up the id at Alpaca (`/v2/orders:by_client_order_id`) to recover from timeouts.
- Risk engine (deterministic, reads live account, positions **and open orders** every time):
  - Immutable: single-stock exposure (existing + pending + proposed) ≤ 10% of equity; notional ≤ cash − cash buffer; paper verified; account state fresh; market open per `/v2/clock`; market data ≤ `max_quote_age_seconds` old; no duplicate decision/cluster; no open position in the same ticker; deadline exit cannot be disabled.
  - Configurable (conservative defaults): max total exposure 60%, max position 8%, max positions 5, max trades/day 8, max daily loss 2% (halt), max loss/trade 1% (sets stop distance and size), max sector exposure 25%, min quality score 65, restricted tickers, emergency halt.
- Every rejection is written to `trade_decisions` with rule, values and proposed order.
- Reconciliation each tick: broker positions vs DB open positions; broker open orders vs DB; mismatch ⇒ `trading_halted_reason` set, alert email, exits still allowed.

Exit deadline: the position's opening session is S0; deadline = market close of S3 (third subsequent session) from Alpaca's calendar; the system submits the exit at `deadline_session open + exit_buffer` and retries until filled; if the pilot ends sooner, `pilot_end_flatten` closes everything on the last pilot session.

## 8. Email architecture

**Change (15 Dec, at the user's request): Gmail replaces Resend as the default transport.** The brief names Resend; the user chose Gmail. Resend remains available with `EMAIL_PROVIDER=resend`.

Gmail path (`clients/gmail_relay.py`, `gmail-relay/Code.gs`):
- Free Render web services block outbound SMTP (25/465/587), so the backend cannot use smtp.gmail.com. A Google Apps Script relay runs inside the Gmail account on a 5-minute trigger and uses HTTPS only.
- **Outbound**: emails are queued in `email_reports` (`queued`). The relay claims them via `GET /internal/mail/outbox` (status `sending`, never handed out twice), sends each from Gmail and posts the Gmail message id to `/internal/mail/result`. Only then is the row `sent`. A failure is `failed` (a failed daily report frees its slot so the next tick re-queues it). A claim with no result after 15 minutes becomes `unknown` and is never resent automatically (a resend could duplicate).
- **Inbound**: the relay forwards raw messages **from squad_1 only** to `POST /internal/mail/inbound`. The backend reads the **first** `Authentication-Results` header, accepted only if Gmail (`mx.google.com`) wrote it, and requires `dmarc=pass` or an aligned `dkim=pass`. A sender cannot forge this: Gmail prepends its own header above anything in the message.
- All relay endpoints require `X-Relay-Secret` (constant-time compare). Limits: Apps Script on a free account sends to 100 recipients/day; 288 runs/day sits well inside the 90 min/day trigger runtime.

Resend path (optional):
- **Outbound**: `POST https://api.resend.com/emails` from `RESEND_FROM` (needs a verified domain for sending to arbitrary recipients; Resend's `onboarding@resend.dev` sender can only send to the account owner's own address). Delivery is recorded as `sent` only with a returned Resend id.
- **Inbound**: Resend gives every account a receiving domain `<id>.resend.app`; Karthik writes to e.g. `config@<id>.resend.app`. No custom domain needed for receiving. Webhook event `email.received` → `POST /webhooks/resend`.
- Verification: Svix signature (`svix-id`, `svix-timestamp`, `svix-signature`, HMAC-SHA256 over `id.timestamp.body` with the `whsec_` secret), 5-minute timestamp tolerance, constant-time compare.
- Sender authentication: webhook only carries metadata, so we `GET /emails/receiving/{id}` and require `from` == `squad_1@pg27.mesaschool.co` **and** `authentication.dmarc == pass` (or `dkim == pass` with aligned domain if DMARC is absent). Otherwise rejected and logged; unauthorised senders get no reply (avoid backscatter).
- Classification: forwarded (`Fwd:`/quoted forward headers), replies-only chatter and unrelated mail are recorded as `not_an_instruction`. Gemini converts real instructions into a `ConfigChangeRequest` list; the deterministic validator checks key whitelist, type, bounds and immutable constraints; all-or-nothing atomic apply with a new config version; ack or rejection email lists each change.
- Free tier: 100 emails/day and 3,000/month, counting **both sent and received**. Expected usage ≈ 1 report + a few acks + alerts per day.

## 9. Dashboards (one Next.js app, backend-enforced roles)

**Change (15 Dec, the owner's choice): sign-in is switched off by default.** With `REQUIRE_LOGIN=false` anyone with the dashboard link can open all three views; the backend serves each view to a transient, unsaved user with that view's role. Setting `REQUIRE_LOGIN=true` restores password sign-in and per-role enforcement unchanged. Scheduler and email relay endpoints keep their own secrets in both modes. Nothing in the dashboards can place orders or change configuration.

| Role | Route | Backend endpoint scope |
|---|---|---|
| Karthik (investment_head) | `/karthik` | everything: KPIs, equity curve, positions, trades with thesis + source URL + score breakdown, news feed, analyses, rejected decisions, risk utilisation, source credibility + learning log, config history, costs, health, 20-trade target progress |
| Family representative (family_rep) | `/family` | only `/api/family/me`: that family's allocation, proportional value, P&L shares, exposure, its pro-rata transaction history, chart, period. Demo allocation is labelled "Demo allocation — no real family weights supplied". |
| Mr Anand (owner) | `/owner` | `/api/owner/summary`: value, return, cash, completed trades, open positions, best/worst, win rate with n, source summary, recent major news, risk status, cost, activity |

Tokens are HMAC-signed, carry role and family id; each endpoint declares the allowed roles; a family rep cannot pass another family id.

## 10. Automation and recovery

- `/internal/tick` acquires a DB lease lock, then runs each due job. Each job run writes `scheduler_runs` with a slot key (e.g. `daily_report:2026-12-16`) under a UNIQUE constraint, so a duplicate trigger cannot repeat a once-per-day job.
- Cadence: ingest every 5 min (pre-market and session), analysis while budget remains, decisions/execution only when `/v2/clock` says open, monitor+exits every tick during session, reconcile every tick, report once per session date at ≥ open − 90 min, learning after each close, health every tick.
- Recovery: no in-memory state; restart re-reads DB and broker. Orders in `submitted`/`unknown` are resolved via client_order_id lookup. Failures of a source/Gemini/Resend are logged to `system_events`; critical ones (paper check fail, reconciliation mismatch, exit failure) send an alert email, rate-limited.

## 11. Free-tier verification (checked 15 Dec 2026; re-check before relying)

| Service | Free allowance used | Limits / risks |
|---|---|---|
| Alpaca paper | Free paper account, free IEX real-time data feed | IEX is a single venue (~2–3% of volume) → relative volume is approximate; SIP needs paid plan. 200 API calls/min. |
| Gemini API | Free tier via AI Studio key | Daily request quota per project is small and has been cut repeatedly (third-party reports: ~20–250 RPD for Flash). Free-tier inputs may be used by Google to improve products. Budget enforced in code. |
| Resend | Free: 100 emails/day, 3,000/month **including inbound**; inbound available on all plans; free `*.resend.app` receiving domain | Sending to non-owner recipients requires a verified sending domain (DNS access). |
| Supabase | Free Postgres (500 MB), pg_cron + pg_net | Free projects pause after ~7 days of low activity — the 1-min cron writes to the DB, so it will not idle. pg_net does not retry failed calls (GitHub Actions backup covers this). |
| Render | Free web service, 750 instance-hours/month | Sleeps after 15 min with no inbound traffic (~1 min cold start); ephemeral disk. Kept awake by the 1-min tick. |
| Vercel | Hobby (free) | Hobby is for non-commercial use; fine for this academic pilot. |
| GitHub Actions | Free for public repositories | Scheduled workflows run at most every 5 min and can be delayed under load → backup only. |
| SEC / Fed / FRED / BLS | Free | SEC needs User-Agent with contact; FRED needs free key; BLS v2 key: 500 queries/day. |

Actual cost expected: **$0.00**. The cost tracker records Gemini tokens/calls, emails sent/received, ticks, DB size, with `actual_charge_usd = 0` unless a service reports a charge.

## 12. Requirement-to-test matrix

See `docs/ACCEPTANCE_TESTS.md` (generated from the pytest run, PASS / FAIL / NOT TESTED).

## 13. Roadmap (remaining pilot: sessions of 15–18 Dec)

1. Today (15 Dec, before 20:00 IST): code complete + tests (done in this build), then **you** create accounts and set env vars (section 14), deploy, run `/internal/tick` manually once, confirm paper account and first report.
2. 15 Dec session onward: system runs autonomously. Positions opened on 15 Dec have deadline 18 Dec close; anything opened 16–18 Dec is force-closed on 18 Dec by `pilot_end_flatten` so the pilot ends flat.
3. 20 completed trades in 4 sessions is unlikely with conservative quality gates and a ~20-call/day Gemini quota. The target is tracked honestly and never forces a trade.

## 14. Credentials and external setup you must do

See `docs/SETUP.md` for click-by-click steps. Summary:

1. Alpaca paper account → paper API key + secret (and reset paper balance to $100,000).
2. Google AI Studio → Gemini API key; note the model's free RPD shown in AI Studio.
3. Resend account → API key; Receiving tab → copy your `<id>.resend.app` domain; add webhook (`email.received`) to `https://<render-app>/webhooks/resend`, copy signing secret; verify a sending domain if Karthik's address is not your Resend login email.
4. Supabase project → connection string (pooler, port 6543 or 5432) → run migration SQL → enable pg_cron + pg_net → create the tick job.
5. FRED API key; BLS v2 key (optional); a contact email for the SEC User-Agent.
6. GitHub account → create the repo and push; add `TICK_URL` + `CRON_SECRET` as Actions secrets.
7. Render → new Web Service from the repo (`backend/`), env vars from `.env.example`.
8. Vercel → import `frontend/`, set `NEXT_PUBLIC_API_URL`.
9. Set dashboard passwords for the three users (`python -m anchorline.cli create-user`).

## 15. Contradictions and missing information

1. **Deadline before pilot**: submission deadline 13 Dec precedes the 14–18 Dec pilot. Assumed the evaluation happens after 18 Dec using the live system; 14 Dec session is missed and will be reported as such.
2. **Mr Anand's "buy whatever is attracting attention" vs explainable, risk-controlled trading**: the committee requirements win; attention alone never creates a trade.
3. **20 round trips vs quality and quotas**: 4 remaining sessions, long-only, ≤8 trades/day, and Gemini free quota of maybe ~20 analyses/day make 20 completed trades unlikely. Tracked honestly.
4. **"Close within three subsequent trading days" vs pilot end 18 Dec**: positions opened 16–18 Dec would legally run past the pilot; the system flattens on the last pilot session so final results are realised.
5. **Inbound email**: instructions are trusted only with Gmail's DMARC or aligned DKIM pass for the school domain. If the school's mail is not signed, valid instructions will be rejected. Check one real email after setup.
6. **Email provider**: the brief specifies Resend; at the user's request Gmail (via an Apps Script relay) is the default. Resend needed a verified domain to deliver to squad_1; Gmail does not.
7. **Family allocations** not supplied → demo allocation (1/14 equal weight, labelled demo).
8. **Real market data entitlements**: free IEX feed only.
9. **"Credentials shared via the prescribed submission form"** — form not provided; nothing is written to the repo.
