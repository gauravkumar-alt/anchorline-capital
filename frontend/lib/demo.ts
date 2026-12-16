"use client";

/**
 * Demo mode: sample trades shown only in the browser so the dashboards can be seen working
 * before the agent has completed real trades.
 *
 * - Nothing here is sent to the backend, stored, counted toward the 20-trade target, emailed or reported.
 * - On by default while the live system has no completed trades; off by default once it has.
 * - The header switch overrides the default (remembered in this browser).
 * - Every page shows a banner while demo mode is on, and every sample headline starts with "Sample:".
 */
import { useSyncExternalStore } from "react";

type Pref = "on" | "off" | null;
const KEY = "anchorline.demo";
const START = 100_000;

let realTrades: number | null = null;
const listeners = new Set<() => void>();
const emit = () => listeners.forEach((l) => l());

function readPref(): Pref {
  if (typeof window === "undefined") return null;
  const v = window.localStorage.getItem(KEY);
  return v === "on" || v === "off" ? v : null;
}

export function setDemoPref(p: Pref) {
  if (p) window.localStorage.setItem(KEY, p);
  else window.localStorage.removeItem(KEY);
  emit();
}

export function reportRealTrades(n: number | null) {
  if (n === null || n === realTrades) return;
  realTrades = n;
  emit();
}

function snapshot() {
  const pref = readPref();
  const active = pref === "on" || (pref === null && (realTrades ?? 0) === 0);
  return `${pref ?? "auto"}|${active ? 1 : 0}|${realTrades ?? ""}`;
}

export function useDemo() {
  const s = useSyncExternalStore((l) => { listeners.add(l); return () => listeners.delete(l); }, snapshot, () => "auto|0|");
  const [pref, active, rt] = s.split("|");
  return {
    active: active === "1",
    pref: pref as "on" | "off" | "auto",
    realTrades: rt === "" ? null : Number(rt),
    toggle: () => setDemoPref(active === "1" ? "off" : "on"),
  };
}

/** How many real completed trades a response shows (null if the response does not say). */
export function countRealTrades(path: string, d: any): number | null {
  if (!d) return null;
  if (path.startsWith("/api/karthik/overview")) return d.target?.completed ?? null;
  if (path.startsWith("/api/owner/summary")) return typeof d.completed_trades === "number" ? d.completed_trades : null;
  if (path.startsWith("/api/family/me")) return (d.transactions || []).filter((t: any) => t.type === "round trip (closed)").length;
  return null;
}

/* ------------------------------------------------------------------ sample data */
const SRC = "Sample source (demo)";
type T = { ticker: string; qty: number; entry: number; exit?: number; now?: number; entryAt: string; exitAt?: string;
  reason?: string; score: number; sector: string; headline: string };

const CLOSED: T[] = [
  { ticker: "NVDA", qty: 60, entry: 116.4, exit: 119.1, entryAt: "2026-12-14T15:05:00Z", exitAt: "2026-12-15T16:20:00Z", reason: "take_profit", score: 78.5, sector: "Technology", headline: "Sample: chipmaker announces multi-year data-centre supply agreement" },
  { ticker: "MSFT", qty: 18, entry: 418.2, exit: 424.9, entryAt: "2026-12-14T15:20:00Z", exitAt: "2026-12-15T19:40:00Z", reason: "take_profit", score: 74.0, sector: "Technology", headline: "Sample: software company raises cloud revenue guidance" },
  { ticker: "AAPL", qty: 24, entry: 330.1, exit: 325.6, entryAt: "2026-12-14T16:10:00Z", exitAt: "2026-12-15T15:10:00Z", reason: "stop_loss", score: 69.0, sector: "Technology", headline: "Sample: phone maker files 8-K on new product partnership" },
  { ticker: "JPM", qty: 25, entry: 310.0, exit: 314.8, entryAt: "2026-12-14T17:00:00Z", exitAt: "2026-12-15T20:30:00Z", reason: "deadline", score: 71.5, sector: "Financials", headline: "Sample: bank announces larger buyback after stress-test result" },
  { ticker: "LLY", qty: 8, entry: 905.0, exit: 921.3, entryAt: "2026-12-14T15:40:00Z", exitAt: "2026-12-15T18:05:00Z", reason: "take_profit", score: 80.0, sector: "Health Care", headline: "Sample: drugmaker reports positive late-stage trial results" },
  { ticker: "ORCL", qty: 30, entry: 228.5, exit: 224.1, entryAt: "2026-12-14T18:30:00Z", exitAt: "2026-12-15T17:15:00Z", reason: "thesis_invalidated", score: 66.5, sector: "Technology", headline: "Sample: database company beats earnings, guidance mixed" },
];
const OPEN: T[] = [
  { ticker: "AMD", qty: 40, entry: 168.2, now: 171.05, entryAt: "2026-12-15T15:30:00Z", score: 73.0, sector: "Technology", headline: "Sample: chip designer wins hyperscaler AI accelerator order" },
  { ticker: "UNH", qty: 14, entry: 512.4, now: 509.8, entryAt: "2026-12-15T16:45:00Z", score: 67.5, sector: "Health Care", headline: "Sample: insurer reaffirms full-year outlook at investor day" },
];

