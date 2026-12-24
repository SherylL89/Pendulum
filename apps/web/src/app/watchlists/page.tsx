"use client";

import { FormEvent, useEffect, useRef, useState } from "react";
import RefreshStores from "@/components/RefreshStores";
import UpgradePrompt from "@/components/UpgradePrompt";
import { api, json, PlanLimitError, request } from "@/lib/api";
import { useCurrentUser } from "@/lib/auth";
import { formatDate } from "@/lib/signals";
import { useApi } from "@/lib/useApi";

type ErrorKind = "access_denied" | "partial_catalog" | "transient" | "empty_feed" | "unknown" | null;

type LastRun = {
  observed_on: string;
  status: "success" | "partial" | "failed";
  complete: boolean;
  items_found: number;
  pages_fetched: number;
  error_kind: ErrorKind;
};

type Source = {
  id: number; url: string; status: string; last_success: string | null; overdue: boolean;
  consecutive_failures: number; blocked_since: string | null;
  last_run: LastRun | null;
};
type Watchlist = { id: number; name: string; active: boolean; sources: Source[] };

type RetryJob = {
  status: "idle" | "running" | "success" | "partial" | "failed" | "interrupted";
  source_id?: number; products?: number; error?: string | null; error_kind?: ErrorKind;
  updated?: number;
  last_run?: LastRun | null;
};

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
        onChange={(change) => setSources(w.id, change)} onReload={reload} />)}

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

