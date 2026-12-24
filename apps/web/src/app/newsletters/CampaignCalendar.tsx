import Link from "next/link";
import { useState } from "react";
import { useApi } from "@/lib/useApi";

const labels = {
  discounts: "Advertised savings", codes: "Codes", shipping: "Shipping", windows: "Timing mentioned",
  markets: "Market signals", membership: "Eligibility", exclusions: "Exclusions",
  categories: "Category or selection", sitewide: "Sitewide language",
};
type Terms = Record<keyof typeof labels, string[]>;
type Message = { id: number; subject: string; received_at: string };
type Campaign = { brand: string; day: string; terms: Terms; warnings: string[]; messages: Message[] };
type Sender = { brand: string; campaigns: number; messages: number; promotional: number };
type Calendar = { days: number; items: Campaign[]; senders: Sender[] };
type Change = {
  id: number; title: string; variant: number; size?: string; color?: string;
  currency: string; canonical_url: string; start: string; end: string; old: string; new: string;
};
type Evidence = {
  body: string; terms: Terms; warnings: string[];
  prices: { state: "market" | "link" | "history" | "compared"; comparisons?: number; changes: Change[] };
};

function Detail({ id }: { id: number }) {
  const { data, failed, reload } = useApi<Evidence>(`/campaigns/${id}`);
  if (failed) return <button className="btn" onClick={reload}>Retry campaign details</button>;
  if (!data) return <p role="status">Loading evidence…</p>;
  const { prices, terms } = data;
  return (
    <div className="space-y-4">
      <dl className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
        {(Object.keys(labels) as (keyof Terms)[]).map(key => (
          <div key={key}>
            <dt className="text-ink/65">{labels[key]}</dt>
            <dd className="font-medium">{terms[key].join(" · ") || "Not detected"}</dd>
          </div>
        ))}
      </dl>
      <p className="text-ink/70">Text rules can miss conditions. Dates and relative timing follow the message wording. {data.warnings.join(" ")}</p>
      <section className="border-y border-ink/10 py-4 space-y-2">
        <h4 className="font-semibold">Observed prices · within two UTC days of receipt</h4>
        <p>{{
          market: "No unambiguous market check available.",
          link: "No exact product link matched a verified market on an active watchlist.",
          history: "No consecutive complete dates with eligible prices for the same linked variant.",
          compared: `${prices.comparisons} daily comparisons of the same in-stock variant. ${prices.changes.length ? "Showing up to 10 changes. Timing is a coincidence and cannot confirm an offer or its effect." : "No changes observed in those comparisons."}`,
        }[prices.state]}</p>
        {prices.changes.map(c => (
          <div key={c.variant + c.end}>
            <Link className="underline font-medium" href={`/product/${c.id}`}>{c.title}</Link>
            {" · "}{c.canonical_url} · Variant {c.variant} {c.color} {c.size}
            <p className="tabular-nums">{c.start} · {c.currency} {c.old} → {c.end} · {c.currency} {c.new}</p>
          </div>
        ))}
      </section>
      <details>
        <summary className="cursor-pointer font-medium">Source message</summary>
        <p className="whitespace-pre-wrap pt-3 leading-6">{data.body || "No message body saved."}</p>
      </details>
    </div>
  );
}

