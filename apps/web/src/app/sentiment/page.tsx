"use client";

import { useEffect, useRef, useState } from "react";
import { useCurrentUser } from "@/lib/auth";
import { fixtures } from "./fixtures";
import { maxBytes, preview, sources, type Source } from "./preview";

import Results from "./Results";

type Report = ReturnType<typeof preview>;
const hint = "text-sm text-ink/70";

export default function Sentiment() {
  const user = useCurrentUser();
  return <Workspace key={`${user.tenant_id}:${user.id}`} tenant={user.tenant_id} />;
}

function Workspace({ tenant }: { tenant: number }) {
  const [source, setSource] = useState<Source>("Generic CSV");
  const [allowed, setAllowed] = useState(false);
  const [result, setResult] = useState<{ data: Report; demo: boolean }>();
  const [status, setStatus] = useState("");
  const input = useRef<HTMLInputElement>(null);
  const generation = useRef(0);

  function clear() {
    generation.current++;
    setAllowed(false);
    setResult(undefined);
    setStatus("");
    if (input.current) input.current.value = "";
  }

  useEffect(() => {
    window.addEventListener("pagehide", clear);
    return () => {
      generation.current++;
      window.removeEventListener("pagehide", clear);
    };
  }, []);

  async function read(file?: File) {
    if (file && !allowed) return;
    clear();
    const current = generation.current;
    setStatus("Reading CSV…");
    try {
      if (file && (file.size > maxBytes || !/\.csv$/i.test(file.name))) throw Error();
      const csv = file ? await file.text() : fixtures[source];
      if (current !== generation.current) return;
      setResult({ data: preview(csv, tenant, source), demo: !file });
      setStatus("");
    } catch {
      if (current === generation.current) setStatus("Cannot preview this file. Check the CSV format, size, text column and workspace ID.");
    }
  }

  return <div className="min-w-0 space-y-6">
    <header className="space-y-2">
      <h1 className="font-display text-4xl font-bold">Review sentiment</h1>
      <p className={hint}>Preview one merchant and category at a time. Files stay in this tab. Only summary counts and dates appear here.</p>
    </header>
    <section className="card space-y-4 p-5">
      <div className="flex flex-wrap items-end gap-3">
        <label className="text-sm font-semibold">Review source
          <select className="field" value={source} onChange={e => { clear(); setSource(e.target.value as Source); }}>
            {sources.map(s => <option key={s}>{s}</option>)}
          </select>
        </label>
        <button className="btn" onClick={() => read()}>Try synthetic reviews</button>
        <button className="btn" onClick={clear}>Clear preview</button>
      </div>
      <details className={hint}>
        <summary className="cursor-pointer font-semibold">CSV requirements</summary>
        <p className="mt-2">Use a comma-separated UTF-8 file up to 2 MiB and 5,000 rows. Include product_id and text (also body or Review Content).
          Optional fields include review_id, variant_id, date (YYYY-MM-DD), rating, language and source. Limit text to 10,000 characters.</p>
        <p>Remove names, contact details, private feedback and competitor data before selecting a file. If present, tenant_id must match this workspace.
          Ownership and visibility cannot be inferred from unmarked rows.</p>
      </details>
      <label className="flex items-start gap-2 text-sm">
        <input type="checkbox" className="mt-1" checked={allowed} onChange={e => setAllowed(e.target.checked)} />
        I have permission to analyze this workspace’s public reviews and have removed personal information.
      </label>
      <input hidden type="file" accept=".csv" ref={input} disabled={!allowed} onChange={e => {
        const file = e.target.files?.[0];
        e.target.value = "";
        if (file) void read(file);
      }} />
      <button className="btn-accent disabled:cursor-not-allowed disabled:opacity-50" disabled={!allowed} onClick={() => input.current?.click()}>Choose local CSV</button>
      {status && <p role="status" className={hint}>{status}</p>}
    </section>
    {result && <Results {...result} />}
  </div>;
}
