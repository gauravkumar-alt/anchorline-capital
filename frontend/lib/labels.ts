// Plain-language names for internal codes shown on the dashboards. Display only: no value is changed.

const humanize = (s: string) => {
  const t = String(s).replace(/_/g, " ").trim();
  return t ? t[0].toUpperCase() + t.slice(1) : t;
};
const pick = (map: Record<string, string>) => (code: any): string =>
  code === null || code === undefined || code === "" ? "—" : map[String(code)] ?? humanize(String(code));

export const category = pick({
  central_bank: "Central bank", company_ir: "Company news", economic_data: "Economic data", media: "Media",
  press_release: "Press release", regulatory: "Regulator filing",
});

export const status = pick({
  // decisions and orders
  no_trade: "No trade", proposed: "Proposed", approved: "Approved", rejected: "Rejected by risk checks", submitted: "Order sent",
  filled: "Filled", partially_filled: "Partly filled", failed: "Failed", cancelled: "Cancelled", canceled: "Cancelled",
  expired: "Expired", new: "Waiting at broker", accepted: "Accepted by broker", pending_new: "Sent to broker",
  // positions
  opening: "Buying", open: "Open", closing: "Selling", closed: "Closed", void: "Not opened",
  // news
  pending: "Waiting for analysis", selected: "Analysed", skipped: "Filtered out", duplicate: "Duplicate",
  corroborating: "Same story, other source", corroborated: "Confirmed by 2+ sources", original: "Original",
  // jobs and email
  ok: "OK", running: "Running", sent: "Sent", applied: "Applied",
});

export const purpose = pick({ entry: "Buy", exit: "Sell" });
export const decision = pick({ BUY: "Buy", SELL: "Sell", NO_TRADE: "No trade", HOLD: "Hold" });

export const exitReason = pick({
  mandatory_holding_deadline: "3-session limit reached", deadline: "3-session limit reached", pilot_end_flatten: "Pilot ended",
  stop_loss: "Stop-loss hit", take_profit: "Take-profit hit", thesis_invalidated: "News reversed",
  "entry order rejected": "Buy order rejected", "entry order not filled": "Buy order not filled",
});

export const rule = pick({
  entry_cutoff: "Too close to the market close", account_state_fresh: "Account data up to date", asset_tradable: "Stock can be traded",
  emergency_halt_off: "Emergency stop is off", market_open: "Market is open", max_daily_loss: "Daily loss limit",
  max_position_size: "Max per stock", max_sector_exposure: "Max in one sector", max_simultaneous_positions: "Max open positions",
  max_total_exposure: "Max invested in total", max_trades_per_day: "Max new trades per day", min_confidence: "Minimum AI confidence",
  min_quality_score: "Minimum trade-quality score", min_quantity: "At least one share", news_catalyst_documented: "News catalyst documented",
  no_duplicate_order: "No duplicate order", not_restricted: "Not a banned stock", paper_mode_verified: "Paper account verified",
  quote_fresh: "Price is current", reconciliation_ok: "Broker and records match", single_stock_exposure_10pct: "No stock above 10% of equity",
  sufficient_cash: "Enough cash", within_pilot_window: "Inside the pilot dates (14–18 Dec)", broker_position_exists: "Shares held at broker",
});

const SERVICE: Record<string, string> = {
  alpaca: "Alpaca (broker)", gemini: "Gemini (AI)", gmail: "Gmail (email)", resend: "Resend (email)", supabase: "Supabase (scheduler)",
  scheduler: "Scheduler", sec_edgar: "SEC EDGAR", federal_reserve: "Federal Reserve", fred: "FRED", bls: "BLS",
  ir: "Company news feeds", cnbc_earnings: "CNBC Earnings", cnbc_business: "CNBC Business (retired)", pr_businesswire: "Business Wire",
  pr_prn_earnings: "PR Newswire: Earnings", pr_prn_mergers: "PR Newswire: M&A", pr_prn_health: "PR Newswire: Health",
  pr_prn_contracts: "PR Newswire: Contracts (retired)",
};
export const service = pick(SERVICE);
export const metric = pick({
  requests: "requests", api_calls: "API calls", ticks: "checks", pg_cron_runs: "timer runs", emails_sent: "emails sent",
  emails_received: "emails received", input_tokens: "input tokens", output_tokens: "output tokens",
});
/** "1 request", "15 requests": quantity with its unit, singular when it is one. */
export function qty(n: number, m: string, shown: string): string {
  const unit = metric(m);
  return `${shown} ${Number(n) === 1 ? unit.replace(/(\w+?)s\b/, "$1") : unit}`;
}
export const component = pick({
  alpaca: "Broker", email: "Email", email_commands: "Email instructions", execution: "Orders", gemini: "AI", market: "Market data",
  monitor: "Monitoring", news: "News", reconciliation: "Reconciliation", scheduler: "Scheduler", webhook: "Email delivery",
});
export const job = pick({
  portfolio_snapshot: "Portfolio snapshot (every 15 min)", daily_report: "Daily pre-market report", calendar: "Market calendar refresh", tick: "Agent cycle",
});
export const emailKind = pick({ daily_report: "Daily report", alert: "Alert", reply: "Reply to instruction", test: "Test" });
export const severity = pick({ info: "Info", warning: "Warning", error: "Error", critical: "Critical" });

/** Turn internal filter and error wording into a short readable sentence. */
export function reason(text: any): string {
  if (!text) return "";
  let s = String(text);
  s = s.replace(/8-K items \[([^\]]*)\] not in the material set/, (_m, items) =>
    `Filing type not market-moving (items ${items.replace(/'/g, "")})`);
  s = s.replace(/^not on watchlist and fails liquidity screen: ?/i, "Not on watchlist and too small to trade: ");
  s = s.replace(/20-day avg volume ([\d,]+) below .*$/i, "only $1 shares a day on the IEX price feed");
  s = s.replace(/price ([\d.]+) below .*$/i, "share price $$$1 too low");
  s = s.replace(/^no identifiable US-listed ticker$/i, "No US-listed company identified");
  s = s.replace(/^underlying event already analysed \(same cluster\)$/i, "Same story already analysed");
  s = s.replace(/^duplicate of an existing event$/i, "Duplicate of a story already received");
  s = s.replace(/^deferred: analysis budget for this tick used$/i, "Queued: will be analysed in a later cycle");
  s = s.replace(/^Source ([a-z_]+) failed: ?/, (_m, k) => `${SERVICE[k] || humanize(k)}: `);
  s = s.replace(/https?:\/\/\S+?: /g, "");
  s = s.replace(/\bHTTP 404\b/, "feed address not found (HTTP 404)").replace(/\bReadTimeout\b/, "timed out");
  s = s.replace(/REQUEST_NOT_PROCESSED \['(.*)'\]/, "$1");
  s = s.replace(/^([^:]+): \1: /, "$1: ");
  s = s.replace(/The key: \[redacted\] provided by the User is invalid.*$/i, "API key rejected as invalid");
  s = s.replace(/Request could not be serviced, as the daily threshold.*$/i, "daily request limit reached");
  s = s.replace(/^Snapshot failed for ([A-Z.\-]+): .*invalid symbol.*$/i, "No price for $1: not a valid stock symbol, story skipped");
  return s[0] ? s[0].toUpperCase() + s.slice(1) : s;
}
