# Anchorline Capital: autonomous news-driven paper trading

Reads official and permitted news, analyses it with Google Gemini, scores each opportunity, has an independent deterministic risk engine approve or veto it, trades on **Alpaca Paper Trading only**, closes every position within three US trading sessions, learns which sources are useful, takes configuration changes by authenticated email, and reports daily. Nobody needs to press a button.

> Paper money only. The code refuses live Alpaca endpoints and live keys, and stops trading if paper mode cannot be verified.

| Doc | What |
|---|---|
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | Architecture, schema, sources, Gemini role, risk design, email design, dashboards, recovery, free-tier verification, contradictions |
| [docs/SETUP.md](docs/SETUP.md) | Step-by-step credentials and deployment (Alpaca, Gemini, Supabase, Gmail relay, GitHub, Render, Vercel) |
| [docs/ACCEPTANCE_TESTS.md](docs/ACCEPTANCE_TESTS.md) | PASS / FAIL / NOT TESTED report |
| [docs/test-records/](docs/test-records/) | Live end-to-end test plan and results (16 Dec 2026) |
| [BUILD_STATUS.md](BUILD_STATUS.md) | Status, known issues, final compliance matrix |

## Layout
```
gmail-relay/  Google Apps Script that sends and receives the system's email from a Gmail account
backend/   FastAPI + SQLAlchemy (anchorline/), tests/, migrations/ (Postgres schema, pg_cron scheduler)
frontend/  Next.js 14 + React + Tailwind + Recharts: /karthik, /family, /owner, /login
render.yaml  Render deployment (Blueprint)
docs/github-workflows/  optional CI and backup-scheduler workflows (copy into .github/workflows/ to enable)
```

## Local development
```bash
cd backend && python3 -m venv .venv && . .venv/bin/activate && pip install -r requirements-dev.txt
```
```bash
python -m pytest -q
```
```bash
export AUTH_SECRET=$(python3 -c "import secrets;print(secrets.token_hex(32))") && python -m anchorline.cli init-db && python -m anchorline.cli seed-family && python -m anchorline.cli create-user karthik investment_head "Karthik"
```
```bash
uvicorn anchorline.main:app --reload
```
```bash
cd frontend && npm install && NEXT_PUBLIC_API_URL=http://localhost:8000 npm run dev
```
Without Alpaca or Gemini keys the system still ingests real news and serves dashboards with explicit "not connected" states. It never trades without verified paper mode and a validated analysis.

## How a trade happens
1. `POST /internal/tick` (every minute from Supabase pg_cron) takes a DB lease lock.
2. Ingest → dedupe/cluster → deterministic prefilter → liquidity screen → **Gemini** structured analysis (budgeted).
3. Score (100 points, each component explained) → decision (long-only) → **risk engine** reads the live Alpaca account, positions and open orders and runs 20+ checks.
4. Idempotent limit order (`client_order_id`) → broker-confirmed fills → position with a stop, a target and a calendar-based deadline.
5. Monitor: stop / target / thesis invalidation / mandatory deadline / pilot end → market exit → completed trade → learning update.
6. Before each open: daily report via Gmail (Apps Script relay in `gmail-relay/`). Recorded as sent only when the relay returns a Gmail message id.