function Offer({ item }: { item: Campaign }) {
  const [selected, select] = useState(item.messages[0]);
  const [open, setOpen] = useState(false);
  const { terms, messages } = item;
  return (
    <article className="min-w-0 [overflow-wrap:anywhere]">
      <button className="p-5 w-full text-left flex items-center gap-4 hover:bg-ink/[.02]"
        aria-expanded={open} onClick={() => setOpen(!open)}>
        <span className="flex-1 min-w-0 space-y-1">
          <span className="flex flex-wrap items-center gap-2">
            <strong>{item.brand}</strong>
            <span className="chip">{terms.discounts[0] || terms.shipping[0] || terms.codes[0] || "Possible offer"}</span>
            {item.warnings.length > 0 && <span className="text-xs text-ink/70">Check terms</span>}
            <span className="ml-auto text-xs">{messages.length} {messages.length === 1 ? "message" : "messages"}</span>
          </span>
          <span className="block">{messages[0].subject || "(No subject)"}</span>
        </span>
        <span aria-hidden>{open ? "−" : "+"}</span>
      </button>
      {open && <div className="space-y-4 px-5 pb-5">
        <div className="space-y-2" role="group" aria-label="Source newsletters">
          {messages.map(m => (
            <button key={m.id} aria-pressed={selected.id === m.id} onClick={() => select(m)}
              className="block text-left rounded-lg border border-ink/15 p-3 aria-pressed:bg-ink/5 aria-pressed:border-ink">
              {m.received_at.slice(0, 16).replace("T", " ")} UTC · {m.subject || "(No subject)"}
            </button>
          ))}
        </div>
        <Detail key={selected.id} id={selected.id} />
      </div>}
    </article>
  );
}

function Agenda({ month }: { month: string }) {
  const { data, failed, reload } = useApi<Calendar>(`/campaigns?month=${month}`);
  const [brand, setBrand] = useState("");
  if (failed) return <button className="btn" onClick={reload}>Retry calendar</button>;
  if (!data) return <p role="status">Loading campaigns…</p>;
  const senders = data.senders.filter(s => !brand || s.brand === brand);
  const items = data.items.filter(i => !brand || i.brand === brand);
  const days = Array.from(new Set(items.map(i => i.day)));
  const total = senders.reduce((sum, s) => sum + s.messages, 0);
  const promotional = senders.reduce((sum, s) => sum + s.promotional, 0);
  return <>
    <div className="card p-5 space-y-3">
      <label className="block max-w-sm font-medium">Sender
        <select className="field" value={brand} onChange={e => setBrand(e.target.value)}>
          <option value="">All senders</option>
          {data.senders.map(s => <option key={s.brand} value={s.brand}>{s.brand} · {s.campaigns} campaigns</option>)}
        </select>
      </label>
      <p aria-live="polite"><strong className="text-lg">{items.length} estimated campaigns</strong> in {data.days} calendar days · {promotional} of {total} saved messages flagged as promotional</p>
      <p className="text-ink/70">Grouped by sender and matching offer terms within seven days starting at first receipt. Weak matches also require the same subject. Groups reset monthly. Inbox coverage may be incomplete.</p>
    </div>
    {!items.length && <p>{total ? "No promotional signals detected for this selection." : "No saved newsletters this month. Try another month."}</p>}
    {days.map(day => (
      <section key={day} className="space-y-2">
        <h3 className="font-semibold"><time dateTime={day}>{new Date(day).toLocaleDateString("en-US", {
          timeZone: "UTC", weekday: "long", month: "short", day: "numeric",
        })}</time></h3>
        <div className="card divide-y divide-ink/10">
          {items.filter(i => i.day === day).map(i => <Offer key={i.messages[0].id} item={i} />)}
        </div>
      </section>
    ))}
  </>;
}

export default function CampaignCalendar() {
  const [month, setMonth] = useState(() => new Date().toISOString().slice(0, 7));
  return (
    <section className="space-y-5 text-sm">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="font-display text-2xl font-bold">Campaign calendar</h2>
          <p className="text-ink/70">By first message received this month, in UTC. Offer dates may differ.</p>
        </div>
        <label className="font-medium">Receipt month
          <input className="field" type="month" value={month} onChange={e => setMonth(e.target.value)} />
        </label>
      </div>
      {/^[0-9]{4}-(0[1-9]|1[0-2])$/.test(month) ? <Agenda key={month} month={month} /> : <p>Choose a month (YYYY-MM).</p>}
    </section>
  );
}
