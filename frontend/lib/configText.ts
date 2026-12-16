// Plain-language labels and change summaries for the configuration tab. Display only: values are never altered.

type Fmt = (v: any) => string;
const pct: Fmt = (v) => (v === null || v === undefined ? "—" : `${v}%`);
const num: Fmt = (v) => (v === null || v === undefined ? "—" : String(v));
const yesNo: Fmt = (v) => (v ? "Yes" : "No");
const list: Fmt = (v) => (Array.isArray(v) && v.length ? v.join(", ") : "None");

export const SETTINGS: { key: string; label: string; fmt: Fmt; group: string }[] = [
  { key: "emergency_halt", label: "Emergency stop", fmt: (v) => (v ? "ON: trading paused" : "Off"), group: "Status" },
  { key: "min_quality_score", label: "Minimum trade-quality score", fmt: (v) => `${v} / 100`, group: "When to trade" },
  { key: "min_confidence", label: "Minimum AI confidence", fmt: (v) => (typeof v === "number" ? `${Math.round(v * 100)}%` : num(v)), group: "When to trade" },
  { key: "max_news_age_hours", label: "Ignore news older than", fmt: (v) => `${v} hours`, group: "When to trade" },
  { key: "trade_universe", label: "Stocks considered", fmt: (v) => (v === "watchlist_plus_liquid" ? "Watchlist + liquid US stocks" : v === "watchlist" ? "Watchlist only" : num(v)), group: "When to trade" },
  { key: "restricted_tickers", label: "Stocks never traded", fmt: list, group: "When to trade" },
  { key: "enable_macro_trading", label: "Trade on economic news", fmt: yesNo, group: "When to trade" },
  { key: "max_position_pct", label: "Max per stock", fmt: (v) => `${v}% of equity`, group: "Risk limits" },
  { key: "max_total_exposure_pct", label: "Max invested in total", fmt: (v) => `${v}% of equity`, group: "Risk limits" },
  { key: "max_sector_exposure_pct", label: "Max in one sector", fmt: (v) => `${v}% of equity`, group: "Risk limits" },
  { key: "max_simultaneous_positions", label: "Max open positions", fmt: num, group: "Risk limits" },
  { key: "max_trades_per_day", label: "Max new trades per day", fmt: num, group: "Risk limits" },
  { key: "max_daily_loss_pct", label: "Pause trading after a daily loss of", fmt: pct, group: "Risk limits" },
  { key: "max_loss_per_trade_pct", label: "Max loss per trade", fmt: (v) => `${v}% of equity`, group: "Risk limits" },
  { key: "cash_buffer_pct", label: "Cash always kept aside", fmt: pct, group: "Risk limits" },
  { key: "default_stop_pct", label: "Stop-loss", fmt: (v) => `${v}% below entry`, group: "Exits" },
  { key: "default_target_pct", label: "Take-profit", fmt: (v) => `${v}% above entry`, group: "Exits" },
  { key: "gemini_daily_call_budget", label: "AI calls per day", fmt: num, group: "Running costs" },
  { key: "report_recipient", label: "Daily report goes to", fmt: (v) => (v ? String(v) : "Squad inbox (default)"), group: "Email" },
  { key: "squad_email_bcc", label: "Owner copy (BCC, addresses hidden)", fmt: (v) => (typeof v === "string" ? v.replace(" (hidden)", "") : num(v)), group: "Email" },
];

const EXTRA_LABELS: Record<string, string> = {
  disabled_sources: "Switched-off news sources", ir_feeds: "Company news feeds", press_release_feeds: "Press-release feeds",
  supplementary_feeds: "Media feeds", watchlist: "Watchlist", score_weights: "Score weights", sectors: "Sector map",
  min_price: "Minimum share price", min_avg_volume: "Minimum average volume", slippage_bps: "Allowed slippage",
  max_quote_age_seconds: "Maximum price age", entry_cutoff_minutes_before_close: "No new trades this close to the close",
  exit_buffer_minutes: "Sell this long before the close", report_lead_minutes: "Report sent this long before the open",
  report_include_rejected: "Report lists rejected trades", pilot_end_flatten: "Sell everything when the pilot ends",
};

const SOURCE_NAMES: Record<string, string> = {
  fred: "FRED", bls: "BLS", sec_edgar: "SEC EDGAR", fed: "Federal Reserve", cnbc_business: "CNBC Business", cnbc_earnings: "CNBC Earnings",
};

export function labelFor(key: string): string {
  return SETTINGS.find((s) => s.key === key)?.label || EXTRA_LABELS[key] || key.replace(/_/g, " ");
}

function fmtValue(key: string, v: any): string {
  const s = SETTINGS.find((x) => x.key === key);
  if (s) return s.fmt(v);
  if (Array.isArray(v) && v.every((x) => typeof x !== "object")) return list(v);
  if (typeof v === "boolean") return yesNo(v);
  return typeof v === "object" ? "…" : String(v);
}

const nameOf = (x: any) => (typeof x === "object" && x ? x.name || x.key : SOURCE_NAMES[x] || String(x));
const keyOf = (x: any) => (typeof x === "object" && x ? x.key || x.name : String(x));

/** One short sentence per changed setting, e.g. "Max per stock: 10% of equity → 8% of equity". */
export function summarizeChange(key: string, change: any): string {
  if (!change || typeof change !== "object" || !("new" in change)) {
    return key === "initial" ? "Starting settings (conservative defaults)" : `${labelFor(key)} set`;
  }
  const { old, new: nu } = change;
  if (key === "disabled_sources" && Array.isArray(old) && Array.isArray(nu)) {
    const on = old.filter((x) => !nu.includes(x)).map(nameOf), off = nu.filter((x) => !old.includes(x)).map(nameOf);
    const parts = [on.length && `Switched on ${on.join(", ")}`, off.length && `Switched off ${off.join(", ")}`].filter(Boolean);
    return parts.length ? parts.join("; ") : "Switched-off news sources unchanged";
  }
  const isColl = (v: any) => v && typeof v === "object";
  if (isColl(old) || isColl(nu)) {
    const items = (v: any): Map<string, string> => {
      const m = new Map<string, string>();
      if (Array.isArray(v)) v.forEach((x) => m.set(keyOf(x), nameOf(x)));
      else if (v && typeof v === "object") Object.keys(v).forEach((k) => m.set(k, k));
      return m;
    };
    const a = items(old), b = items(nu);
    const added = Array.from(b.keys()).filter((k) => !a.has(k)).map((k) => b.get(k)!);
    const removed = Array.from(a.keys()).filter((k) => !b.has(k)).map((k) => a.get(k)!);
    const parts = [added.length && `added ${added.join(", ")}`, removed.length && `removed ${removed.join(", ")}`].filter(Boolean);
    return `${labelFor(key)}: ${parts.length ? parts.join("; ") : "details updated"}`;
  }
  return `${labelFor(key)}: ${fmtValue(key, old)} → ${fmtValue(key, nu)}`;
}
