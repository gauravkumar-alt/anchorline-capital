"use client";
import { FormEvent, useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { ROLE_HOME, api, setSession } from "@/lib/api";

export default function Login() {
  const router = useRouter();
  const [username, setU] = useState("");
  const [password, setP] = useState("");
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => {  // sign-in switched off on the backend: go to the view picker
    api<{ login_required: boolean }>("/api/access").then((r) => { if (!r.login_required) router.replace("/"); }).catch(() => {});
  }, [router]);
  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true); setErr(null);
    try {
      const r = await api<{ token: string; role: keyof typeof ROLE_HOME; display_name: string }>("/api/auth/login", {
        method: "POST", body: JSON.stringify({ username, password }) });
      setSession({ token: r.token, role: r.role, name: r.display_name });
      router.replace(ROLE_HOME[r.role]);
    } catch (e: any) { setErr(e.message || "Sign-in failed"); } finally { setBusy(false); }
  }
  return (
    <div className="flex min-h-screen items-center justify-center p-6">
      <form onSubmit={submit} className="glass w-full max-w-sm rounded-card border border-white p-8 shadow-soft">
        <div className="text-[15px] font-semibold tracking-wide text-ink-900">ANCHORLINE CAPITAL</div>
        <div className="mt-0.5 text-xs text-ink-500">Autonomous news-driven paper trading · Alpaca Paper only</div>
        <label className="mt-6 block text-xs font-medium text-ink-700">Username</label>
        <input value={username} onChange={(e) => setU(e.target.value)} autoComplete="username"
          className="mt-1 w-full rounded-2xl border border-white bg-white/80 px-4 py-2.5 text-sm focus:border-ink-400 focus:outline-none" />
        <label className="mt-4 block text-xs font-medium text-ink-700">Password</label>
        <input type="password" value={password} onChange={(e) => setP(e.target.value)} autoComplete="current-password"
          className="mt-1 w-full rounded-2xl border border-white bg-white/80 px-4 py-2.5 text-sm focus:border-ink-400 focus:outline-none" />
        {err && <div className="mt-3 rounded bg-rose-50 px-3 py-2 text-xs text-rose-800">{err}</div>}
        <button disabled={busy} className="mt-6 w-full rounded-full bg-ink-950 py-2.5 text-sm font-medium text-white hover:bg-ink-800 disabled:opacity-60">
          {busy ? "Signing in…" : "Sign in"}
        </button>
        <p className="mt-4 text-[11px] leading-relaxed text-ink-500">Access is role-based and enforced by the backend: Investment Head, Family Representative, or Owner.</p>
      </form>
    </div>
  );
}
