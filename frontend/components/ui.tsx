"use client";

import { useRouter } from "next/navigation";
import { ReactNode, useCallback, useEffect, useMemo, useState } from "react";
import { Area, AreaChart, Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { ApiError, Role, api, fmtTime, fmtUsd, getSession, setSession } from "@/lib/api";
import { applyDemo, countRealTrades, reportRealTrades, useDemo } from "@/lib/demo";

/** Category colours used across the dashboards (soft, warm, distinguishable). */
export const PALETTE = { sage: "#8dbf8a", sky: "#3e6fd9", tang: "#f08c3e", violet: "#6b5bd6", blush: "#f2b8c2", sand: "#d8cbb8", ink: "#1c1b19" };
export const SERIES = [PALETTE.sage, PALETTE.sky, PALETTE.tang, PALETTE.violet, PALETTE.blush, PALETTE.sand];

export function useApi<T>(path: string, role: Role | Role[], refreshMs = 60_000) {
  const router = useRouter();
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const load = useCallback(async () => {
    const s = getSession();
    const roles = Array.isArray(role) ? role : [role];
    // No stored session: sign-in may be switched off on the backend; a 401 below sends the user to /login.
    if (s && !roles.includes(s.role)) { router.replace("/login"); return; }
    try { setData(await api<T>(path)); setError(null); }
    catch (e) {
      if (e instanceof ApiError && e.status === 401) { router.replace("/login"); return; }
      setError(e instanceof Error ? e.message : "Request failed");
    } finally { setLoading(false); }
  }, [path, role, router]);
  useEffect(() => { load(); const t = setInterval(load, refreshMs); return () => clearInterval(t); }, [load, refreshMs]);
  useEffect(() => { reportRealTrades(countRealTrades(path, data)); }, [path, data]);
  const demo = useDemo();
  const shown = useMemo(() => (demo.active && data ? (applyDemo(path, data) as T) : data), [demo.active, path, data]);
  return { data: shown, error, loading, reload: load };
}

/* ------------------------------------------------------------------ layout */
export function Shell<T extends string>({ title, tabs, active, onTab, sampleTab = true, children }: {
  title: string; tabs?: readonly T[]; active?: T; onTab?: (t: T) => void; sampleTab?: boolean; children: ReactNode;
}) {
  const router = useRouter();
  const s = typeof window !== "undefined" ? getSession() : null;
  const demo = useDemo();
  return (
    <div className="min-h-screen">
      <header className="mx-auto flex max-w-[1440px] flex-wrap items-center gap-3 px-6 pt-6">
        <a href="/" className="mr-2 flex items-center gap-2.5">
          <span className="grid h-9 w-9 place-items-center rounded-full bg-ink-950 text-[13px] font-bold text-white">A</span>
          <span className="leading-tight">
            <span className="block text-[14px] font-semibold tracking-tight">Anchorline</span>
            <span className="block text-[11px] text-ink-500">{title}</span>
          </span>
        </a>
        {tabs && (
          <nav className="glass flex flex-wrap gap-1 rounded-full border border-white p-1.5 shadow-pill">
            {tabs.map((t) => (
              <button key={t} onClick={() => onTab?.(t)}
                className={`rounded-full px-4 py-2 text-[13px] font-medium transition ${active === t ? "bg-ink-950 text-white shadow" : "text-ink-700 hover:bg-white"}`}>{t}</button>
            ))}
          </nav>
        )}
        <div className="ml-auto flex items-center gap-2">
          <button onClick={demo.toggle} role="switch" aria-checked={demo.active} title="Show or hide sample trades. Sample trades are never stored, counted or reported."
            className={`flex items-center gap-2 rounded-full border px-3.5 py-2 text-[12px] font-semibold shadow-pill transition ${demo.active ? "border-indigo-300 bg-indigo-600 text-white" : "glass border-white text-ink-700 hover:bg-white"}`}>
            <span className={`relative inline-block h-3.5 w-6 rounded-full ${demo.active ? "bg-white/40" : "bg-ink-200"}`}>
              <span className={`absolute top-0.5 h-2.5 w-2.5 rounded-full bg-white shadow transition-all ${demo.active ? "left-3" : "left-0.5"}`} />
            </span>
            Demo {demo.active ? "on" : "off"}
          </button>
          <span className="glass rounded-full border border-white px-3.5 py-2 text-[12px] font-semibold text-amber-700 shadow-pill">Paper trading</span>
          <span className="glass rounded-full border border-white px-3.5 py-2 text-[12px] font-semibold text-ink-700 shadow-pill">IST</span>
          {s ? (
            <button className="glass rounded-full border border-white px-3.5 py-2 text-[12px] font-medium text-ink-700 shadow-pill hover:bg-white"
              onClick={() => { setSession(null); router.replace("/login"); }}>Sign out</button>
          ) : (
            <a className="glass rounded-full border border-white px-3.5 py-2 text-[12px] font-medium text-ink-700 shadow-pill hover:bg-white" href="/">Switch view</a>
          )}
        </div>
      </header>
      {demo.active && sampleTab && (
        <div className="mx-auto mt-4 max-w-[1440px] px-6">
          <div className="flex flex-wrap items-center gap-3 rounded-2xl border border-indigo-200 bg-indigo-50 px-4 py-3 text-[13px] text-indigo-900">
            <span className="rounded-full bg-indigo-600 px-2.5 py-0.5 text-[11px] font-bold uppercase tracking-wide text-white">Demo</span>
            <span>Trades, positions and P&amp;L shown here are <b>sample data</b> to show how the dashboard works. They are not real, not counted toward the 20-trade goal, and never appear in reports or emails.
              {demo.realTrades === 0 ? " Demo mode is on until the agent completes its first real trade." : ""} News, sources and system status stay real.</span>
            <button onClick={demo.toggle} className="ml-auto rounded-full bg-white px-3 py-1 text-[12px] font-semibold text-indigo-800 shadow-pill hover:bg-indigo-100">Show real data</button>
          </div>
        </div>
      )}
      <main className="mx-auto max-w-[1440px] px-6 pb-12 pt-5">{children}</main>
    </div>
  );
}

export function Card({ title, right, children, className = "", pad = true }: { title?: ReactNode; right?: ReactNode; children: ReactNode; className?: string; pad?: boolean }) {
  return (
    <section className={`glass rounded-card border border-white shadow-soft ${className}`}>
      {title && (
        <div className="flex items-center justify-between gap-3 px-6 pt-5">
          <h2 className="text-[17px] font-semibold tracking-tight text-ink-900">{title}</h2>
          {right && <div className="text-[12px] text-ink-500">{right}</div>}
        </div>
      )}
      <div className={pad ? "px-6 pb-6 pt-4" : ""}>{children}</div>
    </section>
  );
}

export function Kpi({ label, value, sub, tone }: { label: string; value: ReactNode; sub?: ReactNode; tone?: string }) {
  return (
    <div className="rounded-2xl border border-white bg-white/80 px-4 py-3.5 shadow-[0_1px_2px_rgba(20,18,15,0.04)]">
      <div className="text-[12px] font-medium text-ink-500">{label}</div>
      <div className={`num mt-1 text-[22px] font-semibold tracking-tight text-ink-950 ${tone || ""}`}>{value}</div>
      {sub && <div className="mt-0.5 text-[11px] text-ink-500">{sub}</div>}
    </div>
  );
}

export function Badge({ children, tone = "slate" }: { children: ReactNode; tone?: "green" | "red" | "amber" | "slate" | "blue" | "dark" }) {
  const t = { green: "bg-emerald-100/80 text-emerald-800", red: "bg-rose-100/80 text-rose-800", amber: "bg-amber-100/80 text-amber-800",
    slate: "bg-ink-100 text-ink-700", blue: "bg-blue-100/80 text-blue-800", dark: "bg-ink-950 text-white" }[tone];
  return <span className={`inline-flex items-center whitespace-nowrap rounded-full px-2.5 py-0.5 text-[11px] font-medium ${t}`}>{children}</span>;
}

export function Dot({ color }: { color: string }) {
  return <span className="inline-block h-2.5 w-2.5 shrink-0 rounded-full" style={{ background: color }} />;
}

export function StatusGate({ loading, error, children }: { loading: boolean; error: string | null; children: ReactNode }) {
  if (loading) return (
    <div className="space-y-4">
      <div className="glass shimmer h-56 rounded-card border border-white shadow-soft" />
      <div className="grid gap-4 md:grid-cols-3">{[0, 1, 2].map((i) => <div key={i} className="glass shimmer h-40 rounded-card border border-white shadow-soft" />)}</div>
      <div className="text-center text-[12px] text-ink-500">Loading live data…</div>
    </div>
  );
  if (error) return (
    <div className="glass mx-auto mt-16 max-w-lg rounded-card border border-white p-6 text-sm shadow-soft">
      <div className="text-[17px] font-semibold text-rose-800">Backend unavailable</div>
      <div className="mt-1 text-ink-700">{error}</div>
      <div className="mt-2 text-xs text-ink-500">No figures are shown because they could not be loaded. Nothing on this page is placeholder data.</div>
    </div>
  );
  return <>{children}</>;
}

export function Empty({ children }: { children: ReactNode }) {
  return <div className="py-6 text-[13px] text-ink-500">{children}</div>;
}

export function Table({ cols, rows, empty, onRow }: { cols: { h: string; r: (x: any) => ReactNode; cls?: string }[]; rows: any[]; empty: string; onRow?: (x: any) => void }) {
  if (!rows?.length) return <Empty>{empty}</Empty>;
  return (
    <div className="-mx-2 overflow-x-auto">
      <table className="w-full text-left text-[13px]">
        <thead>
          <tr className="text-[12px] text-ink-400">
            {cols.map((c) => <th key={c.h} className={`whitespace-nowrap px-2 pb-2 font-medium ${c.cls || ""}`}>{c.h}</th>)}
          </tr>
        </thead>
        <tbody>
          {rows.map((x, i) => (
            <tr key={i} onClick={onRow ? () => onRow(x) : undefined}
              className={`border-t border-ink-950/[0.06] ${onRow ? "cursor-pointer hover:bg-white/70" : ""}`}>
              {cols.map((c) => <td key={c.h} className={`px-2 py-3 align-top ${c.cls || ""}`}>{c.r(x)}</td>)}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/* ------------------------------------------------------------------ data shapes */
/** Big headline number, e.g. "$100,000" or "0%". */
export function Display({ children, className = "" }: { children: ReactNode; className?: string }) {
  return <div className={`display num text-[56px] text-ink-950 md:text-[72px] ${className}`}>{children}</div>;
}

/** Horizontal stacked bar with gaps between segments and a legend underneath. */
export function StackBar({ parts, total, empty = "Nothing to show yet." }: { parts: { label: string; value: number; color: string }[]; total?: number; empty?: string }) {
  const sum = total ?? parts.reduce((a, p) => a + Math.max(p.value, 0), 0);
  const shown = parts.filter((p) => p.value > 0);
  if (!sum || !shown.length) return <Empty>{empty}</Empty>;
  return (
    <div>
      <div className="flex h-9 w-full gap-1.5">
        {shown.map((p) => (
          <div key={p.label} title={`${p.label}: ${fmtUsd(p.value, 0)}`} className="h-full rounded-[10px]"
            style={{ width: `${Math.max((p.value / sum) * 100, 1.5)}%`, background: p.color }} />
        ))}
      </div>
      <div className="mt-3 flex flex-wrap gap-x-5 gap-y-1.5 text-[13px] text-ink-700">
        {parts.map((p) => <span key={p.label} className="flex items-center gap-2"><Dot color={p.color} />{p.label} <span className="num font-medium text-ink-900">{fmtUsd(p.value, 0)}</span></span>)}
      </div>
    </div>
  );
}

/** One "Where it went" row: label, value, share, thin coloured progress line. */
export function CategoryBar({ label, value, pct, color, right }: { label: ReactNode; value?: ReactNode; pct: number; color: string; right?: ReactNode }) {
  return (
    <div className="py-2">
      <div className="flex items-center justify-between text-[14px]">
        <span className="flex items-center gap-2.5"><span className="h-2.5 w-2.5 rounded-[3px]" style={{ background: color }} />{label}</span>
        <span className="flex items-baseline gap-4"><span className="num font-semibold">{value}</span><span className="num w-12 text-right text-[12px] text-ink-500">{right ?? `${Math.round(pct)}%`}</span></span>
      </div>
      <div className="mt-2 h-[5px] w-full rounded-full bg-ink-950/[0.06]">
        <div className="h-[5px] rounded-full" style={{ width: `${Math.min(Math.max(pct, 0), 100)}%`, background: color }} />
      </div>
    </div>
  );
}

/** Circular progress ring with a label in the centre (used for the pilot-week strip). */
export function Ring({ value, max, label, dark = false, size = 40 }: { value: number; max: number; label: ReactNode; dark?: boolean; size?: number }) {
  const r = size / 2 - 3, c = 2 * Math.PI * r, frac = max > 0 ? Math.min(value / max, 1) : 0;
  return (
    <div className="relative grid place-items-center" style={{ width: size, height: size }}>
      <svg width={size} height={size} className="absolute inset-0 -rotate-90">
        <circle cx={size / 2} cy={size / 2} r={r} fill="none" stroke={dark ? "rgba(255,255,255,0.22)" : "rgba(28,27,25,0.12)"} strokeWidth={3} />
        {frac > 0 && <circle cx={size / 2} cy={size / 2} r={r} fill="none" stroke={dark ? "#fff" : "#1c1b19"} strokeWidth={3}
          strokeDasharray={`${c * frac} ${c}`} strokeLinecap="round" />}
      </svg>
      <span className={`num text-[13px] font-semibold ${dark ? "text-white" : "text-ink-900"}`}>{label}</span>
    </div>
  );
}

/** A schedule row with a round check, like a to-do list. */
export function CheckRow({ done, time, title, note }: { done: boolean; time: string; title: ReactNode; note?: ReactNode }) {
  return (
    <div className="flex items-start gap-3 py-2.5">
      <span className={`mt-0.5 grid h-6 w-6 shrink-0 place-items-center rounded-full ${done ? "bg-sage text-white shadow-inner" : "border-2 border-ink-950/10 bg-white/60"}`}>
        {done && <svg width="12" height="12" viewBox="0 0 12 12"><path d="M2.5 6.2l2.3 2.3 4.7-4.9" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" /></svg>}
      </span>
      <span className="num w-[64px] shrink-0 pt-0.5 text-[12px] text-ink-500">{time}</span>
      <span className={`text-[14px] leading-snug ${done ? "text-ink-500" : "text-ink-900"}`}>{title}{note && <span className="block text-[12px] text-ink-400">{note}</span>}</span>
    </div>
  );
}

/** Decorative stack of soft pebbles, coloured by the legend it sits beside. */
export function Pebbles({ colors }: { colors: string[] }) {
  const widths = [96, 120, 140, 168];
  return (
    <div className="flex flex-col items-center" aria-hidden>
      {colors.slice(0, 4).map((c, i) => (
        <div key={i} className="rounded-[50%] shadow-[inset_0_-8px_16px_rgba(0,0,0,0.08),inset_0_6px_12px_rgba(255,255,255,0.7),0_10px_18px_-10px_rgba(0,0,0,0.25)]"
          style={{ width: widths[i], height: 44, background: c, marginTop: i ? -10 : 0, zIndex: 10 - i, opacity: 0.92 }} />
      ))}
      <div className="mt-1 h-3 w-40 rounded-[50%] bg-ink-950/10 blur-sm" />
    </div>
  );
}

export function greeting(name?: string) {
  const h = Number(new Date().toLocaleString("en-GB", { timeZone: "Asia/Kolkata", hour: "2-digit", hour12: false }));
  const g = h < 12 ? "Good morning" : h < 17 ? "Good afternoon" : "Good evening";
  return name ? `${g}, ${name}` : g;
}

/* ------------------------------------------------------------------ charts */
export function EquityChart({ points, field = "equity", height = 240 }: { points: { t: string; [k: string]: any }[]; field?: string; height?: number }) {
  if (!points?.length) return <Empty>No portfolio history yet. A new point is added every 15 minutes.</Empty>;
  const data: any[] = points.map((p) => ({ ...p, label: fmtTime(p.t) }));
  const vals = data.map((d) => d[field] as number);
  const lo = Math.min(...vals), hi = Math.max(...vals), pad = Math.max((hi - lo) * 0.15, hi * 0.002);
  return (
    <ResponsiveContainer width="100%" height={height}>
      <AreaChart data={data} margin={{ top: 6, right: 4, bottom: 0, left: 4 }}>
        <defs><linearGradient id="eq" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stopColor="#1c1b19" stopOpacity={0.14} /><stop offset="100%" stopColor="#1c1b19" stopOpacity={0} /></linearGradient></defs>
        <CartesianGrid stroke="rgba(28,27,25,0.06)" vertical={false} />
        <XAxis dataKey="label" tick={{ fontSize: 11, fill: "#7c7871" }} minTickGap={60} tickLine={false} axisLine={false} />
        <YAxis domain={[lo - pad, hi + pad]} tick={{ fontSize: 11, fill: "#7c7871" }} tickFormatter={(v) => fmtUsd(v, 0)} width={84} tickLine={false} axisLine={false} />
        <Tooltip formatter={(v: number) => fmtUsd(v)} labelStyle={{ fontSize: 11 }} contentStyle={{ fontSize: 12, borderRadius: 14, border: "none", boxShadow: "0 8px 24px rgba(0,0,0,0.12)" }} />
        <Area type="monotone" dataKey={field} stroke="#1c1b19" strokeWidth={2} fill="url(#eq)" />
      </AreaChart>
    </ResponsiveContainer>
  );
}

/** Dark rounded bars, e.g. activity per day. */
export function DarkBars({ data, x, y, height = 200, fmt }: { data: any[]; x: string; y: string; height?: number; fmt?: (v: number) => string }) {
  if (!data?.length || !data.some((d) => d[y] > 0)) return <Empty>No activity recorded yet.</Empty>;
  return (
    <ResponsiveContainer width="100%" height={height}>
      <BarChart data={data} margin={{ top: 18, right: 4, bottom: 0, left: 4 }}>
        <XAxis dataKey={x} tick={{ fontSize: 11, fill: "#7c7871" }} tickLine={false} axisLine={false} />
        <YAxis hide />
        <Tooltip cursor={{ fill: "rgba(28,27,25,0.04)" }} formatter={(v: number) => (fmt ? fmt(v) : v)} contentStyle={{ fontSize: 12, borderRadius: 14, border: "none", boxShadow: "0 8px 24px rgba(0,0,0,0.12)" }} />
        <Bar dataKey={y} fill="#45433f" radius={[8, 8, 8, 8]} barSize={34} label={{ position: "top", fontSize: 11, fill: "#45433f" }} />
      </BarChart>
    </ResponsiveContainer>
  );
}

export function Meter({ label, value, max, unit = "%", hard, color }: { label: string; value: number | null | undefined; max: number; unit?: string; hard?: boolean; color?: string }) {
  const pct = value === null || value === undefined ? 0 : Math.min(100, (value / max) * 100);
  const c = color || (pct >= 100 ? "#e11d48" : pct >= 80 ? PALETTE.tang : PALETTE.sage);
  return (
    <CategoryBar label={<span>{label}{hard && <span className="ml-1 text-[11px] text-ink-400">hard limit</span>}</span>}
      value={value === null || value === undefined ? "—" : `${value.toFixed(unit === "%" ? 2 : 0)}${unit}`}
      right={`/ ${max}${unit}`} pct={pct} color={c} />
  );
}

export function ConnectionNote({ account }: { account: any }) {
  if (!account) return null;
  if (account.source === "alpaca_live") return <Badge tone="green">Alpaca paper · live {fmtTime(account.as_of)}</Badge>;
  if (account.source === "demo") return <Badge tone="blue">Demo · sample figures, not real</Badge>;
  if (account.source === "last_snapshot") return <Badge tone="amber">Broker not reachable · last snapshot {fmtTime(account.as_of)}</Badge>;
  return <Badge tone="red">Broker not connected · no account data</Badge>;
}
