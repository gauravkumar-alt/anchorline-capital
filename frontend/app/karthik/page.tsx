"use client";

import { useState } from "react";
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis, Cell } from "recharts";
import { SETTINGS, labelFor, summarizeChange } from "@/lib/configText";
import * as L from "@/lib/labels";
import { Badge, Card, CategoryBar, CheckRow, ConnectionNote, DarkBars, Display, Dot, Empty, EquityChart, Kpi, Meter, PALETTE, Pebbles, Ring, SERIES, Shell, StackBar, StatusGate, Table, greeting, useApi } from "@/components/ui";
import { demoDecisionDetail } from "@/lib/demo";
import { TestCases } from "@/components/TestCases";
import { api, fmtNum, fmtPct, fmtTime, fmtUsd, signClass } from "@/lib/api";

const SAMPLE_TABS: readonly string[] = ["Overview", "Trades & decisions"];
const TABS = ["Overview", "Trades & decisions", "News intelligence", "Sources & learning", "Configuration & email", "Operations", "Tests"] as const;

const statusTone = (s: string) =>
  ({ filled: "green", submitted: "blue", approved: "blue", rejected: "red", failed: "red", no_trade: "slate", not_filled: "amber" } as any)[s] || "slate";

export default function Karthik() {
  const { data, error, loading } = useApi<any>("/api/karthik/overview", "investment_head", 60_000);
  const [tab, setTab] = useState<(typeof TABS)[number]>("Overview");
  const [detail, setDetail] = useState<any>(null);
  const openDecision = async (id: number) => setDetail(id < 0 ? demoDecisionDetail(id) : await api(`/api/karthik/decisions/${id}`));

  return (
    <Shell title="Investment Head · Karthik" tabs={TABS} active={tab} onTab={setTab} sampleTab={SAMPLE_TABS.includes(tab)}>
      {tab === "Tests" ? <TestCases /> : (
      <StatusGate loading={loading} error={error}>
        {data && (
          <>
            {tab === "Overview" && <Overview d={data} onDecision={openDecision} />}
            {tab === "Trades & decisions" && <div className="mb-4 flex justify-end"><ConnectionNote account={data.account} /></div>}
            {tab === "Trades & decisions" && <Trades d={data} onDecision={openDecision} />}
            {tab === "News intelligence" && <News />}
            {tab === "Sources & learning" && <Sources d={data} />}
            {tab === "Configuration & email" && <Config d={data} />}
            {tab === "Operations" && <Ops d={data} />}
            {detail && <DecisionDrawer d={detail} onClose={() => setDetail(null)} />}
          </>
        )}
      </StatusGate>
      )}
    </Shell>
  );
}

/* ---------- helpers for the overview ---------- */
const IST = "Asia/Kolkata";
const istDate = (d: Date) => d.toLocaleDateString("en-CA", { timeZone: IST });
const etDate = (d: Date) => d.toLocaleDateString("en-CA", { timeZone: "America/New_York" });
const istClock = (d: Date) => d.toLocaleTimeString("en-GB", { timeZone: IST, hour: "2-digit", minute: "2-digit" });

/** Regular US session for the ET calendar date of `now` (the pilot week is all in EST, UTC-5). */
function sessionTimes(now: Date, cfg: any) {
  const day = etDate(now);
  const wd = new Date(`${day}T12:00:00Z`).getUTCDay();
  const open = new Date(`${day}T14:30:00Z`), close = new Date(`${day}T21:00:00Z`);
  const m = (x: number) => x * 60_000;
  return {
    day, weekend: wd === 0 || wd === 6, open, close,
    report: new Date(open.getTime() - m(cfg.report_lead_minutes ?? 60)),
    cutoff: new Date(close.getTime() - m(cfg.entry_cutoff_minutes_before_close ?? 30)),
    exits: new Date(close.getTime() - m((cfg.exit_buffer_minutes ?? 20) + 10)),
  };
}