function WatchlistCard({ list, canEdit, onChange, onReload }: {
  list: Watchlist; canEdit: boolean;
  onChange: (change: (sources: Source[]) => Source[]) => void;
  onReload: () => void;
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
    if (!confirm(`Stop tracking ${storeName(source.url)} in "${list.name}"?`)) return;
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
          <li key={s.id} className="flex flex-wrap items-start gap-x-4 gap-y-2 px-5 py-4">
            <div className="min-w-0 flex-1">
              <a href={s.url} target="_blank" rel="noreferrer" className="font-medium break-all hover:underline">{storeName(s.url)}</a>
              <Health source={s} />
            </div>
            <div className="flex items-center gap-2 shrink-0">
              {canEdit && list.active && s.status === "active" && (s.overdue || s.last_run?.status !== "success") && (
                <StoreRetry sourceId={s.id} onFinish={onReload} />
              )}
              {canEdit && (
                <button onClick={() => remove(s)} disabled={removing === s.id} aria-label={`Remove ${storeName(s.url)}`}
                  className="text-sm text-ink/60 hover:text-red-700 disabled:opacity-50">Remove</button>
              )}
            </div>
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

const ERROR_KIND_LABELS: Record<NonNullable<ErrorKind>, string> = {
  access_denied: "Access denied — the store blocks automated tracking.",
  partial_catalog: "Only a partial catalog was collected (store exceeds the page limit).",
  transient: "Network or server error. Retry may succeed.",
  empty_feed: "No products found in the feed.",
  unknown: "Collection failed for an unexpected reason.",
};

function Health({ source: s }: { source: Source }) {
  const [label, tone] =
    s.status !== "active" ? ["No longer collected", "bg-ink/40"]
    : s.overdue ? ["Overdue", "bg-red-500"]
    : s.last_run?.status === "failed" ? ["Last collection failed", "bg-red-500"]
    : s.last_run?.status === "partial" ? ["Incomplete", "bg-amber-500"]
    : !s.last_success ? ["Waiting for first collection", "bg-amber-500"]
    : ["Up to date", "bg-emerald-600"];
  const run = s.last_run;
  const troubled = run && run.status !== "success";
  const kindLabel = run?.error_kind ? ERROR_KIND_LABELS[run.error_kind] : null;
  return (
    <div className="mt-1 space-y-0.5">
      <p className="text-sm text-ink/60 flex flex-wrap items-center gap-x-2">
        <span aria-hidden className={`h-2 w-2 rounded-full shrink-0 ${tone}`} />
        <span className="text-ink">{label}</span>
        {s.last_success && (
          <span>Last successful run {new Date(s.last_success).toLocaleString("en-US", { dateStyle: "medium", timeStyle: "short" })}</span>
        )}
        {s.overdue && !s.last_success && <span>Never collected successfully</span>}
        {s.consecutive_failures > 1 && (
          <span className="text-amber-700">{s.consecutive_failures} consecutive failures</span>
        )}
        {s.blocked_since && (
          <span className="text-red-700">Auto-retry stopped since {new Date(s.blocked_since).toLocaleDateString()}</span>
        )}
      </p>
      {run && (
        <p className="text-sm text-ink/60 pl-4">
          <span>
            {formatDate(run.observed_on)} · {run.items_found.toLocaleString()} products across {run.pages_fetched} pages
            {troubled && (run.status === "partial" ? " · incomplete" : " · failed")}
          </span>
          {kindLabel && (
            <span className="block text-amber-800 mt-0.5">{kindLabel}</span>
          )}
          {run.error_kind === "access_denied" && (
            <span className="block text-ink/50 mt-0.5">Contact the store or use an authorized feed.</span>
          )}
        </p>
      )}
    </div>
  );
}

function StoreRetry({ sourceId, onFinish }: { sourceId: number; onFinish: () => void }) {
  const [job, setJob] = useState<RetryJob>({ status: "idle" });
  const [starting, setStarting] = useState(false);
  const [error, setError] = useState("");
  const finishRef = useRef(onFinish);
  finishRef.current = onFinish;
  const running = job.status === "running";

  // Poll while running
  useEffect(() => {
    if (!running) return;
    const ctrl = new AbortController();
    let timer: ReturnType<typeof setTimeout>;
    async function poll() {
      try {
        const result = await api<RetryJob>(`/watchlists/refresh/${sourceId}`, { signal: ctrl.signal });
        if (ctrl.signal.aborted) return;
        setJob(result);
        if (result.status !== "running") {
          finishRef.current();
        } else {
          timer = setTimeout(poll, 4000);
        }
      } catch {
        if (!ctrl.signal.aborted) timer = setTimeout(poll, 8000);
      }
    }
    timer = setTimeout(poll, 4000);
    return () => { ctrl.abort(); clearTimeout(timer); };
  }, [running, sourceId]);

  async function retry() {
    setStarting(true);
    setError("");
    try {
      setJob(await api<RetryJob>(`/watchlists/refresh/${sourceId}`, { method: "POST" }));
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not start retry.");
    } finally {
      setStarting(false);
    }
  }

  const done = job.status !== "idle" && job.status !== "running";
  return (
    <div className="text-sm">
      {job.status !== "success" && (
        <button onClick={retry} disabled={starting || running}
          className="text-ink/60 hover:text-ink disabled:opacity-50 flex items-center gap-1"
          title="Retry this store">
          <svg aria-hidden className={running ? "animate-spin" : ""} width="14" height="14" fill="none"
            stroke="currentColor" strokeWidth="1.8" viewBox="0 0 24 24">
            <path d="M21 3v6h-6M3 21v-6h6M20.5 9A9 9 0 0 0 4 8m-.5 7A9 9 0 0 0 20 16" />
          </svg>
          {starting ? "Starting…" : running ? "Retrying…" : "Retry"}
        </button>
      )}
      {done && (
        <span className={job.status === "success" ? "text-emerald-700" : "text-amber-700"}>
          {job.status === "success"
            ? `Done — ${(job.products ?? 0).toLocaleString()} products`
            : job.status === "partial"
            ? `Partial — ${(job.products ?? 0).toLocaleString()} products`
            : job.status === "interrupted" ? "Interrupted" : "Failed"}
        </span>
      )}
      {error && <span className="text-red-700 block">{error}</span>}
    </div>
  );
}
