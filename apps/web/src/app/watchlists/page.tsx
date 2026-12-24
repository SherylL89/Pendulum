"use client";

import { FormEvent, useEffect, useRef, useState } from "react";
import RefreshStores from "@/components/RefreshStores";
import UpgradePrompt from "@/components/UpgradePrompt";
import { api, json, PlanLimitError, request } from "@/lib/api";
import { useCurrentUser } from "@/lib/auth";
import { formatDate } from "@/lib/signals";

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
  collection_policy?: "hold" | "legacy" | "approved";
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
  // Keep refresh progress and each store's retry result mounted during revalidation.
  const [lists, setData] = useState<Watchlist[]>();
  const [failed, setFailed] = useState(false);
  const [revision, setRevision] = useState(0);
  const reload = () => setRevision(n => n + 1);
  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    setFailed(false);
    api<Watchlist[]>("/watchlists", { signal })
      .then(result => { if (!signal.aborted) setData(result); })
      .catch(() => { if (!signal.aborted) setFailed(true); });
    return () => controller.abort();
  }, [revision]);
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
    <div className="max-w-4xl space-y-5 [overflow-wrap:anywhere]">
      <div>
        <h1 className="font-display text-4xl font-bold">Watchlists</h1>
        <p className="mt-2 text-sm text-ink/75 max-w-2xl">
          Active watchlists feed your dashboard, signals and digests. Refreshing again updates today’s snapshot.
        </p>
      </div>

      {lists?.some(w => w.active && w.sources.length > 0) && <RefreshStores onFinish={reload} />}
      {failed && <p role="alert">{lists ? 'Store details may be outdated.' : 'Unable to load watchlists.'} <button className="btn" onClick={reload}>Try again</button></p>}
      {!lists && !failed && <p className="text-sm text-ink/75">Loading watchlists…</p>}
      {lists?.length === 0 && (
        <p className="card p-8 text-sm">
          {canEdit ? "You have no watchlists yet. Create one below, then add stores to it." : "Your team has no watchlists yet."}
        </p>
      )}
      {lists?.map((w) => <WatchlistCard key={w.id} list={w} canEdit={canEdit}
        onChange={(change) => setSources(w.id, change)} onReload={reload} />)}

      {lists && canEdit && (
        <form className="flex flex-col sm:flex-row sm:flex-wrap sm:items-end gap-3" onSubmit={create}>
          <label className="min-w-0 sm:flex-1 sm:basis-52 text-sm font-semibold">New watchlist
            <input className="field" required maxLength={120} pattern=".*\S.*" value={name}
              placeholder="Contemporary womenswear" onChange={(e) => setName(e.target.value)} />
          </label>
          <button disabled={busy} className="btn justify-center !py-3 disabled:opacity-50">Create watchlist</button>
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
      else setResult({ ok: false, text: `Not added: ${message(err)}` });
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
      setResult({ ok: false, text: `Could not remove store. ${message(err)}` });
    } finally {
      setRemoving(undefined);
    }
  }

  return (
    <section className="card" aria-label={list.name}>
      <div className="flex flex-wrap items-baseline justify-between gap-2 border-b border-ink/10 px-5 pt-5 pb-3">
        <h2 className="font-display text-xl font-bold break-words min-w-0">{list.name}</h2>
        <span className="text-sm text-ink/75 shrink-0">
          {list.sources.length} {list.sources.length === 1 ? "store" : "stores"}{!list.active && ", paused"}
        </span>
      </div>
      {list.sources.length === 0 && <p className="p-5 text-sm text-ink/75">No stores yet.</p>}
      <ul className="divide-y divide-ink/10">
        {list.sources.map((s) => (
          <li key={s.id} className="flex flex-col sm:flex-row sm:items-start gap-3 p-4 sm:p-5">
            <div className="min-w-0 flex-1">
              <a href={s.url} target="_blank" rel="noreferrer" className="font-bold hover:underline">{storeName(s.url)}</a>
              <Health source={s} />
            </div>
            {canEdit && (
              <div className="flex flex-wrap items-start justify-between gap-2 sm:max-w-[40%] sm:justify-end">
                {list.active && s.status === "active" && s.collection_policy !== "hold" && (
                  <StoreRetry sourceId={s.id} onFinish={onReload} eligible={s.overdue || s.last_run?.status !== "success"} />
                )}
                <button onClick={() => remove(s)} disabled={removing === s.id} aria-label={`Remove ${storeName(s.url)}`}
                  className="min-h-11 px-2 text-sm font-semibold text-ink/75 hover:text-red-700 disabled:opacity-50">Remove</button>
              </div>
            )}
          </li>
        ))}
      </ul>
      {canEdit && (
        <form onSubmit={add} className="border-t border-ink/10 p-5 flex flex-col sm:flex-row sm:flex-wrap sm:items-end gap-3">
          <label className="min-w-0 sm:flex-1 sm:basis-52 text-sm font-semibold">Add a store
            <input className="field" required maxLength={2000} value={url} disabled={checking} inputMode="url"
              placeholder="https://store.com" onChange={(e) => setUrl(e.target.value)} />
          </label>
          <button disabled={checking} className="btn-accent justify-center !py-3 disabled:opacity-50">
            {checking ? "Checking store…" : "Check and add"}
          </button>
          {limit && <div className="w-full"><UpgradePrompt message={limit} /></div>}
          <p role="status" className={`w-full text-sm empty:hidden ${result?.ok ? "text-emerald-700" : "text-red-700"}`}>
            {result?.text}
          </p>
        </form>
      )}
    </section>
  );
}