function Overview({ d, onDecision }: { d: any; onDecision: (id: number) => void }) {
  const a = d.account, r = d.risk, h = d.health, cfg = d.config.values;
  const now = new Date();
  const s = sessionTimes(now, cfg);
  const buys = d.decisions.filter((x: any) => x.decision === "BUY").length;
  const noTrade = d.decisions.filter((x: any) => x.decision !== "BUY" && x.purpose !== "exit").length;
  const pct = d.target.target ? Math.round((d.target.completed / d.target.target) * 100) : 0;
  const legend = [
    { label: "Completed round trips", n: d.target.completed, color: PALETTE.sand },
    { label: "Open positions", n: d.positions.length, color: PALETTE.tang },
    { label: "Buy decisions", n: buys, color: PALETTE.blush },
    { label: "No-trade decisions", n: noTrade, color: PALETTE.sage },
  ];

  // pilot week strip: decisions per IST day
  const perDay: Record<string, number> = {};
  d.decisions.forEach((x: any) => { const k = istDate(new Date(x.created_at)); perDay[k] = (perDay[k] || 0) + 1; });
  const days = Array.from({ length: 7 }, (_, i) => {
    const dt = new Date(Date.UTC(2026, 11, 14 + i, 6));
    const key = dt.toISOString().slice(0, 10);
    return { key, wd: dt.toLocaleDateString("en-GB", { weekday: "short", timeZone: "UTC" }), n: dt.getUTCDate(), count: perDay[key] || 0, weekend: i >= 5 };
  });
  const maxDay = Math.max(1, ...days.map((x) => x.count));
  const today = istDate(now);

  const lastReport = h.email.last_report_at ? new Date(h.email.last_report_at) : null;
  const reportToday = lastReport && etDate(lastReport) === s.day ? h.email.last_report_status : null;

  const invested = (d.positions || []).map((p: any, i: number) => ({ label: p.ticker, value: (p.qty || 0) * (p.current_price || p.entry_price || 0), color: SERIES[(i + 1) % SERIES.length] }));
  const cash = a.cash ?? 0;
  const equity = a.equity ?? 0;

  return (
    <div className="space-y-5">
      {/* hero */}
      <Card pad={false}>
        <div className="grid items-center gap-6 px-8 py-8 md:grid-cols-[1.3fr_auto_1fr]">
          <div>
            <h1 className="text-[40px] font-bold leading-[1.05] tracking-tight text-ink-950 md:text-[46px]">{greeting("Karthik")}</h1>
            <p className="mt-3 text-[14px] text-ink-500">
              {now.toLocaleDateString("en-GB", { timeZone: IST, weekday: "short", day: "numeric", month: "short" })} ·{" "}
              {s.weekend ? "US market closed today" : now < s.open ? `Market opens ${istClock(s.open)} IST` : now < s.close ? `Market open until ${istClock(s.close)} IST` : "Session closed"} · Alpaca paper only
            </p>
            <div className="mt-4"><ConnectionNote account={a} /></div>
          </div>
          <div className="hidden md:block"><Pebbles colors={legend.map((l) => l.color)} /></div>
          <div>
            <Display>{pct}%</Display>
            <div className="mt-2 text-[14px] text-ink-500">{d.target.completed} of {d.target.target} round trips · never forced</div>
            <div className="mt-4 space-y-2">
              {legend.map((l) => <div key={l.label} className="flex items-center gap-3 text-[14px] text-ink-800"><Dot color={l.color} />{l.label}<span className="num ml-auto pr-2 font-semibold">{l.n}</span></div>)}
            </div>
          </div>
        </div>
      </Card>

      {/* pilot week */}
      <div>
        <div className="mb-3 flex items-center gap-3">
          <span className="glass rounded-full border border-white px-4 py-2 text-[13px] font-medium shadow-pill">Pilot week · 14 – 18 Dec</span>
          <span className="text-[12px] text-ink-500">Rings show how many decisions the agent made each day (IST)</span>
        </div>
        <div className="grid grid-cols-4 gap-3 sm:grid-cols-7">
          {days.map((x) => {
            const isToday = x.key === today;
            return (
              <div key={x.key} className={`flex flex-col items-center gap-2 rounded-[22px] border px-2 py-4 shadow-soft ${isToday ? "border-ink-950 bg-ink-950 text-white" : "glass border-white"} ${x.weekend && !isToday ? "opacity-60" : ""}`}>
                <span className={`text-[12px] font-medium ${isToday ? "text-white/80" : "text-ink-500"}`}>{x.wd}</span>
                <Ring value={x.count} max={maxDay} label={x.n} dark={isToday} />
                <span className={`text-[11px] ${isToday ? "text-white/70" : "text-ink-400"}`}>{x.weekend ? "closed" : `${x.count} decision${x.count === 1 ? "" : "s"}`}</span>
              </div>
            );
          })}
        </div>
      </div>

      {/* schedule · risk · coming up */}
      <div className="grid gap-5 lg:grid-cols-3">
        <Card title="Today's session" right={s.weekend ? "weekend" : `${s.day} · times in IST`}>
          {s.weekend ? <Empty>No US session today. The agent keeps reading news and resumes at the next open.</Empty> : (
            <div className="-mt-1">
              <CheckRow done={reportToday === "sent"} time={istClock(s.report)} title="Pre-market daily report"
                note={reportToday ? `status: ${reportToday}` : "not sent yet"} />
              <CheckRow done={now >= s.open} time={istClock(s.open)} title="Market opens · agent starts trading" />
              <CheckRow done={now >= s.cutoff} time={istClock(s.cutoff)} title="Last time for new entries" />
              <CheckRow done={now >= s.exits} time={istClock(s.exits)} title="Positions due today are sold" />
              <CheckRow done={now >= s.close} time={istClock(s.close)} title="Market closes · records reconciled" />
              <p className="pt-2 text-[11px] text-ink-400">Times follow Alpaca's market calendar. The report is marked sent only after Gmail confirms delivery.</p>
            </div>
          )}
        </Card>
        <Card title="Risk limits" right={r.emergency_halt ? <Badge tone="red">Emergency halt</Badge> : null}>
          <div className="-mt-1">
            <Meter label="Invested" value={r.exposure_pct} max={r.max_total_exposure_pct} />
            <Meter label="Open positions" value={r.open_positions} max={r.max_positions} unit="" />
            <Meter label="Daily loss" value={r.daily_pl_pct === null || r.daily_pl_pct === undefined ? null : Math.max(-r.daily_pl_pct, 0)} max={r.max_daily_loss_pct} />
            {r.per_ticker.map((p: any) => <Meter key={p.ticker} label={p.ticker} value={p.pct} max={r.single_stock_cap_pct} hard />)}
            <div className="pt-3">
              {r.reconciliation_halt ? <Badge tone="red">Reconciliation halt: {r.reconciliation_halt}</Badge>
                : !h.reconciliation ? <Badge tone="amber">Reconciliation not yet run</Badge>
                : h.reconciliation.ok ? <Badge tone="green">Broker and records match · {fmtTime(h.reconciliation.at)}</Badge>
                : <Badge tone="red">Reconciliation mismatch</Badge>}
            </div>
          </div>
        </Card>
        <div className="space-y-5">
          <Card title="Coming up" right="mandatory exits">
            {d.positions.length ? d.positions.map((p: any) => (
              <div key={p.ticker} className="flex items-center justify-between border-t border-ink-950/[0.06] py-2.5 text-[14px] first:border-0">
                <span className="font-semibold">{p.ticker}</span><span className="text-[13px] text-ink-500">sell by {p.exit_deadline_ist || "—"}</span>
              </div>)) : <Empty>No positions to close. Every position must be sold before its third trading day ends.</Empty>}
          </Card>
          <Card title="Agent status">
            <div className="-mt-1 space-y-2.5 text-[14px]">
              {[
                ["Scheduler", h.scheduler.stale ? "not running" : "running", !h.scheduler.stale, h.scheduler.last_tick ? fmtTime(h.scheduler.last_tick.at) : "never"],
                ["Alpaca paper", h.alpaca.ok ? "connected" : "down", h.alpaca.ok, ""],
                ["News sources", `${workingSources(d.sources)}/${d.sources.length} working`, workingSources(d.sources) === d.sources.length, ""],
                ["Gemini", h.gemini.last_issue ? "recent issue" : "ok", !h.gemini.last_issue, ""],
                ["Email (Gmail relay)", h.email.relay_last_seen ? "connected" : "not set up", !!h.email.relay_last_seen, h.email.relay_last_seen ? fmtTime(h.email.relay_last_seen.at) : ""],
              ].map(([k, v, ok, sub]: any) => (
                <div key={k} className="flex items-center gap-3"><Dot color={ok ? PALETTE.sage : PALETTE.tang} /><span className="text-ink-700">{k}</span>
                  <span className="ml-auto text-right font-medium">{v}{sub && <span className="block text-[11px] font-normal text-ink-400">{sub}</span>}</span></div>
              ))}
            </div>
          </Card>
        </div>
      </div>

      {/* money */}
      <Card pad={false}>
        <div className="grid gap-6 px-8 py-7 lg:grid-cols-[auto_1fr]">
          <div>
            <div className="text-[13px] text-ink-500">Portfolio equity</div>
            <Display>{fmtUsd(equity, 0)}</Display>
            <div className="mt-2 text-[13px] text-ink-500">Started {fmtUsd(d.starting_equity, 0)} · return <span className={signClass(d.pnl.total_return_pct)}>{fmtPct(d.pnl.total_return_pct)}</span></div>
          </div>
          <div className="space-y-4">
            <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
              <Kpi label="Cash" value={fmtUsd(cash, 0)} sub="never borrowed" />
              <Kpi label="Invested" value={fmtUsd(a.long_market_value ?? 0, 0)} />
              <Kpi label="Realised P&L" value={fmtUsd(d.pnl.realized)} tone={signClass(d.pnl.realized)} />
              <Kpi label="Unrealised P&L" value={fmtUsd(d.pnl.unrealized)} tone={signClass(d.pnl.unrealized)} />
            </div>
            <StackBar parts={[...invested, { label: "Cash", value: cash, color: PALETTE.sand }]} empty="Broker not connected." />
          </div>
        </div>
      </Card>

      <div className="grid gap-5 lg:grid-cols-3">
        <Card title="Equity curve" className="lg:col-span-2"><EquityChart points={d.equity_curve} /></Card>
        <Card title="Where the money is">
          <div className="-mt-1">
            {invested.map((p: any) => <CategoryBar key={p.label} label={p.label} value={fmtUsd(p.value, 0)} pct={equity ? (p.value / equity) * 100 : 0} color={p.color} />)}
            <CategoryBar label="Cash" value={fmtUsd(cash, 0)} pct={equity ? (cash / equity) * 100 : 0} color={PALETTE.sand} />
            <p className="pt-2 text-[11px] text-ink-400">No single stock may exceed 10% of equity. This limit cannot be changed by email.</p>
          </div>
        </Card>
      </div>

      <div className="grid gap-5 lg:grid-cols-3">
        <Card title="Open positions" className="lg:col-span-2" right="click a row for the full thesis">
          <Table rows={d.positions} empty="No open positions. The agent only buys when news, score and every risk check agree." onRow={(p) => p.decision_id && onDecision(p.decision_id)} cols={[
            { h: "Ticker", r: (p) => <span className="font-semibold">{p.ticker}</span> },
            { h: "Status", r: (p) => <Badge tone={p.status === "open" ? "green" : "amber"}>{L.status(p.status)}</Badge> },
            { h: "Qty", r: (p) => fmtNum(p.qty), cls: "num text-right" },
            { h: "Entry", r: (p) => fmtUsd(p.entry_price), cls: "num text-right" },
            { h: "Last", r: (p) => fmtUsd(p.current_price), cls: "num text-right" },
            { h: "Unrealised", r: (p) => <span className={signClass(p.unrealized_pl)}>{fmtUsd(p.unrealized_pl)}</span>, cls: "num text-right" },
            { h: "Stop / target", r: (p) => `${fmtUsd(p.stop_price)} / ${fmtUsd(p.target_price)}`, cls: "num" },
            { h: "Sell by", r: (p) => p.exit_deadline_ist || "—" },
            { h: "Catalyst", r: (p) => p.news_url ? <a className="src" href={p.news_url} target="_blank" rel="noreferrer">{p.news_source}</a> : "—" },
          ]} />
        </Card>
        <Card title="Decisions per day" right="pilot week">
          <DarkBars data={days.filter((x) => !x.weekend).map((x) => ({ day: `${x.wd} ${x.n}`, decisions: x.count }))} x="day" y="decisions" />
        </Card>
      </div>
    </div>
  );
}

