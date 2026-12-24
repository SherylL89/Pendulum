"use client";

import { useEffect, useState } from "react";
import { api, json } from "@/lib/api";
import { useCurrentUser } from "@/lib/auth";
import type { Billing } from "@/lib/billing";
import { useApi } from "@/lib/useApi";

export default function BillingPage() {
  const user = useCurrentUser();
  const { data, failed, setData, reload } = useApi<Billing>("/billing/status");
  const [paid, setPaid] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    if (new URLSearchParams(window.location.search).get("checkout") !== "success") return;
    setPaid(true);
    // Stripe confirms the payment to the API separately, usually within seconds.
    let checks = 0;
    const timer = window.setInterval(() => {
      if (++checks === 10) window.clearInterval(timer);
      api<Billing>("/billing/status").then((latest) => {
        setData(latest);
        if (latest.plan.id !== "free") window.clearInterval(timer);
      }).catch(() => {});
    }, 2000);
    return () => window.clearInterval(timer);
  }, [setData]);

  if (failed) return <div>
    <p role="alert">We couldn’t load your plan.</p>
    <button className="btn mt-4" onClick={reload}>Retry</button>
  </div>;
  if (!data) return <p>Loading…</p>;

  async function open(path: "checkout" | "portal") {
    setBusy(true);
    setError("");
    try {
      const { url } = await api<{ url: string }>(`/billing/${path}`, json({}));
      window.location.assign(url);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Request failed. Please try again.");
      setBusy(false);
    }
  }

  const { plan, usage } = data;
  const free = plan.id === "free";
  const canEdit = user.role !== "viewer";
  return (
    <div className="max-w-2xl mx-auto space-y-6">
      <h1 className="font-display text-4xl font-bold">Billing</h1>
      {paid && <p role="status" className="card p-4 text-sm">
        {free ? "Thank you. We’re confirming your payment, and your plan will update shortly."
          : `Thank you. You’re now on the ${plan.name} plan.`}
      </p>}
      <section className="card p-6 space-y-6">
        <div>
          <p className="text-sm text-ink/60">Current plan</p>
          <h2 className="text-2xl font-bold">{plan.name}</h2>
          <p className="text-sm text-ink/70 mt-1">
            {plan.digests.includes("daily") ? "Daily and weekly digests" : "Weekly digest"}
          </p>
        </div>
        <Usage label="Sources" used={usage.sources} limit={plan.max_sources} />
        <Usage label="Team members" used={usage.members} limit={plan.max_members} />
        {canEdit && data.can_upgrade && !paid &&
          <button className="btn-accent disabled:opacity-50" disabled={busy} onClick={() => open("checkout")}>
            Upgrade to Pro
          </button>}
        {canEdit && data.can_manage &&
          <button className="btn disabled:opacity-50" disabled={busy} onClick={() => open("portal")}>
            Manage subscription
          </button>}
        {free && !data.can_upgrade && <p className="text-sm text-ink/70">Paid plans aren’t available yet.</p>}
        {!canEdit && <p className="text-sm text-ink/70">Viewers can’t change the plan.</p>}
        {error && <p role="alert" className="text-sm text-red-700">{error}</p>}
      </section>
    </div>
  );
}

function Usage({ label, used, limit }: { label: string; used: number; limit: number | null }) {
  return (
    <div>
      <div className="flex justify-between text-sm">
        <span className="font-medium">{label}</span>
        <span>{limit === null ? `${used} (unlimited)` : `${used}/${limit}`}</span>
      </div>
      {limit !== null && <div className="h-2 mt-2 rounded-full bg-ink/10 overflow-hidden">
        <div className="h-full bg-accent" style={{ width: `${Math.min(100, (used / limit) * 100)}%` }} />
      </div>}
    </div>
  );
}
