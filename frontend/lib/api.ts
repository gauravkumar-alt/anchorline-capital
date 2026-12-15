"use client";

export const API_URL = (process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000").replace(/\/$/, "");

export type Role = "investment_head" | "family_rep" | "owner";
export const ROLE_HOME: Record<Role, string> = { investment_head: "/karthik", family_rep: "/family", owner: "/owner" };

export function getSession(): { token: string; role: Role; name: string } | null {
  if (typeof window === "undefined") return null;
  const raw = window.localStorage.getItem("anchorline.session");
  return raw ? JSON.parse(raw) : null;
}

export function setSession(s: { token: string; role: Role; name: string } | null) {
  if (s) window.localStorage.setItem("anchorline.session", JSON.stringify(s));
  else window.localStorage.removeItem("anchorline.session");
}

export class ApiError extends Error {
  constructor(public status: number, message: string) { super(message); }
}

export async function api<T = any>(path: string, init?: RequestInit): Promise<T> {
  const s = getSession();
  const res = await fetch(`${API_URL}${path}`, {
    ...init,
    headers: { "Content-Type": "application/json", ...(s ? { Authorization: `Bearer ${s.token}` } : {}), ...(init?.headers || {}) },
    cache: "no-store",
  });
  if (!res.ok) {
    let msg = res.statusText;
    try { msg = (await res.json()).detail || msg; } catch {}
    if (res.status === 401) setSession(null);
    throw new ApiError(res.status, msg);
  }
  return res.json();
}

export const fmtUsd = (v: number | null | undefined, d = 2) =>
  v === null || v === undefined || Number.isNaN(v) ? "—" : v.toLocaleString("en-US", { style: "currency", currency: "USD", minimumFractionDigits: d, maximumFractionDigits: d });
export const fmtPct = (v: number | null | undefined, d = 2) => (v === null || v === undefined || Number.isNaN(v) ? "—" : `${v >= 0 ? "" : ""}${v.toFixed(d)}%`);
export const fmtNum = (v: number | null | undefined, d = 2) => (v === null || v === undefined ? "—" : v.toLocaleString("en-US", { maximumFractionDigits: d }));
export const fmtTime = (iso: string | null | undefined) => {
  if (!iso) return "—";
  const dt = new Date(iso);
  return dt.toLocaleString("en-IN", { timeZone: "Asia/Kolkata", day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit", hour12: false }) + " IST";
};
export const signClass = (v: number | null | undefined) => (v === null || v === undefined ? "" : v > 0 ? "text-emerald-700" : v < 0 ? "text-rose-700" : "");
