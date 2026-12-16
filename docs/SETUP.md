# Setup and deployment: the steps only you can do

Everything below needs your own accounts or credentials. The code is ready. Do the steps in order. Total time is about 60–90 minutes, and everything is free tier.

> **Timing.** US sessions open at 09:30 New York time (20:00 IST in winter). Finish at least steps 1–8 before an open for the agent to trade in it. The daily report goes out 60 minutes before each open.

Never paste a secret into GitHub, a chat or a document. Secrets go only into the Render, Vercel, Supabase and GitHub *Secrets* screens.

---

## 1. Alpaca paper account (≈5 min)
1. Sign up at https://app.alpaca.markets/signup. A paper account is created automatically.
2. Top-left account switcher → select **Paper Trading**. The URL should show `/paper`.
3. Paper dashboard → **Reset account** → set the balance to **100000**. This gives the required $100,000 start.
4. Right-hand panel **API Keys** → *Generate New Keys*. Copy the **Key ID** (starts with `PK`) and the **Secret**. If a key starts with `AK`, it is a live key. The code refuses live keys.
5. Keep these for step 7 (`ALPACA_API_KEY_ID`, `ALPACA_API_SECRET_KEY`).

## 2. Gemini API key (≈3 min)
1. https://aistudio.google.com/apikey → *Create API key* (free tier, no billing).
2. In AI Studio → *Usage & limits*, note the **requests per day** for your Flash model. If it is lower than 21, set `gemini_daily_call_budget` to (RPD − 3) later by email or SQL. The default is 18.
3. Keep the key for step 7 (`GEMINI_API_KEY`). The model defaults to `gemini-3.5-flash-lite`, with `gemini-3.1-flash-lite` as fallback. If AI Studio lists different model names, set `GEMINI_MODEL` and `GEMINI_FALLBACK_MODEL`.

## 3. FRED key and SEC contact (≈3 min)
1. https://fred.stlouisfed.org/docs/api/api_key.html → request a free key (`FRED_API_KEY`).
2. Optional: a BLS v2 key at https://data.bls.gov/registrationEngine/ (`BLS_API_KEY`). Without it, BLS allows 25 queries a day, which is enough.
3. `SEC_USER_AGENT` must contain a real contact email, as SEC fair-access rules require. Example: `AnchorlineCapital research yourname@yourdomain`.

## 4. Supabase database and scheduler (≈10 min)
1. https://supabase.com → New project (Free). Choose a strong DB password and a region close to your Render region (`render.yaml` uses Frankfurt, so pick an EU region such as eu-west-1).
2. **SQL Editor** → paste and run `backend/migrations/001_schema.sql`, then `backend/migrations/003_email_replies.sql`. This creates 26 tables with row-level security on, plus the email BCC and thread columns.
3. **Project Settings → Database → Connection string → Session pooler** (IPv4; Render cannot reach the IPv6-only direct host). Copy the URI and insert your password. This is `DATABASE_URL`.
4. Leave `002_scheduler.sql` for step 8, after Render gives you a URL.

## 5. Gmail: sending and receiving (≈7 min, after step 7)
Email runs through a Gmail account using a small Google Apps Script relay, [gmail-relay/Code.gs](../gmail-relay/Code.gs). It talks to the backend over HTTPS, because free Render blocks the normal mail ports (SMTP). Nothing to pay for, no domain, no app password.

1. **Pick the Gmail account** that will send reports and receive instructions. A new dedicated one (e.g. an "anchorline desk" Gmail) is best, because the script runs inside it. The script only reads emails **from `squad_1@pg27.mesaschool.co`**.
2. Signed in to that Gmail, open https://script.google.com → **New project**. Rename it "Anchorline relay".
3. Delete the sample code, paste the whole of `gmail-relay/Code.gs`, and save.
4. ⚙ **Project Settings** → **Script properties** → **Add script property**, twice:
   - `RELAY_URL` = `https://<your-render-app>.onrender.com`
   - `RELAY_SECRET` = the `MAIL_RELAY_SECRET` value from `backend/.env` (the same value you put in Render)
5. Back in the **Editor**, pick `install` in the function dropdown → **Run** → *Review permissions* → choose the account → *Advanced* → *Go to Anchorline relay (unsafe)* → **Allow**. Google shows "unsafe" for any personal script that is not published; it is your own code.
6. The log should say *Installed: relay runs every 5 minutes.* **Triggers** (clock icon) now shows `relay`, time-based.
7. Karthik's instruction address is now this Gmail address. Instructions must be sent **directly from squad_1** to it. Forwarded emails, or the same address without Gmail's DKIM/DMARC pass, are ignored.

Limits: a free Gmail account can send to 100 recipients a day from Apps Script; the system sends a handful. Replies and acks arrive within about 5 minutes.