function Trades({ d, onDecision }: { d: any; onDecision: (id: number) => void }) {
  const rejected = d.decisions.filter((x: any) => x.status === "rejected");
  return (
    <div className="space-y-4">
      <Card title={`Completed round trips (${d.completed_trades.length})`} right={<span className="text-[11px] text-ink-500">{d.demo ? "Sample trades (demo), not real fills" : "Broker-confirmed entry and exit fills only"}</span>}>
        <Table rows={d.completed_trades} empty="No completed trades yet. Trades are only counted after Alpaca confirms both the opening and closing fills."
          onRow={(c) => c.decision_id && onDecision(c.decision_id)} cols={[
            { h: "Ticker", r: (c) => <span className="font-semibold">{c.ticker}</span> },
            { h: "Entry", r: (c) => `${fmtUsd(c.entry_price)} · ${fmtTime(c.entry_at)}`, cls: "num" },
            { h: "Exit", r: (c) => `${fmtUsd(c.exit_price)} · ${fmtTime(c.exit_at)}`, cls: "num" },
            { h: "Qty", r: (c) => fmtNum(c.qty), cls: "num text-right" },
            { h: "P&L", r: (c) => <span className={signClass(c.realized_pnl)}>{fmtUsd(c.realized_pnl)} ({fmtPct(c.return_pct)})</span>, cls: "num text-right" },
            { h: "Why sold", r: (c) => <Badge>{L.exitReason(c.exit_reason)}</Badge> },
            { h: "Score", r: (c) => fmtNum(c.quality_score, 1), cls: "num text-right" },
            { h: "News", r: (c) => c.news_url ? <a className="src" href={c.news_url} target="_blank" rel="noreferrer">{c.news_headline?.slice(0, 70)}</a> : "—" },
          ]} />
      </Card>
      <Card title={`Risk-engine rejections (${rejected.length})`}>
        <Table rows={rejected} empty="No trades rejected by the risk engine." onRow={(x) => onDecision(x.id)} cols={[
          { h: "Time", r: (x) => fmtTime(x.created_at) }, { h: "Ticker", r: (x) => x.ticker },
          { h: "Failed check", r: (x) => <Badge tone="red">{L.rule(x.rejection_rule)}</Badge> }, { h: "Detail", r: (x) => x.rejection_reason },
          { h: "Score", r: (x) => fmtNum(x.quality_score, 1), cls: "num text-right" },
        ]} />
      </Card>
      <Card title="All decisions (latest 150)" right={<span className="text-[11px] text-ink-500">Click a row for thesis, AI analysis, score breakdown and every risk check</span>}>
        <Table rows={d.decisions} empty="No decisions yet." onRow={(x) => onDecision(x.id)} cols={[
          { h: "Time", r: (x) => fmtTime(x.created_at) }, { h: "Ticker", r: (x) => <span className="font-semibold">{x.ticker}</span> },
          { h: "Decision", r: (x) => <Badge tone={x.decision === "BUY" ? "blue" : x.decision === "SELL" ? "amber" : "slate"}>{L.decision(x.decision)}</Badge> },
          { h: "Action", r: (x) => L.purpose(x.purpose) }, { h: "Status", r: (x) => <Badge tone={statusTone(x.status)}>{L.status(x.status)}</Badge> },
          { h: "Score", r: (x) => fmtNum(x.quality_score, 1), cls: "num text-right" },
          { h: "Reason / thesis", r: (x) => <span className="text-ink-600">{(x.rejection_reason || x.thesis || "").slice(0, 120)}</span> },
          { h: "Source", r: (x) => x.event ? <a className="src" href={x.event.url} target="_blank" rel="noreferrer">{x.event.source}</a> : "—" },
        ]} />
      </Card>
    </div>
  );
}

