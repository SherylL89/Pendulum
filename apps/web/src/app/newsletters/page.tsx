"use client";

import { useState } from "react";
import PdfButton from "@/components/PdfButton";
import { post } from "@/lib/api";
import { useApi } from "@/lib/useApi";
import CampaignCalendar from "./CampaignCalendar";
import InboxControls from "./InboxControls";
import { useCurrentUser } from "@/lib/auth";

type Message = { id: number; brand: string; subject: string; kind: string; received_at: string; read: boolean };
type Inbox = { brands: string[]; kinds: string[]; items: Message[]; has_more: boolean };
const empty = { brand: "", kind: "", start: "", end: "", search: "" };

function Content({ id }: { id: number }) {
  const { data, failed, reload } = useApi<{ body: string }>(`/newsletters/${id}`);
  return (
    <div className="px-5 pb-5 space-y-4">
      {failed ? <button className="btn" onClick={reload}>Retry loading message</button> :
        <p className="whitespace-pre-wrap break-words text-sm leading-6">{data ? data.body || "No message text available." : "Loading…"}</p>}
      <PdfButton path={`/newsletters/${id}/pdf`} />
    </div>
  );
}

export default function Newsletters() {
  const user = useCurrentUser();
  const [calendar, setCalendar] = useState(false);
  const [filters, setFilters] = useState(empty);
  const [offset, setOffset] = useState(0);
  const [open, setOpen] = useState<number>();
  const query = new URLSearchParams({ offset: String(offset) });
  Object.entries(filters).forEach(([key, value]) => { if (value) query.set(key, value); });
  const { data, failed, reload, setData } = useApi<Inbox>(`/newsletters?${query}`);

  function update(next: typeof empty) {
    setOffset(0);
    setOpen(undefined);
    setFilters(next);
  }
  function toggle(message: Message) {
    setOpen(open === message.id ? undefined : message.id);
    if (open !== message.id && !message.read) {
      post(`/newsletters/${message.id}/read`).then(result => {
        if (!result) return;
        setData(d => d && ({ ...d, items: d.items.map(m => m.id === message.id ? { ...m, read: true } : m) }));
        window.dispatchEvent(new Event("newsletter-read"));
      });
    }
  }

  return (
    <div className="space-y-6">
      <h1 className="font-display text-4xl font-bold">Newsletters</h1>
      <div className="flex flex-wrap gap-2" role="group" aria-label="Newsletter view">
        <button className={calendar ? "btn" : "btn-accent"} aria-pressed={!calendar} onClick={() => setCalendar(false)}>Inbox</button>
        <button className={calendar ? "btn-accent" : "btn"} aria-pressed={calendar} onClick={() => setCalendar(true)}>Campaign calendar</button>
      </div>
      {calendar ? <CampaignCalendar /> : <>
      {user.role === "admin" && <InboxControls refresh={() => {
        setOffset(0);
        setOpen(undefined);
        reload();
        window.dispatchEvent(new Event("newsletter-read"));
      }} />}
      <div className="card p-5 space-y-4 text-sm font-medium">
        <input type="search" className="field" aria-label="Search subject and content" placeholder="Search subjects and message content…"
          value={filters.search} onChange={e => update({ ...filters, search: e.target.value })} />
        <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
          {(["brand", "kind"] as const).map(key => (
            <label key={key}>{key === "brand" ? "Sender" : "Classification"}
              <select className="field" value={filters[key]} onChange={e => update({ ...filters, [key]: e.target.value })}>
                <option value="">All</option>
                {(key === "brand" ? data?.brands : data?.kinds)?.map(v => <option key={v}>{v}</option>)}
                {!data && filters[key] && <option>{filters[key]}</option>}
              </select>
            </label>
          ))}
          {(["start", "end"] as const).map(key => (
            <label key={key}>{key === "start" ? "From" : "Through"} (UTC)
              <input type="date" className="field" value={filters[key]} onChange={e => update({ ...filters, [key]: e.target.value })} />
            </label>
          ))}
        </div>
        <button className="underline" onClick={() => update(empty)}>Clear filters</button>
      </div>
      {filters.end && filters.start > filters.end ? <p role="alert">Choose an end date on or after the start date.</p> :
        failed ? <button className="btn" onClick={reload}>Retry loading newsletters</button> :
        !data ? <p>Loading newsletters…</p> : !data.items.length ? data.brands.length ? <p>No matches. Try clearing your filters.</p> :
        <div className="card p-6 space-y-2">
          <h2 className="font-semibold text-lg">Track campaigns in your inbox</h2>
          <p className="text-sm text-ink/70">No newsletters yet. The calendar analyzes saved messages separately from store refreshes.</p>
        </div> :
        <div className="card divide-y divide-ink/10">
          {data.items.map(m => (
            <article key={m.id}>
              <button className="w-full text-left p-5 flex items-center gap-4 hover:bg-ink/[.02]" aria-expanded={open === m.id} onClick={() => toggle(m)}>
                <span className="min-w-0 flex-1 space-y-1">
                  <span className="flex flex-wrap gap-2 items-center text-sm">
                    {!m.read && <span className="rounded-full bg-accentDark w-2 h-2" aria-label="Unread" />}
                    <strong>{m.brand}</strong>
                    {m.kind && <span className="chip">{m.kind}</span>}
                    <time className="ml-auto text-xs text-ink/60">{m.received_at.slice(0, 16).replace("T", " ")} UTC</time>
                  </span>
                  <span className={m.read ? "block break-words" : "block break-words font-semibold"}>{m.subject || "(No subject)"}</span>
                </span>
                <span aria-hidden>{open === m.id ? "−" : "+"}</span>
              </button>
              {open === m.id && <Content id={m.id} />}
            </article>
          ))}
        </div>}
      <div className="flex justify-between">
        {offset > 0 && <button className="btn" onClick={() => setOffset(offset - 60)}>Newer</button>}
        {data?.has_more && <button className="btn ml-auto" onClick={() => setOffset(offset + 60)}>Older</button>}
      </div>
      </>}
    </div>
  );
}
