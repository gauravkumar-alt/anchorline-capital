"use client";
import { useMemo, useState } from "react";
import data from "../lib/test-cases.json";
import { Badge, Card, Kpi } from "./ui";

type Case = (typeof data.cases)[number];
const RESULTS = ["PASS", "PENDING", "NOT RUN", "IN PROGRESS", "FAIL"] as const;
const TONE: Record<string, "green" | "amber" | "slate" | "blue" | "red"> = {
  PASS: "green", PENDING: "amber", "NOT RUN": "slate", "IN PROGRESS": "blue", FAIL: "red",
};
const LABEL: Record<string, string> = {
  PASS: "Pass", PENDING: "Pending", "NOT RUN": "Not run", "IN PROGRESS": "In progress", FAIL: "Fail",
};

function runTime(iso: string) {
  const d = new Date(iso);
  return d.toLocaleString("en-IN", { timeZone: "Asia/Kolkata", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit", hour12: false }) + " IST";
}

export function TestCases() {
  const cases = data.cases as Case[];
  const [result, setResult] = useState<string>("All");
  const [area, setArea] = useState<string>("All");
  const [q, setQ] = useState("");
  const [open, setOpen] = useState<string | null>(null);

  const areas = useMemo(() => ["All", ...Array.from(new Set(cases.map((c) => c.area)))], [cases]);
  const count = (r: string) => cases.filter((c) => c.result === r).length;
  const shown = cases.filter((c) =>
    (result === "All" || c.result === result) &&
    (area === "All" || c.area === area) &&
    (!q || `${c.id} ${c.test} ${c.requirement} ${c.evidence}`.toLowerCase().includes(q.toLowerCase())));
  const auto = cases.filter((c) => c.type === "Automated").length;

  return (
    <div className="space-y-4">
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-5">
        <Kpi label="Test cases" value={cases.length} sub={`${auto} automated · ${cases.length - auto} live checks`} />
        <Kpi label="Pass" value={count("PASS")} tone="text-emerald-700" sub={`${Math.round((count("PASS") / cases.length) * 100)}% of cases`} />
        <Kpi label="Pending / not run" value={count("PENDING") + count("NOT RUN")} tone="text-amber-700" sub="See notes on each case" />
        <Kpi label="In progress" value={count("IN PROGRESS")} tone="text-blue-700" sub="Pilot goal, ends 18 Dec" />
        <Kpi label="Automated tests" value={`${data.automated_total - data.automated_failed}/${data.automated_total}`}
          tone={data.automated_failed ? "text-rose-700" : "text-emerald-700"} sub={`Last run ${runTime(data.run_at)}`} />
      </div>

      <Card title="Test cases" right="Click a row for steps and evidence" pad={false}>
        <div className="flex flex-wrap items-center gap-2 px-6 pt-4">
          {["All", ...RESULTS.filter((r) => count(r) > 0)].map((r) => (
            <button key={r} onClick={() => setResult(r)}
              className={`rounded-full px-3 py-1.5 text-[12px] font-medium transition ${result === r ? "bg-ink-950 text-white" : "bg-white/80 text-ink-700 hover:bg-white"}`}>
              {r === "All" ? `All ${cases.length}` : `${LABEL[r]} ${count(r)}`}
            </button>
          ))}
          <select value={area} onChange={(e) => setArea(e.target.value)} aria-label="Filter by area"
            className="rounded-full border border-white bg-white/80 px-3 py-1.5 text-[12px] text-ink-700">
            {areas.map((a) => <option key={a} value={a}>{a === "All" ? "All areas" : a}</option>)}
          </select>
          <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search tests"
            className="ml-auto w-full rounded-full border border-white bg-white/80 px-3.5 py-1.5 text-[12px] text-ink-800 placeholder:text-ink-400 sm:w-56" />
        </div>
        <div className="mt-3 overflow-x-auto px-4 pb-4">
          <table className="w-full text-left text-[13px]">
            <thead>
              <tr className="text-[12px] text-ink-400">
                <th className="px-2 py-2 font-medium">ID</th>
                <th className="px-2 py-2 font-medium">Area</th>
                <th className="px-2 py-2 font-medium">Test case</th>
                <th className="hidden px-2 py-2 font-medium md:table-cell">Requirement</th>
                <th className="px-2 py-2 font-medium">Type</th>
                <th className="px-2 py-2 font-medium">Result</th>
              </tr>
            </thead>
            <tbody>
              {shown.map((c) => (
                <FragmentRow key={c.id} c={c} open={open === c.id} onToggle={() => setOpen(open === c.id ? null : c.id)} />
              ))}
            </tbody>
          </table>
          {!shown.length && <div className="py-8 text-center text-[13px] text-ink-500">No test cases match these filters.</div>}
        </div>
      </Card>
      <p className="px-1 text-[12px] text-ink-500">
        Automated results come from the full backend test run ({data.automated_total} tests, fakes for Alpaca, Gemini and Gmail).
        Live checks were made on the deployed system. The same cases are in docs/Anchorline_Test_Cases.xlsx.
      </p>
    </div>
  );
}

function FragmentRow({ c, open, onToggle }: { c: Case; open: boolean; onToggle: () => void }) {
  return (
    <>
      <tr onClick={onToggle} className="cursor-pointer border-t border-ink-100/70 align-top hover:bg-white/60">
        <td className="num whitespace-nowrap px-2 py-2.5 text-ink-500">{c.id}</td>
        <td className="whitespace-nowrap px-2 py-2.5 text-ink-600">{c.area}</td>
        <td className="px-2 py-2.5 font-medium text-ink-900">{c.test}</td>
        <td className="hidden px-2 py-2.5 text-ink-600 md:table-cell">{c.requirement}</td>
        <td className="whitespace-nowrap px-2 py-2.5 text-ink-600">{c.type}</td>
        <td className="px-2 py-2.5"><Badge tone={TONE[c.result] || "slate"}>{LABEL[c.result] || c.result}</Badge></td>
      </tr>
      {open && (
        <tr className="bg-white/50">
          <td colSpan={6} className="px-4 pb-4 pt-1">
            <dl className="grid gap-x-6 gap-y-2 text-[12.5px] md:grid-cols-2">
              <div><dt className="text-ink-400">Steps</dt><dd className="text-ink-800">{c.steps}</dd></div>
              <div><dt className="text-ink-400">Expected result</dt><dd className="text-ink-800">{c.expected}</dd></div>
              <div className="md:col-span-2"><dt className="text-ink-400">Evidence</dt><dd className="break-words font-mono text-[12px] text-ink-700">{c.evidence}</dd></div>
              {c.notes && <div className="md:col-span-2"><dt className="text-ink-400">Notes</dt><dd className="text-ink-800">{c.notes}</dd></div>}
            </dl>
          </td>
        </tr>
      )}
    </>
  );
}