function News() {
  const { data, error, loading } = useApi<any[]>("/api/karthik/news?limit=250", "investment_head", 120_000);
  const rows = (data || []).slice().sort((a, b) => String(b.published_at || "").localeCompare(String(a.published_at || "")));
  return (
    <Card title="News intelligence feed" right={<span className="text-[11px] text-ink-500">Headlines, metadata and links only — original articles remain with the publisher</span>}>
      <StatusGate loading={loading} error={error}>
        <Table rows={rows} empty="No news received yet." cols={[
          { h: "Published", r: (e) => fmtTime(e.published_at) },
          { h: "Source", r: (e) => <span>{e.source}<div className="text-[10px] text-ink-400">{L.category(e.category)}</div></span> },
          { h: "Ticker", r: (e) => e.ticker || "—" },
          { h: "Headline", r: (e) => <a className="src" href={e.url} target="_blank" rel="noreferrer">{e.headline}</a> },
          { h: "Status", r: (e) => <div className="flex flex-wrap gap-1">
              {e.is_stale && <Badge tone="amber">Too old</Badge>}
              {e.duplicate_status !== "original" && <Badge>{L.status(e.duplicate_status)}</Badge>}
              {e.verification_status === "corroborated" && <Badge tone="green">{L.status("corroborated")}</Badge>}
              <Badge tone={e.prefilter_status === "selected" ? "blue" : "slate"}>{L.status(e.prefilter_status)}</Badge></div> },
          { h: "Outcome", r: (e) => e.analysis ? <span><Badge tone={e.analysis.decision === "BUY" ? "blue" : "slate"}>{e.analysis.decision ? L.decision(e.analysis.decision) : L.status(e.analysis.status)}</Badge>
              <span className="ml-2 text-ink-600">{e.analysis.summary?.slice(0, 110)}</span></span> : <span className="text-ink-500">{L.reason(e.prefilter_reason)}</span> },
        ]} />
      </StatusGate>
    </Card>
  );
}