const r2 = (v: number) => Math.round(v * 100) / 100;
const url = (t: string) => `https://example.com/anchorline-demo/${t.toLowerCase()}`;
const pnl = (t: T) => r2(((t.exit ?? t.now ?? t.entry) - t.entry) * t.qty);
const realized = r2(CLOSED.reduce((s, t) => s + pnl(t), 0));
const unrealized = r2(OPEN.reduce((s, t) => s + pnl(t), 0));
const marketValue = r2(OPEN.reduce((s, t) => s + (t.now ?? t.entry) * t.qty, 0));
const equity = r2(START + realized + unrealized);
const cash = r2(equity - marketValue);

function event(t: T) {
  return { id: null, headline: t.headline, url: url(t.ticker), source: SRC, category: "demo", published_at: t.entryAt,
    ingested_at: t.entryAt, ticker: t.ticker, classification: "demo", duplicate_status: "original",
    verification_status: "sample (demo)", is_stale: false };
}

const thesis = (t: T) => `SAMPLE THESIS (demo, not a real trade): ${t.headline.replace("Sample: ", "")}. The agent would buy only if the news, the quality score and every risk check agree, and sell within three trading sessions.`;

const DECISIONS = [...OPEN, ...CLOSED].map((t, i) => ({
  id: -(i + 1), uid: `demo-${t.ticker}`, created_at: t.entryAt, ticker: t.ticker, decision: "BUY", purpose: "entry",
  status: t.exit ? "closed" : "filled", quality_score: t.score, confidence: 0.7, proposed_qty: t.qty,
  proposed_notional: r2(t.qty * t.entry), limit_price: t.entry, rejection_rule: null, rejection_reason: null,
  event: event(t), thesis: thesis(t), config_version: null, demo: true,
}));

export function demoDecisionDetail(id: number) {
  const d = DECISIONS.find((x) => x.id === id);
  if (!d) return null;
  const t = [...OPEN, ...CLOSED].find((x) => x.ticker === d.ticker)!;
  return {
    ...d,
    entry_conditions: "Sample: buy at the open with a limit order if the price has not already moved more than 3%.",
    exit_conditions: "Sample: take profit at +6%, stop at −4%, or sell before the close of the third trading session.",
    invalidation_conditions: "Sample: a correction or denial of the news.",
    stop_price: r2(t.entry * 0.96), target_price: r2(t.entry * 1.06),
    // Each criterion scaled to the sample score, so the points add up to it and never exceed a maximum.
    score_breakdown: { components: Object.fromEntries(([["Source credibility", 20], ["Materiality", 20], ["Freshness", 15],
      ["Market confirmation", 25], ["Corroboration", 20]] as [string, number][]).map(([k, w]) =>
      [k, { points: r2((w * t.score) / 100), weight: w, evidence: "Sample value" }])) },
    risk_checks: [
      { rule: "Single stock ≤ 10% of equity", passed: true, mandatory: true, detail: `Sample: ${r2((t.qty * t.entry) / START * 100)}%` },
      { rule: "Enough cash, no borrowing", passed: true, mandatory: true, detail: "Sample" },
      { rule: "News catalyst documented", passed: true, mandatory: true, detail: "Sample" },
    ],
    orders: [],
  };
}

function curve(real: { t: string }[] | undefined) {
  const times = real?.length ? real.map((p) => p.t) : Array.from({ length: 48 }, (_, i) => new Date(Date.parse("2026-12-14T12:00:00Z") + i * 3600e3).toISOString());
  return times.map((t) => {
    const ms = Date.parse(t);
    let v = START;
    for (const c of CLOSED) if (Date.parse(c.exitAt!) <= ms) v += pnl(c);
    for (const o of OPEN) if (Date.parse(o.entryAt) <= ms) v += pnl(o);
    return { t, equity: r2(v), cash: r2(v - OPEN.filter((o) => Date.parse(o.entryAt) <= ms).reduce((s, o) => s + (o.now ?? o.entry) * o.qty, 0)) };
  });
}

