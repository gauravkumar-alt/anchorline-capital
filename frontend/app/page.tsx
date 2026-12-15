"use client";
import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { ROLE_HOME, api, getSession } from "@/lib/api";
import { PALETTE, Pebbles, greeting } from "@/components/ui";

const VIEWS = [
  { href: "/karthik", color: PALETTE.tang, title: "Investment Head", who: "Karthik", text: "Trading desk: decisions, news analysis, risk, learning, configuration and operations." },
  { href: "/family", color: PALETTE.blush, title: "Family Representative", who: "Family view", text: "The family's share of the portfolio, transactions and performance." },
  { href: "/owner", color: PALETTE.sage, title: "Owner", who: "Mr Anand", text: "Firm-level summary: equity, returns, risk status and progress." },
];

export default function Home() {
  const router = useRouter();
  const [open, setOpen] = useState<boolean | null>(null);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => {
    api<{ login_required: boolean }>("/api/access")
      .then((r) => {
        if (r.login_required) { const s = getSession(); router.replace(s ? ROLE_HOME[s.role] : "/login"); }
        else setOpen(true);
      })
      .catch(() => setErr("The Anchorline backend is not reachable right now."));
  }, [router]);
  if (err) return <div className="flex min-h-screen items-center justify-center text-sm text-ink-600">{err}</div>;
  if (!open) return null;
  return (
    <div className="flex min-h-screen items-center justify-center p-6">
      <div className="w-full max-w-4xl">
        <div className="glass flex flex-col items-center gap-6 rounded-card border border-white px-8 py-10 shadow-soft md:flex-row md:justify-between">
          <div>
            <div className="flex items-center gap-2.5"><span className="grid h-9 w-9 place-items-center rounded-full bg-ink-950 text-[13px] font-bold text-white">A</span>
              <span className="text-[14px] font-semibold tracking-tight">Anchorline Capital</span></div>
            <h1 className="mt-5 text-[40px] font-bold leading-[1.05] tracking-tight md:text-[46px]">{greeting()}</h1>
            <p className="mt-3 text-[14px] text-ink-500">Autonomous news-driven paper trading · Alpaca Paper only · choose a view</p>
          </div>
          <Pebbles colors={[PALETTE.sand, PALETTE.tang, PALETTE.blush, PALETTE.sage]} />
        </div>
        <div className="mt-5 grid gap-5 sm:grid-cols-3">
          {VIEWS.map((v) => (
            <a key={v.href} href={v.href} className="glass group rounded-card border border-white p-6 shadow-soft transition hover:-translate-y-0.5 hover:bg-white">
              <span className="block h-2.5 w-10 rounded-full" style={{ background: v.color }} />
              <div className="mt-4 text-[17px] font-semibold tracking-tight">{v.title}</div>
              <div className="text-[13px] text-ink-500">{v.who}</div>
              <p className="mt-3 text-[13px] leading-relaxed text-ink-600">{v.text}</p>
              <div className="mt-5 inline-flex rounded-full bg-ink-950 px-4 py-2 text-[12px] font-medium text-white">Open</div>
            </a>
          ))}
        </div>
      </div>
    </div>
  );
}