function Sources({ d }: { d: any }) {
  const chart = d.sources.map((s: any) => ({ name: s.name.replace(" Investor Relations", " IR").replace("Mergers & Acquisitions", "M&A"), credibility: Math.round(s.credibility * 100), available: s.available }));
  return (
    <div className="space-y-4">
      <div className="grid gap-4 lg:grid-cols-2">
        <Card title="How much each source is trusted" right={<span className="text-[11px] text-ink-500">out of 100 · adjusts as trades complete</span>}>
          <ResponsiveContainer width="100%" height={Math.max(180, chart.length * 26)}>
            <BarChart data={chart} layout="vertical" margin={{ left: 40, right: 16 }}>
              <CartesianGrid stroke="rgba(28,27,25,0.06)" horizontal={false} />
              <XAxis type="number" domain={[0, 100]} tick={{ fontSize: 10 }} />
              <YAxis type="category" dataKey="name" width={150} tick={{ fontSize: 11 }} />
              <Tooltip formatter={(v: number) => `${v} / 100`} contentStyle={{ fontSize: 12 }} />
              <Bar dataKey="credibility" barSize={14} radius={[7, 7, 7, 7]}>{chart.map((c: any, i: number) => <Cell key={i} fill={c.available ? SERIES[i % SERIES.length] : "#c9c6c0"} />)}</Bar>
            </BarChart>
          </ResponsiveContainer>
        </Card>
        <Card title="Track record by source">
          <Table rows={d.sources.filter((s: any) => s.performance.length)} empty="No completed trades yet. Each source keeps its starting trust score until it has at least 3 completed trades." cols={[
            { h: "Source", r: (s) => s.name },
            { h: "Success rate (trades, likely range)", r: (s) => <div className="space-y-0.5">{s.performance.map((p: any) =>
              <div key={p.dimension} className="num text-[11px]">{L.category(p.dimension)}: {(p.mean * 100).toFixed(0)}% of {p.n} trades · likely {(p.ci_low * 100).toFixed(0)}–{(p.ci_high * 100).toFixed(0)}%</div>)}</div> },
          ]} />
        </Card>
      </div>
      <Card title="Sources">
        <Table rows={d.sources} empty="No sources registered." cols={[
          { h: "Source", r: (s) => <a className="src" href={s.url} target="_blank" rel="noreferrer">{s.name}</a> }, { h: "Type", r: (s) => L.category(s.category) },
          { h: "Trust", r: (s) => { const b = Math.round(s.base_credibility * 100), c = Math.round(s.credibility * 100);
              return c === b ? `${c} / 100` : `${c} / 100 (started ${b})`; }, cls: "num" },
          { h: "Stories", r: (s) => s.events, cls: "num text-right" },
          { h: "Status", r: (s) => { const failing = sourceFailing(s);
              return !s.available ? <Badge tone="red">Unavailable</Badge> : failing ? <Badge tone="amber">Failing</Badge> : <Badge tone="green">Working</Badge>; } },
          { h: "Last fetched", r: (s) => fmtTime(s.last_success_at) },
          { h: "Latest problem", r: (s) => { const failing = sourceFailing(s);
              return failing ? <span className="text-rose-700">{L.reason(s.last_error).slice(0, 110)}</span> : <span className="text-ink-400">—</span>; } },
        ]} />
      </Card>
      <Card title="Learning history">
        <Table rows={d.learning} empty="No learning updates yet. Each completed trade produces one entry." cols={[
          { h: "Time", r: (l) => fmtTime(l.at) }, { h: "Source", r: (l) => l.source },
          { h: "Trust", r: (l) => `${Math.round(l.old * 100)} → ${Math.round(l.new * 100)}`, cls: "num" }, { h: "Period", r: (l) => l.period },
          { h: "Reason", r: (l) => <span className="text-ink-600">{l.reason}</span> },
        ]} />
      </Card>
    </div>
  );
}

