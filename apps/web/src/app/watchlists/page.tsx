"use client";

import { FormEvent, useState } from "react";
import RefreshStores from "@/components/RefreshStores";
import UpgradePrompt from "@/components/UpgradePrompt";
import { api, json, PlanLimitError, request } from "@/lib/api";
import { useCurrentUser } from "@/lib/auth";
import { formatDate } from "@/lib/signals";
import { useApi } from "@/lib/useApi";

type Source = {
  id: number; url: string; status: string; last_success: string | null; overdue: boolean;
  last_run: { observed_on: string; status: "success" | "partial" | "failed"; items_found: number } | null;
};
type Watchlist = { id: number; name: string; active: boolean; sources: Source[] };

const message = (err: unknown) => err instanceof Error ? err.message : "Please try again.";
const storeName = (url: string) => url.replace(/^https:\/\//, "");

export default function Watchlists() {
  const canEdit = useCurrentUser().role !== "viewer";
  const { data: lists, failed, setData, reload } = useApi<Watchlist[]>("/watchlists");
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function create(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      const created = await api<Watchlist>("/watchlists", json({ name: name.trim() }));
      setData((current) => [...(current ?? []), created]);
      setName("");
    } catch (err) {
      setError(message(err));
    } finally {
      setBusy(false);
    }
  }

  const setSources = (id: number, change: (sources: Source[]) => Source[]) =>
    setData((current) => current?.map((w) => w.id === id ? { ...w, sources: change(w.sources) } : w));

  return (
    <div className="max-w-4xl space-y-6">
      <div>
        <h1 className="font-display text-4xl font-bold">Watchlists</h1>
        <p className="mt-2 text-sm text-ink/60 max-w-2xl">
          The stores you track. Your dashboard, signals and digests cover every store listed here, with one snapshot per day. Refreshing again updates today’s snapshot.
        </p>
      </div>

      {lists?.some(w => w.active && w.sources.length > 0) && <RefreshStores onFinish={reload} />}
      {failed && <p role="alert">Unable to load data.</p>}
      {!lists && !failed && <p className="text-sm text-ink/60">Loading watchlists…</p>}
      {lists?.length === 0 && (
        <p className="card p-8 text-sm">
          {canEdit ? "You have no watchlists yet. Create one below, then add stores to it." : "Your team has no watchlists yet."}
        </p>
      )}
      {lists?.map((w) => <WatchlistCard key={w.id} list={w} canEdit={canEdit}
        onChange={(change) => setSources(w.id, change)} />)}

      {lists && canEdit && (
        <form className="flex flex-wrap items-end gap-2" onSubmit={create}>
          <label className="flex-1 min-w-60 text-sm font-semibold">New watchlist
            <input className="field" required maxLength={120} pattern=".*\S.*" value={name}
              placeholder="Contemporary womenswear" onChange={(e) => setName(e.target.value)} />
          </label>
          <button disabled={busy} className="btn !py-3 disabled:opacity-50">Create watchlist</button>
          {error && <p role="alert" className="w-full text-sm text-red-700">{error}</p>}
        </form>
      )}
    </div>
  );
}

