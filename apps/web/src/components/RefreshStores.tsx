"use client";

import { useEffect, useRef, useState } from "react";
import Link from "next/link";
import { api } from "@/lib/api";
import { useCurrentUser } from "@/lib/auth";

type Job = { status: "idle" } | {
  status: "running" | "success" | "failed" | "partial" | "interrupted";
  done: number; total: number; succeeded: number; products: number; incomplete: string[]; updated: number;
};
const path = "/watchlists/refresh";

export default function RefreshStores({ onFinish, compact }: { onFinish: () => void; compact?: boolean }) {
  const viewer = useCurrentUser().role === "viewer";
  const [job, setJob] = useState<Job>();
  const [starting, setStarting] = useState(false);
  const [error, setError] = useState("");
  const finish = useRef(onFinish);
  finish.current = onFinish;
  const running = job?.status === "running";

  useEffect(() => {
    if (starting || (job && !running)) return;
    const controller = new AbortController();
    const { signal } = controller;
    let timer: ReturnType<typeof setTimeout>;
    async function check() {
      try {
        const result = await api<Job>(path, { signal });
        if (signal.aborted) return;
        setError("");
        setJob(result);
        if (running && result.status !== "running") finish.current();
      } catch {
        if (!signal.aborted) {
          setError("Couldn’t check refresh progress. Retrying…");
          timer = setTimeout(check, 8000);
        }
      }
    }
    timer = setTimeout(check, running ? 4000 : 0);
    return () => { controller.abort(); clearTimeout(timer); };
  }, [job, running, starting]);

  const posting = useRef(false);
  async function start() {
    if (posting.current || running || viewer) return;
    posting.current = true;
    setStarting(true);
    setError("");
    try {
      setJob(await api<Job>(path, { method: "POST" }));
    } catch (e) {
      setError(e instanceof Error ? e.message : "Unable to refresh stores.");
    } finally { posting.current = false; setStarting(false); }
  }

  return (
    <div className="flex min-w-0 flex-wrap items-center gap-3 text-sm">
      {!viewer && (
        <button className="btn-accent disabled:opacity-60" disabled={starting || running} onClick={start}>
          <svg aria-hidden="true" className={running ? "animate-spin" : ""} width="16" height="16" fill="none"
            stroke="currentColor" strokeWidth="1.8" viewBox="0 0 24 24">
            <path d="M21 3v6h-6M3 21v-6h6M20.5 9A9 9 0 0 0 4 8m-.5 7A9 9 0 0 0 20 16" />
          </svg>
          {starting ? "Starting…" : running ? "Refreshing…" : "Refresh data"}
        </button>
      )}

      {/* Full status — shown by default; hidden in compact mode */}
      {!compact && (
        <div role="status" className="min-w-0 text-ink/70 max-w-xl [overflow-wrap:anywhere]">
          {error ? (
            <span className="text-red-700">{error}</span>
          ) : (
            job && job.status !== "idle" && (
              job.status === "running"
                ? `${job.done} of ${job.total} stores checked. You can leave this page.`
                : job.status === "interrupted"
                ? "Refresh interrupted. Please try again."
                : (
                  <span>
                    {job.status === "failed" ? "Refresh failed" : "Last manual refresh"} · {new Date(job.updated * 1000).toLocaleString()} · {job.succeeded}/{job.total} stores complete · {job.products.toLocaleString()} products
                    {job.incomplete.length > 0 && (
                      <span className="block text-amber-800">
                        Incomplete: {job.incomplete.map(url => url.replace(/^https?:\/\//, "")).join(", ")}. Check Watchlists for details.
                      </span>
                    )}
                    {job.status === "partial" && !job.incomplete.length && (
                      <span className="block text-amber-800">Some results may be delayed. Try again later.</span>
                    )}
                  </span>
                )
            )
          )}
        </div>
      )}

      {compact && (
        <div role="status" className="min-w-0 max-w-xs text-ink/80 [overflow-wrap:anywhere]">
          {error ? <span className="text-red-700">{error}</span> :
            job && job.status !== "idle" && (
              job.status === "running" ? `${job.done} of ${job.total} stores checked` :
              job.status === "success" ? `Last refresh · ${job.succeeded}/${job.total} stores · ${new Date(job.updated * 1000).toLocaleDateString()}` :
              <span className="text-amber-800">
                {job.status === "partial" ? `${job.succeeded}/${job.total} stores complete` : `Refresh ${job.status}`}.{" "}
                <Link href="/watchlists" className="underline">Review Watchlists</Link>
              </span>
            )}
        </div>
      )}
    </div>
  );
}