function Config({ d }: { d: any }) {
  const v = d.config.values;
  const groups = Array.from(new Set(SETTINGS.map((x) => x.group)));
  return (
    <div className="space-y-4">
      <div className="grid gap-4 lg:grid-cols-3">
        <Card title={`Active settings · version ${d.config.version}`}>
          <div className="mb-3 rounded-2xl bg-white/80 p-3 text-[12px] text-ink-600">Fixed rules that no email can change: paper trading only · no stock above 10% of equity · every trade sold within 3 sessions · cash never borrowed · every risk check runs.</div>
          <div className="space-y-3">
            {groups.map((g) => (
              <div key={g}>
                <div className="mb-1 text-[11px] font-semibold uppercase tracking-wide text-ink-500">{g}</div>
                <dl className="space-y-1 text-[12.5px]">
                  {SETTINGS.filter((x) => x.group === g && x.key in v).map((x) => (
                    <div key={x.key} className="flex justify-between gap-3"><dt className="text-ink-600">{x.label}</dt><dd className="num text-right font-medium">{x.fmt(v[x.key])}</dd></div>
                  ))}
                </dl>
              </div>
            ))}
          </div>
          <div className="mt-3 text-[11px] text-ink-500">Watchlist: {(v.watchlist || []).join(", ")}</div>
        </Card>
        <Card title="Change history" className="lg:col-span-2">
          <Table rows={d.config.history} empty="No history." cols={[
            { h: "Version", r: (h) => `v${h.version}` }, { h: "By", r: (h) => h.by }, { h: "When", r: (h) => fmtTime(h.effective_from) },
            { h: "What changed", r: (h) => {
              const entries = Object.entries(h.changes || {}).filter(([, c]: any) => !(c && typeof c === "object" && "new" in c && JSON.stringify(c.old) === JSON.stringify(c.new)));
              return (
                <div className="space-y-1">
                  <ul className="list-disc space-y-0.5 pl-4 text-[12.5px]">{entries.map(([k, c]) => <li key={k}>{summarizeChange(k, c)}</li>)}</ul>
                  {h.reason && <div className="text-[11.5px] text-ink-500">Why: {h.reason}</div>}
                  {entries.some(([, c]: any) => c && typeof c === "object") && (
                    <details className="text-[11px] text-ink-500"><summary className="cursor-pointer select-none">Show details</summary>
                      <pre className="mt-1 max-h-60 overflow-auto whitespace-pre-wrap break-all rounded-xl bg-white/80 p-2">{JSON.stringify(Object.fromEntries(entries), null, 2)}</pre>
                    </details>
                  )}
                </div>
              );
            } },
          ]} />
        </Card>
      </div>
      <Card title="Incoming instruction emails">
        <Table rows={d.incoming_emails} empty="No emails received yet." cols={[
          { h: "Received", r: (e) => fmtTime(e.at) }, { h: "From", r: (e) => e.from }, { h: "Subject", r: (e) => e.subject },
          { h: "Sender", r: (e) => e.authorised === null ? "—" : e.authorised ? <Badge tone="green">Authorised sender</Badge> : <Badge tone="red">Not authorised</Badge> },
          { h: "Type", r: (e) => L.status(e.classification) },
          { h: "Outcome", r: (e) => <Badge tone={e.outcome === "applied" ? "green" : e.outcome === "rejected" ? "red" : "slate"}>{L.status(e.outcome)}</Badge> },
          { h: "Checks", r: (e) => <span className="text-[11px] text-ink-600">{(e.validation?.results || []).map((r: any) => `${labelFor(r.key)}: ${r.ok ? "accepted" : r.reason}`).join("; ")}</span> },
          { h: "Version", r: (e) => e.config_version ? `v${e.config_version}` : "—" },
        ]} />
      </Card>
    </div>
  );
}

