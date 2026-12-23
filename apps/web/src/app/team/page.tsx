"use client";

import { useApi } from "@/lib/useApi";
import { useState } from "react";
import UpgradePrompt from "@/components/UpgradePrompt";
import { api, json, PlanLimitError } from "@/lib/api";
import type { Billing } from "@/lib/billing";

type Member = { id: number; name: string; email: string; role: string };

export default function Team() {
  const { data: members, failed, reload: load } = useApi<Member[]>("/team");
  const { data: billing } = useApi<Billing>("/billing/status");
  const [email, setEmail] = useState("");
  const [error, setError] = useState("");
  const [limit, setLimit] = useState("");

  if (failed) return <p role="alert">Unable to load data.</p>;
  if (!members) return <p>Loading…</p>;

  async function invite() {
    setError("");
    setLimit("");
    try {
      await api("/team/invite", json({ email }));
      setEmail("");
      load();
    } catch (err) {
      if (err instanceof PlanLimitError) setLimit(err.message);
      else setError(err instanceof Error ? err.message : "Invite failed. Please try again.");
    }
  }

  return (
    <div className="max-w-2xl mx-auto space-y-6">
      <div className="text-center">
        <h1 className="font-display text-4xl font-bold">Pendulum Team</h1>
        <p className="text-ink/50 mt-1">Start inviting more team members now! ({members.length}{billing?.plan.max_members ? `/${billing.plan.max_members}` : ""} seats)</p>
      </div>

      <div className="flex gap-2">
        <input
          value={email}
          onChange={(e) => setEmail(e.target.value)}
          placeholder="Invite team members by entering their email"
          className="flex-1 border border-ink/15 rounded-lg px-4 py-2.5 text-sm bg-white"
        />
        <button onClick={invite} className="btn-accent">Invite</button>
      </div>
      {limit && <UpgradePrompt message={limit} />}
      {error && <p role="alert" className="text-sm text-red-500">{error}</p>}

      <div className="card divide-y divide-ink/5">
        {members.map((m) => (
          <div key={m.id} className="flex items-center gap-3 px-5 py-4">
            <div className="h-10 w-10 rounded-full bg-ink text-white grid place-items-center font-bold">
              {m.name[0]}
            </div>
            <div>
              <div className="font-medium">
                {m.name} {m.role === "admin" && <span className="text-ink/40 font-normal">(Admin)</span>}
              </div>
              <div className="text-sm text-ink/50">{m.email}</div>
            </div>
            {m.role !== "admin" && (
              <button className="ml-auto text-sm text-ink/40 hover:text-red-500">Remove</button>
            )}
          </div>
        ))}
      </div>
    </div>
  );
}