function WatchlistCard({ list, canEdit, onChange }: {
  list: Watchlist; canEdit: boolean; onChange: (change: (sources: Source[]) => Source[]) => void;
}) {
  const [url, setUrl] = useState("");
  const [checking, setChecking] = useState(false);
  const [removing, setRemoving] = useState<number>();
  const [result, setResult] = useState<{ ok: boolean; text: string }>();
  const [limit, setLimit] = useState("");

  async function add(event: FormEvent) {
    event.preventDefault();
    setChecking(true);
    setResult(undefined);
    setLimit("");
    try {
      const source = await api<Source>(`/watchlists/${list.id}/sources`, json({ url: url.trim() }));
      onChange((sources) => [...sources, source].sort((a, b) => a.url.localeCompare(b.url)));
      setUrl("");
      setResult({ ok: true, text: `${storeName(source.url)} is trackable and was added.` });
    } catch (err) {
      if (err instanceof PlanLimitError) setLimit(err.message);
      else setResult({ ok: false, text: message(err) });
    } finally {
      setChecking(false);
    }
  }

  async function remove(source: Source) {
    if (!confirm(`Stop tracking ${storeName(source.url)} in “${list.name}”?`)) return;
    setRemoving(source.id);
    setResult(undefined);
    setLimit("");
    try {
      await request(`/watchlists/${list.id}/sources/${source.id}`, { method: "DELETE" });
      onChange((sources) => sources.filter((s) => s.id !== source.id));
    } catch (err) {
      setResult({ ok: false, text: message(err) });
    } finally {
      setRemoving(undefined);
    }
  }

  return (
    <section className="card" aria-label={list.name}>
      <div className="flex items-baseline gap-3 px-5 pt-5 pb-3">
        <h2 className="text-xl font-semibold break-words min-w-0">{list.name}</h2>
        <span className="text-sm text-ink/60 shrink-0">
          {list.sources.length} {list.sources.length === 1 ? "store" : "stores"}{!list.active && ", paused"}
        </span>
      </div>
      {list.sources.length === 0 && <p className="px-5 pb-5 text-sm text-ink/60">No stores yet.</p>}
      <ul className="divide-y divide-ink/10">
        {list.sources.map((s) => (
          <li key={s.id} className="flex flex-wrap items-center gap-x-4 gap-y-2 px-5 py-4">
            <div className="min-w-0 flex-1">
              <a href={s.url} target="_blank" rel="noreferrer" className="font-medium break-all hover:underline">{storeName(s.url)}</a>
              <Health source={s} />
            </div>
            {canEdit && (
              <button onClick={() => remove(s)} disabled={removing === s.id} aria-label={`Remove ${storeName(s.url)}`}
                className="text-sm text-ink/60 hover:text-red-700 disabled:opacity-50">Remove</button>
            )}
          </li>
        ))}
      </ul>
      {canEdit && (
        <form onSubmit={add} className="border-t border-ink/10 p-5 flex flex-wrap items-end gap-2">
          <label className="flex-1 min-w-60 text-sm font-semibold">Add a store
            <input className="field" required maxLength={2000} value={url} disabled={checking} inputMode="url"
              placeholder="https://store.com" onChange={(e) => setUrl(e.target.value)} />
          </label>
          <button disabled={checking} className="btn-accent !py-3 disabled:opacity-50">
            {checking ? "Checking store…" : "Check and add"}
          </button>
          {limit && <div className="w-full"><UpgradePrompt message={limit} /></div>}
          <p role="status" className={`w-full text-sm empty:hidden ${result?.ok ? "text-emerald-700" : "text-red-700"}`}>
            {result && (result.ok ? result.text : `Not added: ${result.text}`)}
          </p>
        </form>
      )}
    </section>
  );
}

function Health({ source: s }: { source: Source }) {
  const [label, tone] =
    s.status !== "active" ? ["No longer collected", "bg-ink/40"]
    : s.overdue ? ["Overdue", "bg-red-500"]
    : !s.last_success ? ["Waiting for first collection", "bg-amber-500"]
    : ["Up to date", "bg-emerald-600"];
  const troubled = s.last_run && s.last_run.status !== "success";
  return (
    <p className="mt-1 text-sm text-ink/60 flex flex-wrap items-center gap-x-2">
      <span aria-hidden className={`h-2 w-2 rounded-full ${tone}`} />
      <span className="text-ink">{label}</span>
      {s.last_success && <span>Last successful run {new Date(s.last_success).toLocaleString("en-US", { dateStyle: "medium", timeStyle: "short" })}</span>}
      {s.overdue && !s.last_success && <span>Never collected successfully</span>}
      {troubled && <span>Latest run on {formatDate(s.last_run!.observed_on)} {s.last_run!.status === "partial" ? "was incomplete" : "failed"}</span>}
    </p>
  );
}