function Ops({ d }: { d: any }) {
  const h = d.health;
  return (
    <div className="space-y-4">
      <div className="grid grid-cols-2 gap-3 md:grid-cols-6">
        <Kpi label="Scheduler" value={h.scheduler.stale ? "Stale" : "Running"} tone={h.scheduler.stale ? "text-rose-700" : "text-emerald-700"} sub={h.scheduler.last_tick ? fmtTime(h.scheduler.last_tick.at) : "never ran"} />
        <Kpi label="Alpaca paper" value={h.alpaca.ok ? "Connected" : "Down"} tone={h.alpaca.ok ? "text-emerald-700" : "text-rose-700"} sub={L.reason(h.alpaca.error).slice(0, 60)} />
        <Kpi label="News sources" value={`${workingSources(d.sources)}/${d.sources.length}`} sub="working" />
        <Kpi label="Gemini" value={h.gemini.last_issue ? "Issue" : "OK"} sub={L.reason(h.gemini.last_issue).slice(0, 60)} />
        <Kpi label="Last report" value={h.email.last_report_status === "sent" ? "Delivered" : h.email.last_report_status ? L.status(h.email.last_report_status) : "None yet"} sub={fmtTime(h.email.last_report_at)} />
        <Kpi label="Cost so far" value={fmtUsd(d.costs.actual_total_usd)} sub="free tiers only" />
      </div>
      <div className="grid gap-4 lg:grid-cols-2">
        <Card title="Free-tier usage" right={<span className="text-[11px] text-ink-500">all services free · real cost {fmtUsd(d.costs.actual_total_usd)}</span>}>
          <Table rows={usageRows(d.costs.rows)} empty="No usage recorded yet." cols={[
            { h: "Service", r: (u) => u.service }, { h: "Today (UTC)", r: (u) => u.today }, { h: "Yesterday", r: (u) => u.yesterday },
            { h: "Free daily limit", r: (u) => u.limit, cls: "num text-right" },
          ]} />
        </Card>
        <Card title="Emails sent" right={<span className="text-[11px] text-ink-500">marked sent only when Gmail confirms</span>}>
          <Table rows={d.email_reports} empty="No emails sent yet." cols={[
            { h: "Time", r: (r) => fmtTime(r.at) }, { h: "Type", r: (r) => L.emailKind(r.kind) }, { h: "Subject", r: (r) => r.subject },
            { h: "Status", r: (r) => <Badge tone={r.status === "sent" ? "green" : "red"}>{r.status === "sent" ? "Delivered" : L.status(r.status)}</Badge> },
            { h: "Problem", r: (r) => r.status === "sent" ? <span className="text-ink-400">—</span> : <span className="text-[11px] text-rose-700">{L.reason(r.error).slice(0, 100)}</span> },
          ]} />
        </Card>
      </div>
      <Card title="Scheduled jobs" right={<span className="text-[11px] text-ink-500">the agent itself checks every minute</span>}>
        <Table rows={jobRows(h.runs)} empty="No scheduled jobs have run yet." cols={[
          { h: "Job", r: (j) => L.job(j.job) }, { h: "Last run", r: (j) => fmtTime(j.at) },
          { h: "Status", r: (j) => <Badge tone={j.status === "ok" ? "green" : j.status === "running" ? "blue" : "red"}>{L.status(j.status)}</Badge> },
          { h: "Recent runs", r: (j) => `${j.count}${j.failed ? ` · ${j.failed} failed` : " · all OK"}`, cls: "num" },
          { h: "Latest problem", r: (j) => j.error ? <span className="text-rose-700">{L.reason(j.error).slice(0, 100)}</span> : <span className="text-ink-400">—</span> },
        ]} />
      </Card>
      <Card title="Problems and notices" right={<span className="text-[11px] text-ink-500">latest 40 · every warning is recorded</span>}>
        <Table rows={h.events} empty="No problems recorded." cols={[
          { h: "Time", r: (e) => fmtTime(e.at) },
          { h: "Level", r: (e) => <Badge tone={e.severity === "info" ? "slate" : e.severity === "warning" ? "amber" : "red"}>{L.severity(e.severity)}</Badge> },
          { h: "Area", r: (e) => L.component(e.component) }, { h: "What happened", r: (e) => L.reason(e.message) },
        ]} />
      </Card>
    </div>
  );
}

/** A source is failing when its latest error is newer than its latest successful fetch. */
function sourceFailing(s: any): boolean {
  return !!s.last_error && (!s.last_success_at || (!!s.last_error_at && s.last_error_at > s.last_success_at));
}
const workingSources = (list: any[]) => list.filter((s) => s.available && !sourceFailing(s)).length;

function usageRows(rows: any[]) {
  const days = Array.from(new Set(rows.map((r) => r.day))).sort().reverse();
  const [today, yesterday] = days;
  const by = new Map<string, any>();
  for (const r of rows) {
    if (r.day !== today && r.day !== yesterday) continue;
    const k = r.service;
    const e = by.get(k) || { service: L.service(k), today: [] as string[], yesterday: [] as string[], limit: "—" };
    const txt = L.qty(r.quantity, r.metric, fmtNum(r.quantity, 0));
    (r.day === today ? e.today : e.yesterday).push(txt);
    if (r.free_tier_limit) e.limit = L.qty(r.free_tier_limit, r.metric, String(r.free_tier_limit));
    by.set(k, e);
  }
  return Array.from(by.values()).map((e) => ({ ...e, today: e.today.join(" · ") || "—", yesterday: e.yesterday.join(" · ") || "—" }))
    .sort((a, b) => a.service.localeCompare(b.service));
}

function jobRows(runs: any[]) {
  const by = new Map<string, any>();
  for (const r of runs) {
    const e = by.get(r.job);
    if (!e) by.set(r.job, { job: r.job, at: r.at, status: r.status, error: r.status === "ok" ? null : r.error, count: 1, failed: r.status === "failed" ? 1 : 0 });
    else { e.count += 1; if (r.status === "failed") e.failed += 1; }
  }
  return Array.from(by.values());
}

