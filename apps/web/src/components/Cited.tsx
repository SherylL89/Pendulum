"use client";

import { useState } from "react";
import { formatDate } from "@/lib/signals";

export type Segment = { text: string; ref?: string; unverified?: boolean };
type Value = string | number | boolean;
type Row = { id: string } & Record<string, Value>;
export type ToolCall = {
  id: string; tool: string; query?: string; error?: string; note?: string; rows?: Row[];
  sources?: { id: number; url: string; first_on: string; last_on: string }[];
  date_range?: { start: string; end: string } | null;
};

const GROUPS = [["r", "Results"], ["d", "By day"], ["total", "Totals"], ["period", "Period"]] as const;
const label = (name: string) => name.replace(/_on$/, " date").replace(/_/g, " ").replace(/ pct$/, " %");

function show(field: string, value: Value | undefined) {
  if (value === undefined) return "–";
  if (typeof value === "boolean") return value ? "yes" : "no";
  if (typeof value === "string") return field.endsWith("_on") ? formatDate(value) : value;
  return value.toLocaleString("en-US", { maximumFractionDigits: 2 }) + (field.endsWith("_pct") ? "%" : "");
}

function Evidence({ call, cited }: { call: ToolCall; cited?: string }) {
  const [, rowId, field] = cited?.split(".") ?? [];
  return (
    <div className="space-y-3">
      <div>
        <div className="font-semibold">{call.query}</div>
        <div className="text-xs text-ink/60">
          {call.date_range && `${formatDate(call.date_range.start)} to ${formatDate(call.date_range.end)}. `}
          {call.note}
        </div>
      </div>
      {GROUPS.map(([prefix, title]) => {
        const rows = (call.rows ?? []).filter((r) => r.id.replace(/(\d+|_.*)$/, "") === prefix);
        if (!rows.length) return null;
        const columns = Array.from(new Set(rows.flatMap(Object.keys))).filter((c) => c !== "id" && !c.endsWith("_id"));
        return (
          <div key={prefix} className="max-h-72 overflow-auto rounded-lg border border-ink/10 bg-white">
            <table className="w-full text-xs">
              <caption className="sr-only">{title}</caption>
              <thead>
                <tr className="text-left text-ink/60">
                  {columns.map((c) => <th key={c} scope="col" className="px-3 py-2 font-medium whitespace-nowrap">{label(c)}</th>)}
                </tr>
              </thead>
              <tbody>
                {rows.map((r) => (
                  <tr key={r.id} className={`border-t border-ink/10 ${r.id === rowId ? "bg-accent/10" : ""}`}>
                    {columns.map((c) => (
                      <td key={c} className={`px-3 py-2 align-top ${
                        r.id === rowId && c === field ? "font-bold outline outline-2 -outline-offset-2 outline-accent" : ""}`}>
                        {show(c, r[c])}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        );
      })}
      {!!call.sources?.length && (
        <ul className="text-xs text-ink/60">
          {call.sources.map((s) => (
            <li key={s.id}>
              Source: <a className="underline" href={s.url} target="_blank" rel="noreferrer">{s.url}</a>, collected{" "}
              {formatDate(s.first_on)} to {formatDate(s.last_on)}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

/** Report text. Its figures and citation marks open the tool results they come from. */
export default function Cited({ segments, citations = [], unverified, calls, as: Tag = "p", className }: {
  segments: Segment[]; citations?: string[]; unverified?: boolean; calls: ToolCall[];
  as?: "p" | "h2" | "h3"; className?: string;
}) {
  const [open, setOpen] = useState<string | null>(null);   // "c1" or "c1.r2.field"
  const call = calls.find((c) => c.id === open?.split(".")[0]);
  const toggle = (target: string) => setOpen(open === target ? null : target);

  let bold = false;   // ** may open in one segment and close in another
  const content = segments.map((s, i) => {
    if (s.ref) {
      const ref = s.ref;
      return (
        <button key={i} type="button" onClick={() => toggle(ref)} aria-expanded={open === ref} title="Show the data"
          className={`underline decoration-dotted underline-offset-4 hover:text-accentDark ${bold ? "font-bold" : ""} ${
            open === ref ? "text-accentDark" : ""}`}>
          {s.text}
        </button>
      );
    }
    const parts = s.text.split("**").map((part, j) => {
      if (j) bold = !bold;
      return bold ? <strong key={j}>{part}</strong> : part;
    });
    return <span key={i}>{parts}{s.unverified && <Unverified />}</span>;
  });

  return (
    <div>
      <Tag className={className}>
        {content}
        {unverified && <Unverified />}
        {citations.map((id) => (
          <button key={id} type="button" onClick={() => toggle(id)} aria-expanded={open === id}
            aria-label={`Evidence ${id.slice(1)}`}
            className={`ml-1 align-super text-[11px] font-semibold hover:underline ${
              call?.id === id ? "text-ink" : "text-accentDark"}`}>
            [{id.slice(1)}]
          </button>
        ))}
      </Tag>
      {call && (
        <div className="mt-3 mb-2 rounded-xl border border-ink/10 bg-paper p-4 text-sm">
          <Evidence call={call} cited={open ?? undefined} />
          <button type="button" onClick={() => setOpen(null)} className="mt-3 text-xs underline">Hide evidence</button>
        </div>
      )}
    </div>
  );
}

const Unverified = () => (
  <span className="ml-1 text-xs font-semibold text-red-600" title="Not backed by a query result">[unverified]</span>
);
