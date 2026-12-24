"use client";

import { useApi } from "@/lib/useApi";
import Link from "next/link";
import { useState } from "react";
import PdfButton from "@/components/PdfButton";

type Report = { id: number; title: string; kind: string; season: string; summary: string; body: string };

export default function Trends() {
  const [tab, setTab] = useState<"industry" | "social">("industry");
  const { data: reports, failed } = useApi<Report[]>("/trends");
  const [open, setOpen] = useState<Report | null>(null);

  if (failed) return <p role="alert">Unable to load data.</p>;
  if (!reports) return <p>Loading…</p>;

  const shown = reports.filter((r) => r.kind === tab || r.season === "Generated");

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <h1 className="font-display text-4xl font-bold">Trend Inspiration</h1>
        <Link href="/reports" className="btn-accent">✦ AI reports</Link>
      </div>

      <div className="flex gap-6 border-b border-ink/10 text-sm font-semibold uppercase tracking-wide">
        {(["industry", "social"] as const).map((t) => (
          <button
            key={t}
            onClick={() => setTab(t)}
            className={`pb-3 ${tab === t ? "border-b-2 border-ink" : "text-ink/40"}`}
          >
            {t === "industry" ? "Industry report" : "Social trend"}
          </button>
        ))}
      </div>

      {!shown.length && <div className="card p-6 space-y-3">
        <h2 className="font-semibold text-lg">No {tab} trends published yet</h2>
        <p className="text-sm text-ink/70">Explore your own watchlist in Reports. Once stores have been collected, try a report on new arrivals and markdowns.</p>
        <Link href="/reports" className="btn">Open reports →</Link>
      </div>}
      <div className="grid grid-cols-3 gap-4">
        {shown.map((r) => (
          <div key={r.id} className="card p-5 space-y-2 hover:shadow-md transition-shadow">
            <div className="text-xs uppercase tracking-wide text-ink/40">{r.season}</div>
            <div className="font-semibold leading-snug">{r.title}</div>
            <p className="text-sm text-ink/60">{r.summary}</p>
            <div className="flex items-center gap-3 mt-2">
              <button onClick={() => setOpen(r)} className="btn !px-3 !py-1.5">View detail</button>
              <PdfButton path={`/trends/${r.id}/pdf`} />
            </div>
          </div>
        ))}
      </div>

      {open && (
        <div className="fixed inset-0 bg-ink/40 grid place-items-center p-8" onClick={() => setOpen(null)}>
          <div className="card max-w-2xl w-full p-8 max-h-[80vh] overflow-auto" onClick={(e) => e.stopPropagation()}>
            <h2 className="font-display text-2xl font-bold mb-2">{open.title}</h2>
            <p className="text-sm text-ink/50 mb-4">{open.summary}</p>
            <div className="whitespace-pre-wrap text-sm leading-relaxed">{open.body || "No body yet — generate a live report."}</div>
          </div>
        </div>
      )}
    </div>
  );
}