function DecisionDrawer({ d, onClose }: { d: any; onClose: () => void }) {
  const a = d.analysis || {};
  const comps = d.score_breakdown?.components || {};
  return (
    <div className="fixed inset-0 z-50 flex justify-end bg-ink-950/25 p-3 backdrop-blur-sm" onClick={onClose}>
      <aside className="h-full w-full max-w-3xl overflow-y-auto rounded-card bg-[#f6f5f2] p-7 shadow-2xl" onClick={(e) => e.stopPropagation()}>
        <div className="flex items-start justify-between">
          <div>
            <div className="text-[11px] uppercase tracking-wide text-ink-500">{d.demo ? "Sample decision (demo)" : `Decision #${d.id}`} · {fmtTime(d.created_at)} · config v{d.config_version ?? "—"}</div>
            <h3 className="mt-1 text-lg font-semibold">{d.decision} {d.ticker} <Badge tone={statusTone(d.status)}>{d.status}</Badge></h3>
          </div>
          <button onClick={onClose} className="rounded-full bg-white px-3.5 py-1.5 text-[12px] font-medium text-ink-700 shadow-pill hover:bg-ink-50">Close</button>
        </div>
        {d.event && (
          <div className="mt-4 rounded-2xl border border-white bg-white/80 p-4 text-[13px]">
            <div className="text-ink-500">Catalyst · {d.event.source} · published {fmtTime(d.event.published_at)}</div>
            <a className="src mt-1 block font-medium" href={d.event.url} target="_blank" rel="noreferrer">{d.event.headline}</a>
            <div className="mt-1 text-ink-500">Verification: {d.event.verification_status} · {d.event.duplicate_status}</div>
          </div>
        )}
        {d.rejection_reason && <div className="mt-3 rounded-2xl bg-amber-100/70 p-4 text-[13px] text-amber-900"><b>{d.rejection_rule || "Reason"}:</b> {d.rejection_reason}</div>}
        {d.thesis && <Section t="Investment thesis"><p className="text-[12px] leading-relaxed">{d.thesis}</p></Section>}
        {(d.entry_conditions || d.exit_conditions) && (
          <Section t="Entry / exit / invalidation">
            <ul className="list-disc space-y-1 pl-4 text-[12px]">
              <li><b>Entry:</b> {d.entry_conditions}</li><li><b>Exit:</b> {d.exit_conditions}</li><li><b>Invalidation:</b> {d.invalidation_conditions}</li>
              {d.limit_price && <li className="num"><b>Order:</b> {fmtNum(d.proposed_qty)} @ limit {fmtUsd(d.limit_price)} = {fmtUsd(d.proposed_notional)} · stop {fmtUsd(d.stop_price)} · target {fmtUsd(d.target_price)}</li>}
            </ul>
          </Section>
        )}
        {Object.keys(comps).length > 0 && (
          <Section t={`Trade-quality score ${fmtNum(d.quality_score, 1)} / 100`}>
            <Table rows={Object.entries(comps).map(([k, v]: any) => ({ k, ...v }))} empty="" cols={[
              { h: "Criterion", r: (c) => c.k }, { h: "Points", r: (c) => `${c.points} / ${c.weight}`, cls: "num" }, { h: "Evidence", r: (c) => c.evidence },
            ]} />
          </Section>
        )}
        {d.risk_checks && (
          <Section t="Independent risk checks">
            <Table rows={d.risk_checks} empty="" cols={[
              { h: "", r: (c) => c.passed ? "✓" : "✗", cls: "w-6" }, { h: "Rule", r: (c) => <span className={c.passed ? "" : "font-semibold text-rose-700"}>{L.rule(c.rule)}{c.mandatory ? " *" : ""}</span> },
              { h: "Detail", r: (c) => c.detail },
            ]} />
            <div className="mt-1 text-[10px] text-ink-400">* mandatory assignment constraint</div>
          </Section>
        )}
        {d.analysis && (
          <Section t={`AI analysis (${d.analysis_model}) — ${a.recommended_decision}, confidence ${fmtNum(a.confidence)}`}>
            <div className="grid gap-2 text-[12px] md:grid-cols-2">
              {[["Summary", a.event_summary], ["Expected financial impact", a.expected_financial_impact], ["Expected market impact", a.expected_market_impact],
                ["Market expectations", a.market_expectations], ["Priced in?", a.priced_in_assessment], ["Historical context", a.historical_context],
                ["Bull case", a.bull_case], ["Bear case", a.bear_case]].map(([k, v]) => <div key={k as string}><div className="text-ink-500">{k}</div><div>{v as string}</div></div>)}
            </div>
            <div className="mt-2 grid gap-2 text-[12px] md:grid-cols-3">
              {[["Positive evidence", a.positive_evidence], ["Negative evidence", a.negative_evidence], ["Contradictions", a.contradictory_evidence], ["Missing information", a.missing_information]].map(([k, v]: any) =>
                <div key={k}><div className="text-ink-500">{k}</div><ul className="list-disc pl-4">{(v || []).length ? v.map((x: string, i: number) => <li key={i}>{x}</li>) : <li className="text-ink-400">none</li>}</ul></div>)}
            </div>
            <div className="mt-2 text-[12px]"><span className="text-ink-500">Evidence links: </span>{(a.evidence_links || []).map((u: string) => <a key={u} className="src mr-2" href={u} target="_blank" rel="noreferrer">{new URL(u).hostname}</a>)}</div>
            {a.validation_flags?.length > 0 && <div className="mt-1 text-[11px] text-amber-800">Validation: {a.validation_flags.join("; ")}</div>}
          </Section>
        )}
        {d.orders?.length > 0 && (
          <Section t="Broker orders (Alpaca paper)">
            <Table rows={d.orders} empty="" cols={[
              { h: "Side", r: (o) => L.decision(String(o.side).toUpperCase()) }, { h: "Status", r: (o) => <Badge tone={statusTone(o.status)}>{L.status(o.status)}</Badge> },
              { h: "Filled", r: (o) => `${fmtNum(o.filled_qty)} / ${fmtNum(o.qty)} @ ${fmtUsd(o.filled_avg_price)}`, cls: "num" },
              { h: "Order reference", r: (o) => <code className="text-[10px]">{o.client_order_id}</code> }, { h: "Filled at", r: (o) => fmtTime(o.filled_at) },
            ]} />
          </Section>
        )}
      </aside>
    </div>
  );
}

function Section({ t, children }: { t: string; children: React.ReactNode }) {
  return <div className="mt-6"><h4 className="mb-2 text-[15px] font-semibold tracking-tight text-ink-900">{t}</h4>{children}</div>;
}
