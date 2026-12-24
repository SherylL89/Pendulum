"use client";

import Link from "next/link";
import { FormEvent, useEffect, useState } from "react";
import { json, request } from "@/lib/api";
import { useCurrentUser } from "@/lib/auth";
import type { Billing } from "@/lib/billing";
import { useApi } from "@/lib/useApi";

export default function Settings() {
  const user = useCurrentUser();
  const { data, failed } = useApi<{ company: string }>("/onboarding");
  const { data: billing } = useApi<Billing>("/billing/status");
  const [company, setCompany] = useState("");
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<{ ok: boolean; text: string }>();
  const canEdit = user.role !== "viewer";

  useEffect(() => { if (data) setCompany(data.company); }, [data]);

  async function save(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setResult(undefined);
    try {
      await request("/onboarding/company", json({ company: company.trim() }, "PUT"));
      setResult({ ok: true, text: "Company name saved." });
    } catch (err) {
      setResult({ ok: false, text: err instanceof Error ? err.message : "Please try again." });
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="max-w-3xl space-y-6">
      <h1 className="font-display text-4xl font-bold">Settings</h1>

      <section className="card p-6 space-y-4">
        <h2 className="text-xl font-semibold">Company</h2>
        {failed && <p role="alert">Unable to load data.</p>}
        {!data && !failed && <p className="text-sm text-ink/60">Loading…</p>}
        {data && (canEdit ? (
          <form className="flex flex-wrap items-end gap-2" onSubmit={save}>
            <label className="flex-1 min-w-60 text-sm font-semibold">Company name
              <input className="field" required maxLength={120} pattern=".*\S.*" autoComplete="organization"
                value={company} onChange={(e) => setCompany(e.target.value)} />
            </label>
            <button disabled={busy} className="btn-accent !py-3 disabled:opacity-50">{busy ? "Saving…" : "Save"}</button>
            {result && <p role={result.ok ? "status" : "alert"}
              className={`w-full text-sm ${result.ok ? "text-emerald-700" : "text-red-700"}`}>{result.text}</p>}
          </form>
        ) : <p>{data.company || "No company name yet"}</p>)}
      </section>

      <section className="card p-6 space-y-4">
        <h2 className="text-xl font-semibold">Your profile</h2>
        <dl className="grid grid-cols-[6rem_1fr] gap-y-2 text-sm">
          <dt className="text-ink/60">Name</dt><dd className="break-words min-w-0">{user.name}</dd>
          <dt className="text-ink/60">Email</dt><dd className="break-all min-w-0">{user.email}</dd>
          <dt className="text-ink/60">Role</dt><dd className="capitalize">{user.role}</dd>
        </dl>
      </section>

      <section className="card p-6 flex flex-wrap items-center justify-between gap-4">
        <div>
          <h2 className="text-xl font-semibold">Team</h2>
          <p className="mt-1 text-sm text-ink/60">Invite people and manage what they can do.</p>
        </div>
        <Link href="/team" className="btn">Manage team</Link>
      </section>

      <section className="card p-6 flex flex-wrap items-center justify-between gap-4">
        <div>
          <h2 className="text-xl font-semibold">Plan</h2>
          <p className="mt-1 text-sm text-ink/60">
            {billing ? `You are on the ${billing.plan.name} plan.` : "See your plan, usage and limits."}
          </p>
        </div>
        <Link href="/settings/billing" className="btn">View plan</Link>
      </section>
    </div>
  );
}