*Alternative:* `EMAIL_PROVIDER=resend` keeps the original Resend path (needs a verified domain to send to squad_1; see `RESEND_*` in `.env.example`).

## 6. GitHub repository (≈5 min)
On your machine, with the GitHub CLI installed:
```bash
gh auth login
```
```bash
cd <this project folder> && git init && git add . && git commit -m "Anchorline autonomous paper-trading system"
```
```bash
gh repo create anchorline-capital --private --source . --push
```
Check that `git ls-files` shows no `.env` file. `.gitignore` already excludes secrets.

## 7. Render backend (≈10 min)
1. https://render.com → New → **Blueprint** → pick the repo. Render reads `render.yaml`.
2. Fill every `sync: false` variable from steps 1–4 and `backend/.env` (`MAIL_RELAY_SECRET` from there). Also set:
   - `CRON_SECRET`: a long random string. Generate one with `python3 -c "import secrets;print(secrets.token_urlsafe(32))"`.
   - `CORS_ORIGINS`: your Vercel URL from step 9 (update it after step 9). Optionally `CORS_ORIGIN_REGEX` to allow Vercel preview addresses too.
   - `ALERT_RECIPIENT`: the email that receives critical alerts.
3. Deploy. Open `https://<app>.onrender.com/health`. It should return `{"status":"ok","database":true,...}`. In the logs, look for `Alpaca paper account verified at startup`.
4. Sign-in is **off** (`REQUIRE_LOGIN=false`): the dashboard opens on a page where you pick Investment Head, Family or Owner. Only if you set `REQUIRE_LOGIN=true` do you need users. Then, in Render → Shell (or locally with `DATABASE_URL` set), create them; the password is prompted, minimum 12 characters:
```bash
python -m anchorline.cli seed-family
```
```bash
python -m anchorline.cli create-user karthik investment_head "Karthik"
```
```bash
python -m anchorline.cli create-user family family_rep "Family Representative" --family-id 1
```
```bash
python -m anchorline.cli create-user anand owner "Mr Anand"
```
5. Now do step 5 (Gmail relay), using this Render URL.

## 8. Turn on the autonomous scheduler (≈5 min)
1. Supabase → SQL Editor → open `backend/migrations/002_scheduler.sql`, replace `REPLACE_WITH_CRON_SECRET` and `REPLACE_WITH_RENDER_APP`, then run it. This calls `/internal/tick` every minute and keeps both Render and Supabase awake.
2. Optional backup trigger: copy `docs/github-workflows/tick.yml` (and `ci.yml` for automatic tests) into `.github/workflows/` and push. This needs a GitHub token with the `workflow` scope. Then GitHub → repo → Settings → Secrets and variables → Actions → add `TICK_URL` = `https://<app>.onrender.com/internal/tick` and `CRON_SECRET`. pg_cron alone is enough; the backup only helps if pg_cron stops.
3. Verify with `select * from cron.job_run_details order by start_time desc limit 5;` (status `succeeded`). The Karthik dashboard → Operations should show *Scheduler: Running*.

## 9. Vercel frontend (≈5 min)
1. https://vercel.com → Add New → Project → import the repo → **Root Directory: `frontend`**.
2. Environment variable `NEXT_PUBLIC_API_URL` = `https://<app>.onrender.com` (Production and Preview). Deploy. With Root Directory `frontend`, every push to `main` redeploys the site automatically.
3. Put the Vercel URL into Render's `CORS_ORIGINS` and redeploy Render.
4. Open the Vercel URL and open each of the three views.

## 10. Acceptance checks on the live system
| Check | How |
|---|---|
| Paper connectivity | Karthik → Operations: *Alpaca paper: Connected*; equity ≈ $100,000 |
| News ingestion | News intelligence tab fills within ~5 min |
| Gemini | After 20:00 IST, News tab shows analyses; Operations shows Gemini usage |
| Inbound email | From `squad_1@pg27.mesaschool.co`, send to the relay's Gmail address: *"Reduce the maximum number of simultaneous positions to three."* → Configuration tab shows a new version; a confirmation reply arrives in the same thread |
| Rejection | Send *"Increase single-stock exposure to 15%"* → rejected, rejection email |
| Daily report | Arrives ~19:00 IST; Operations → Email deliveries shows status *sent* with a Gmail message id, and the email is in that Gmail's Sent folder |
| Trading | During the session: Trades & decisions shows BUY/NO_TRADE decisions with risk checks; orders appear in the Alpaca paper dashboard |

If the inbound email is rejected as *unauthorised*, open Configuration & email → the row's validation. If `dmarc`/`dkim` are not `pass` there, Gmail did not authenticate the school's mail. Report this rather than weakening the check.

## Submission form (never GitHub)
The assignment asks for paper-account credentials through its form. Generate a **separate** Alpaca paper key for evaluators if you can, and share it only there.
