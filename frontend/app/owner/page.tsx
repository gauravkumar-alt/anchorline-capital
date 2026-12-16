"use client";

import * as L from "@/lib/labels";
import { Badge, Card, CategoryBar, Display, Dot, Empty, EquityChart, Kpi, PALETTE, Pebbles, SERIES, Shell, StackBar, StatusGate, Table, greeting, useApi } from "@/components/ui";
import { fmtPct, fmtTime, fmtUsd, signClass } from "@/lib/api";

export default function Owner() {
  const { data: d, error, loading } = useApi<any>("/api/owner/summary", ["owner", "investment_head"], 120_000);
  return (
    <Shell title="Owner · Mr Anand">
      <StatusGate loading={loading} error={error}>
        {d && <OwnerView d={d} />}
      </StatusGate>
    </Shell>
  );
}

function OwnerView({ d }: { d: any }) {
  const equity = d.account.equity ?? 0, cash = d.account.cash ?? 0, invested = Math.max(equity - cash, 0);
  const legend = [
    { label: "Cash", v: fmtUsd(cash, 0), color: PALETTE.sand },
    { label: "Invested", v: fmtUsd(invested, 0), color: PALETTE.tang },
    { label: "Completed trades", v: `${d.completed_trades} / ${d.target}`, color: PALETTE.blush },
    { label: "Win rate", v: d.win_rate.rate === null ? "—" : fmtPct(d.win_rate.rate, 0), color: PALETTE.sage },
  ];
  const status = d.risk.halted ? { tone: "red" as const, text: `Trading paused: ${d.risk.halt_reason}` }
    : d.demo ? { tone: "blue" as const, text: "Demo · sample figures, not real" }
    : !d.account.connected ? { tone: "amber" as const, text: "Risk status unknown: broker not connected" }
    : { tone: "green" as const, text: "Within all risk limits" };
  return (
    <div className="space-y-5">
      <Card pad={false}>
        <div className="grid items-center gap-6 px-8 py-8 md:grid-cols-[1.3fr_auto_1fr]">
          <div>
            <h1 className="text-[40px] font-bold leading-[1.05] tracking-tight md:text-[46px]">{greeting("Mr Anand")}</h1>
            <p className="mt-3 text-[14px] text-ink-500">Anchorline paper-trading pilot · 14 – 18 Dec · no real money is invested</p>
            <div className="mt-4"><Badge tone={status.tone}>{status.text}</Badge></div>
          </div>
          <div className="hidden md:block"><Pebbles colors={legend.map((l) => l.color)} /></div>
          <div>
            <div className="text-[13px] text-ink-500">Portfolio value</div>
            <Display>{fmtUsd(equity, 0)}</Display>
            <div className="mt-2 text-[14px] text-ink-500">Return <span className={`font-semibold ${signClass(d.total_return_pct)}`}>{fmtPct(d.total_return_pct)}</span> vs $100,000 start · {d.account.source === "demo" ? "sample figures (demo)" : d.account.connected ? "live" : d.account.source === "last_snapshot" ? `snapshot ${fmtTime(d.account.as_of)}` : "broker not connected"}</div>
            <div className="mt-4 space-y-2">
              {legend.map((l) => <div key={l.label} className="flex items-center gap-3 text-[14px]"><Dot color={l.color} />{l.label}<span className="num ml-auto pr-2 font-semibold">{l.v}</span></div>)}
            </div>
          </div>
        </div>
      </Card>

      <Card title="Where the money is" right="cash is never borrowed">
        <StackBar parts={[{ label: "Invested", value: invested, color: PALETTE.tang }, { label: "Cash", value: cash, color: PALETTE.sand }]} empty="Broker not connected." />
      </Card>

      <div className="grid gap-5 lg:grid-cols-3">
        <Card title="Portfolio value" className="lg:col-span-2"><EquityChart points={d.equity_curve} /></Card>
        <Card title="At a glance">
          <div className="grid grid-cols-2 gap-3">
            <Kpi label="Open positions" value={d.open_positions} />
            <Kpi label="Invested" value={fmtPct(d.risk.exposure_pct)} sub="of portfolio" />
            <Kpi label="Max per stock" value="10%" sub="fixed, cannot change" />
            <Kpi label="Operating cost" value={fmtUsd(d.operating_cost_usd)} sub="free tiers only" />
          </div>
          <div className="mt-4 space-y-2 text-[14px]">
            <div className="flex justify-between"><span className="text-ink-500">System last active</span><span>{d.activity.last_tick ? fmtTime(d.activity.last_tick.at) : "never"}</span></div>
            <div className="flex justify-between"><span className="text-ink-500">News read · decisions (24h)</span><span className="num">{d.activity.events_today} · {d.activity.decisions_today}</span></div>
            {d.activity.scheduler_stale && <Badge tone="red">Scheduler not running</Badge>}
          </div>
        </Card>
      </div>

      <div className="grid gap-5 lg:grid-cols-3">
        <Card title="Best and worst trades">
          {d.best ? (
            <div className="space-y-2 text-[14px]">
              <div className="flex justify-between"><span>Best · <b>{d.best.ticker}</b></span><span className={`num ${signClass(d.best.return_pct)}`}>{fmtPct(d.best.return_pct)} · {fmtUsd(d.best.realized_pnl)}</span></div>
              <div className="flex justify-between"><span>Worst · <b>{d.worst.ticker}</b></span><span className={`num ${signClass(d.worst.return_pct)}`}>{fmtPct(d.worst.return_pct)} · {fmtUsd(d.worst.realized_pnl)}</span></div>
            </div>
          ) : <Empty>No completed trades yet.</Empty>}
          <div className="mt-2">
            <Table rows={d.open_positions_list} empty="No open positions." cols={[
              { h: "Open", r: (p) => <b>{p.ticker}</b> }, { h: "Unrealised", r: (p) => <span className={signClass(p.unrealized_pl)}>{fmtUsd(p.unrealized_pl)}</span>, cls: "num text-right" },
              { h: "Sells by", r: (p) => p.deadline || "—" },
            ]} />
          </div>
        </Card>
        <Card title="Source reliability" right="learned from outcomes">
          <div className="-mt-1">
            {[...d.sources].sort((a: any, b: any) => b.credibility - a.credibility).map((s: any, i: number) =>
              <CategoryBar key={s.name} label={<span>{s.name}{!s.available && <span className="ml-2"><Badge tone="red">down</Badge></span>}</span>}
                value={`${Math.round(s.credibility * 100)}`} right="/ 100" pct={s.credibility * 100} color={SERIES[i % SERIES.length]} />)}
          </div>
        </Card>
        <Card title="Recent major news">
          <Table rows={d.major_news} empty="No high-impact news analysed yet." cols={[
            { h: "News", r: (n) => <a className="src" href={n.url} target="_blank" rel="noreferrer">{n.headline.slice(0, 80)}</a> },
            { h: "Stock", r: (n) => n.ticker }, { h: "View", r: (n) => <Badge tone={n.decision === "BUY" ? "blue" : "slate"}>{L.decision(n.decision)}</Badge> },
          ]} />
        </Card>
      </div>
    </div>
  );
}