function positions() {
  return OPEN.map((t, i) => ({
    id: -(i + 1), ticker: t.ticker, status: "open", qty: t.qty, entry_price: t.entry, current_price: t.now,
    market_value: r2(t.qty * (t.now ?? t.entry)), unrealized_pl: pnl(t), opened_at: t.entryAt,
    opened_session: "2026-12-15", exit_deadline_session: "2026-12-18", exit_deadline_at: "2026-12-18T20:40:00Z",
    exit_deadline_ist: "19 Dec 2026 02:10 IST", stop_price: r2(t.entry * 0.96), target_price: r2(t.entry * 1.06),
    decision_id: DECISIONS.find((d) => d.ticker === t.ticker)!.id, news_headline: t.headline, news_url: url(t.ticker),
    news_source: SRC, sector: t.sector, exposure_pct: r2((t.qty * (t.now ?? t.entry)) / equity * 100), demo: true,
  }));
}

function completed() {
  return CLOSED.map((t, i) => ({
    id: -(i + 1), ticker: t.ticker, qty: t.qty, entry_price: t.entry, exit_price: t.exit, entry_at: t.entryAt, exit_at: t.exitAt,
    realized_pnl: pnl(t), return_pct: r2(((t.exit! - t.entry) / t.entry) * 100), holding_sessions: 1, exit_reason: t.reason,
    decision_id: DECISIONS.find((d) => d.ticker === t.ticker)!.id, quality_score: t.score, thesis: thesis(t),
    news_headline: t.headline, news_url: url(t.ticker), news_source: SRC, demo: true,
  })).sort((a, b) => (a.exit_at! < b.exit_at! ? 1 : -1));
}

const account = (real: any) => ({ ...(real || {}), source: "demo", connected: false, as_of: new Date().toISOString(),
  equity, cash, buying_power: cash, long_market_value: marketValue, last_equity: START, positions: OPEN.length });

/** Replace the trading figures in a response with the sample set. Everything else (news, sources, health) stays real. */
export function applyDemo(path: string, d: any): any {
  if (!d) return d;
  const pos = positions(), done = completed(), exposure = r2(marketValue / equity * 100);
  if (path.startsWith("/api/karthik/overview")) {
    return { ...d, demo: true, account: account(d.account),
      pnl: { realized, unrealized, total_return_pct: r2((equity / START - 1) * 100) },
      equity_curve: curve(d.equity_curve), positions: pos, completed_trades: done,
      target: { ...d.target, completed: done.length },
      decisions: [...DECISIONS, ...(d.decisions || [])],
      risk: { ...d.risk, exposure_pct: exposure, open_positions: pos.length, daily_pl_pct: r2(unrealized / START * 100),
        per_ticker: pos.map((p) => ({ ticker: p.ticker, pct: p.exposure_pct })) } };
  }
  if (path.startsWith("/api/owner/summary")) {
    const ranked = [...done].sort((a, b) => a.return_pct - b.return_pct);
    const wins = done.filter((c) => c.realized_pnl > 0).length;
    return { ...d, demo: true, account: account(d.account), total_return_pct: r2((equity / START - 1) * 100),
      completed_trades: done.length, open_positions: pos.length,
      open_positions_list: pos.map((p) => ({ ticker: p.ticker, unrealized_pl: p.unrealized_pl, deadline: p.exit_deadline_ist })),
      best: ranked[ranked.length - 1], worst: ranked[0], win_rate: { rate: wins / done.length * 100, wins, n: done.length },
      risk: { ...d.risk, exposure_pct: exposure }, equity_curve: curve(d.equity_curve) };
  }
  if (path.startsWith("/api/family/me") && d.allocation) {
    const share = (d.allocation.pct || 0) / 100;
    const txns = [
      ...done.map((c) => ({ date: c.exit_at, ticker: c.ticker, type: "round trip (closed)", family_qty: r2(c.qty * share * 1e2) / 1e2,
        entry_price: c.entry_price, exit_price: c.exit_price, family_pnl: r2(c.realized_pnl * share), demo: true })),
      ...pos.map((p) => ({ date: p.opened_at, ticker: p.ticker, type: "open position", family_qty: r2(p.qty * share * 1e2) / 1e2,
        entry_price: p.entry_price, exit_price: null, family_pnl: r2(p.unrealized_pl * share), demo: true })),
    ].sort((a, b) => ((a.date || "") < (b.date || "") ? 1 : -1));
    return { ...d, demo: true, data_source: "demo", as_of: new Date().toISOString(), value: r2(equity * share),
      realized_pnl: r2(realized * share), unrealized_pnl: r2(unrealized * share), exposure_pct: exposure, transactions: txns,
      chart: curve(d.chart?.map((p: any) => ({ t: p.t }))).map((p) => ({ t: p.t, value: r2(p.equity * share) })) };
  }
  return d;
}
