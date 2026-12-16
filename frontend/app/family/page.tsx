"use client";

import { Badge, Card, Display, Dot, EquityChart, Kpi, PALETTE, Pebbles, Shell, StatusGate, Table, useApi } from "@/components/ui";
import { fmtNum, fmtPct, fmtTime, fmtUsd, signClass } from "@/lib/api";

export default function Family() {
  const { data: d, error, loading } = useApi<any>("/api/family/me", "family_rep", 120_000);
  return (
    <Shell title="Family Representative">
      <StatusGate loading={loading} error={error}>
        {d && !d.available && <Card><div className="text-sm text-ink-600">{d.reason}</div></Card>}
        {d && d.available && (
          <div className="space-y-5">
            <Card pad={false}>
              <div className="grid items-center gap-6 px-8 py-8 md:grid-cols-[1.3fr_auto_1fr]">
                <div>
                  <h1 className="text-[40px] font-bold leading-[1.05] tracking-tight md:text-[46px]">{d.family.name}</h1>
                  <p className="mt-3 text-[14px] text-ink-500">Your share of the Anchorline pilot · {d.period.start} → {d.period.end} · {d.data_source === "demo" ? "sample figures (demo)" : d.data_source === "alpaca_live" ? "live" : d.data_source === "last_snapshot" ? "latest snapshot" : "figures not available"}{d.as_of ? ` as of ${fmtTime(d.as_of)}` : ""}</p>
                  {d.allocation.is_demo && <div className="mt-4"><Badge tone="amber">Demo allocation: real family weights were not supplied</Badge></div>}
                </div>
                <div className="hidden md:block"><Pebbles colors={[PALETTE.sand, PALETTE.tang, PALETTE.blush, PALETTE.sage]} /></div>
                <div>
                  <div className="text-[13px] text-ink-500">Current value of your share</div>
                  <Display>{fmtUsd(d.value, 0)}</Display>
                  <div className="mt-4 space-y-2 text-[14px]">
                    <div className="flex items-center gap-3"><Dot color={PALETTE.sand} />Allocated capital<span className="num ml-auto pr-2 font-semibold">{fmtUsd(d.allocation.capital, 0)}</span></div>
                    <div className="flex items-center gap-3"><Dot color={PALETTE.tang} />Share of the pool<span className="num ml-auto pr-2 font-semibold">{fmtNum(d.allocation.pct, 2)}%</span></div>
                    <div className="flex items-center gap-3"><Dot color={PALETTE.blush} />Invested in stocks<span className="num ml-auto pr-2 font-semibold">{fmtPct(d.exposure_pct)}</span></div>
                    <div className="flex items-center gap-3"><Dot color={PALETTE.sage} />Transactions<span className="num ml-auto pr-2 font-semibold">{d.transactions.length}</span></div>
                  </div>
                </div>
              </div>
            </Card>
            <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
              <Kpi label="Allocated capital" value={fmtUsd(d.allocation.capital)} />
              <Kpi label="Current value" value={fmtUsd(d.value)} />
              <Kpi label="Realised P&L (your share)" value={fmtUsd(d.realized_pnl)} tone={signClass(d.realized_pnl)} />
              <Kpi label="Unrealised P&L (your share)" value={fmtUsd(d.unrealized_pnl)} tone={signClass(d.unrealized_pnl)} />
            </div>
            <Card title="Value of your share"><EquityChart points={d.chart} field="value" /></Card>
            <Card title="Your transactions" right="your proportional share of pooled trades">
              <Table rows={d.transactions} empty="No transactions yet in this reporting period." cols={[
                { h: "Date", r: (t) => fmtTime(t.date) }, { h: "Stock", r: (t) => <span className="font-semibold">{t.ticker}</span> },
                { h: "Type", r: (t) => t.type }, { h: "Your qty", r: (t) => fmtNum(t.family_qty, 4), cls: "num text-right" },
                { h: "Bought at", r: (t) => fmtUsd(t.entry_price), cls: "num text-right" }, { h: "Sold at", r: (t) => fmtUsd(t.exit_price), cls: "num text-right" },
                { h: "Your P&L", r: (t) => <span className={signClass(t.family_pnl)}>{fmtUsd(t.family_pnl)}</span>, cls: "num text-right" },
              ]} />
            </Card>
            <p className="px-2 text-[12px] text-ink-500">{d.allocation.note} This is a paper-trading pilot: no real money is invested.</p>
          </div>
        )}
      </StatusGate>
    </Shell>
  );
}