const ERROR_KIND_LABELS: Record<NonNullable<ErrorKind>, string> = {
  access_denied: "Access denied. Repeated retries are unlikely to help.",
  partial_catalog: "The catalog exceeds the page limit. Check coverage before using these totals.",
  transient: "Network or server error. Retry may succeed.",
  empty_feed: "No products found. Check the store URL and feed before retrying.",
  unknown: "Collection failed for an unexpected reason.",
};

function Health({ source: s }: { source: Source }) {
  const [label, tone] =
    s.collection_policy === "hold" ? ["Permission pending", "bg-amber-500"]
    : s.status !== "active" ? ["No longer collected", "bg-ink/40"]
    : s.overdue ? ["Overdue", "bg-red-500"]
    : s.last_run?.status === "failed" ? ["Last collection failed", "bg-red-500"]
    : s.last_run?.status === "partial" ? ["Incomplete", "bg-amber-500"]
    : !s.last_success ? ["Waiting for first collection", "bg-amber-500"]
    : ["Up to date", "bg-emerald-600"];
  const run = s.last_run;
  const troubled = run && run.status !== "success";
  const kindLabel = run?.error_kind ? ERROR_KIND_LABELS[run.error_kind] : null;
  return (
    <div className="mt-2 space-y-1 text-sm">
      <p className="text-ink/75 flex flex-wrap items-center gap-x-2 gap-y-1">
        <span aria-hidden className={`h-2 w-2 rounded-full shrink-0 ${tone}`} />
        <span className="font-bold text-ink">{label}</span>
        <span className="basis-full">{s.last_success
          ? <>Last successful run · <time dateTime={s.last_success}>{new Date(s.last_success).toLocaleString("en-US", { dateStyle: "medium", timeStyle: "short" })}</time></>
          : "No successful collection yet"}</span>
        {s.consecutive_failures > 1 && (
          <span className="text-amber-700">{s.consecutive_failures} consecutive failures</span>
        )}
        {s.blocked_since && (
          <span className="text-red-700">Auto-retry stopped since {new Date(s.blocked_since).toLocaleDateString()}</span>
        )}
      </p>
      {s.collection_policy === "hold" && <p className="text-ink/75">Refresh skips this store until access is approved. You can keep it on your watchlist.</p>}
      {run && (
        <p className="text-ink/75">
          <span>
            Latest attempt · {formatDate(run.observed_on)} · {run.items_found.toLocaleString()} {run.items_found === 1 ? "product" : "products"} across {run.pages_fetched} {run.pages_fetched === 1 ? "page" : "pages"}
            {troubled && (run.status === "partial" ? " · incomplete" : " · failed")}
          </span>
          {kindLabel && (
            <span className="block text-amber-800 mt-0.5">{kindLabel}</span>
          )}
          {run.error_kind === "access_denied" && (
            <span className="block text-ink/80 mt-0.5">Contact the store or use an authorized feed.</span>
          )}
        </p>
      )}
    </div>
  );
}

function StoreRetry({ sourceId, onFinish, eligible }: { sourceId: number; eligible: boolean; onFinish: () => void }) {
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
        setError("");
        setJob(result);
        if (result.status !== "running") {
          finishRef.current();
        } else {
          timer = setTimeout(poll, 4000);
        }
      } catch {
        if (ctrl.signal.aborted) return;
        setError("Couldn’t check progress. Checking again shortly…");
        timer = setTimeout(poll, 8000);
      }
    }
    timer = setTimeout(poll, 4000);
    return () => { ctrl.abort(); clearTimeout(timer); };
  }, [running, sourceId]);

  async function retry() {
    setStarting(true);
    setError("");
    try {
      const result = await api<RetryJob>(`/watchlists/refresh/${sourceId}`, { method: "POST" });
      setJob(result);
      if (result.status !== "running") finishRef.current();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not start retry.");
    } finally {
      setStarting(false);
    }
  }

  const done = job.status !== "idle" && job.status !== "running";
  if (!eligible && !starting && !running && job.status !== "success") return null;
  return (
    <div className="min-w-0 text-sm" role="status">
      {(eligible || running || starting) && (
        <button onClick={retry} disabled={starting || running}
          className="min-h-11 rounded-lg bg-accent/10 px-3 font-bold text-accentDark hover:bg-accent/15 disabled:opacity-75 flex items-center gap-2"
          title="Retry this store">
          <svg aria-hidden className={running ? "animate-spin" : ""} width="14" height="14" fill="none"
            stroke="currentColor" strokeWidth="1.8" viewBox="0 0 24 24">
            <path d="M21 3v6h-6M3 21v-6h6M20.5 9A9 9 0 0 0 4 8m-.5 7A9 9 0 0 0 20 16" />
          </svg>
          {starting ? "Starting…" : running ? "Retrying…" : "Retry"}
        </button>
      )}
      {done && !starting && !error && (
        <span className={job.status === "success" ? "block py-2 text-emerald-700" : "block py-2 text-amber-800"}>
          {job.status === "success"
            ? `Retry complete · ${(job.products ?? 0).toLocaleString()} products`
            : job.status === "partial"
            ? `Partial retry · ${(job.products ?? 0).toLocaleString()} products`
            : job.status === "interrupted" ? "Retry interrupted" : "Retry failed"}
          {job.error_kind && (job.status === "failed" || job.status === "partial") && (
            <span className="block">{ERROR_KIND_LABELS[job.error_kind]}</span>
          )}
        </span>
      )}
      {error && <span className="text-red-700 block">{error}</span>}
    </div>
  );
}
