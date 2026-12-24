"use client";

import { useEffect, useState } from "react";
import BuyerBrief from "./BuyerBrief";
import Cited, { Segment, ToolCall } from "@/components/Cited";
import { api, json } from "@/lib/api";
import { useCurrentUser } from "@/lib/auth";
import { useApi } from "@/lib/useApi";

type Head = { id: number; status: "queued" | "running" | "complete" | "failed"; created_at: string; error: string | null };
type List = { reports: (Head & { title: string | null })[]; weekly_limit: number | null; used: number };
type Report = Head & {
  progress: string;
  tool_calls: ToolCall[];
  content: {
    title: Segment[]; summary: Segment[]; unverified: number; notice?: string | null;
    sections: { heading: Segment[]; claims: { segments: Segment[]; citations: string[]; unverified: boolean }[] }[];
  } | null;
};

const POLL_MS = 2000;
const isActive = (r: Head) => r.status === "queued" || r.status === "running";
const formatTime = (iso: string) =>
  new Date(iso).toLocaleString("en-US", { month: "short", day: "numeric", year: "numeric", hour: "numeric", minute: "2-digit" });

export default function Reports() {
  const canGenerate = useCurrentUser().role !== "viewer";
  const { data: list, failed, setData: setList, reload } = useApi<List>("/reports");
  const [selected, setSelected] = useState<number | null>(null);
  const [starting, setStarting] = useState(false);
  const [error, setError] = useState("");

  const refresh = () => api<List>("/reports").then(setList);

  async function generate() {
    setStarting(true);
    setError("");
    try {
      const { job_id } = await api<{ job_id: number }>("/reports/generate", json({}));
      await refresh();
      setSelected(job_id);
    } catch (e) {
      setError((e as Error).message);
    }
    setStarting(false);
  }

  const busy = starting || list?.reports.some(isActive);
  const shown = selected ?? list?.reports[0]?.id;

  return (
    <div className="space-y-6 [overflow-wrap:anywhere]">
      <h1 className="font-display text-4xl font-bold">Reports</h1>
      <BuyerBrief />
      <section aria-labelledby="trend-heading" className="space-y-4">
        <div className="card flex flex-col md:flex-row md:items-start justify-between gap-4 p-4 sm:p-6">
          <div>
            <h2 id="trend-heading" className="font-display text-2xl font-bold">Trend reports</h2>
            <p className="text-sm text-ink/75 mt-1 max-w-xl">
              {list?.reports.length === 0
                ? (canGenerate ? "No saved trend reports yet. Generate your first weekly analysis after a watched store completes a collection." : "Your team has no saved trend reports yet.")
                : "Weekly analysis of the stores you watch. Select a figure to see its supporting data."}
            </p>
            <details className="text-sm text-ink/75">
              <summary className="cursor-pointer py-3 font-semibold">How advertised discounts are counted</summary>
              New reports calculate advertised discount shares over products with an available, positive price in a known currency.
            </details>
          </div>
          {list && <div className="md:shrink-0 md:text-right">
            {canGenerate && <button onClick={generate} disabled={busy} className="btn-accent min-h-11 w-full justify-center disabled:opacity-70">
              {busy ? "Generating…" : "Generate trend report"}
            </button>}
            {list.weekly_limit !== null && (
              <p className="text-sm text-ink/85 mt-2"><strong>{list.used} of {list.weekly_limit}</strong> used in the last 7 days</p>
            )}
          </div>}
        </div>
        {error && <p role="alert" className="text-sm text-red-700">{error}</p>}
        {failed ? <p role="alert">Unable to load trend reports. <button className="btn" onClick={reload}>Try again</button></p>
          : !list ? <p role="status">Loading trend reports…</p> : shown !== undefined && (
            <div className="grid grid-cols-1 lg:grid-cols-[16rem_minmax(0,1fr)] gap-6 items-start">
              <nav aria-label="Past reports" className="card divide-y divide-ink/10 max-h-60 lg:max-h-[70vh] overflow-y-auto">
                {list.reports.map((r) => (
                  <button key={r.id} onClick={() => setSelected(r.id)} aria-current={r.id === shown}
                    className={`block w-full p-4 text-left ${r.id === shown ? "bg-accent/10" : "hover:bg-paper"}`}>
                    <span className="block text-xs text-ink/75">{formatTime(r.created_at)}</span>
                    <span className="block text-sm font-semibold leading-snug">
                      {r.title?.replace(/\*\*/g, "") ?? (isActive(r) ? "Generating…" : "Not finished")}
                    </span>
                  </button>
                ))}
              </nav>
              <ReportView key={shown} id={shown} onFinished={refresh} />
            </div>
          )}
      </section>
    </div>
  );
}

function ReportView({ id, onFinished }: { id: number; onFinished: () => void }) {
  const { data: report, failed, setData } = useApi<Report>(`/reports/${id}`);

  // Each reply replaces `report`, which schedules the next request until the run ends.
  useEffect(() => {
    if (!report || !isActive(report)) return;
    let stopped = false;
    const timer = setTimeout(async () => {
      const next = await api<Report>(`/reports/${id}`).catch(() => ({ ...report }));
      if (stopped) return;
      setData(next);
      if (!isActive(next)) onFinished();
    }, POLL_MS);
    return () => { stopped = true; clearTimeout(timer); };
  }, [report]);

  if (failed) return <p role="alert">Unable to load this report.</p>;
  if (!report) return <p>Loading…</p>;
  if (isActive(report)) {
    return (
      <div role="status" className="card p-6 flex items-center gap-3 text-sm">
        <span className="h-3 w-3 rounded-full bg-accent animate-pulse" />
        {report.progress || "Working"}…
      </div>
    );
  }
  const { content, tool_calls: calls } = report;
  if (!content) return <p role="alert" className="card p-6 text-sm">{report.error || 'This report has no results.'}</p>;

  return (
    <article className="card min-w-0 p-4 sm:p-8 space-y-6">
      <header className="space-y-3">
        <div className="text-xs text-ink/75">{formatTime(report.created_at)}</div>
        <Cited as="h2" segments={content.title} calls={calls} className="font-display text-2xl sm:text-3xl font-bold" />
        <Cited segments={content.summary} calls={calls} className="leading-relaxed text-ink/80" />
        {content.notice && <p className="text-sm text-ink/75">{content.notice}</p>}
        {content.unverified > 0 && (
          <p className="text-sm text-red-600">
            Parts marked [unverified] are not backed by a query result. Do not rely on them.
          </p>
        )}
      </header>
      {content.sections.map((s, i) => (
        <section key={i} className="space-y-3">
          <Cited as="h3" segments={s.heading} calls={calls} className="text-lg font-bold" />
          {s.claims.map((c, j) => <Cited key={j} {...c} calls={calls} className="text-[15px] leading-relaxed" />)}
        </section>
      ))}
    </article>
  );
}
