"use client";

import { FormEvent, useState } from "react";
import UpgradePrompt from "@/components/UpgradePrompt";
import { api, json, PlanLimitError, request } from "@/lib/api";
import { useCurrentUser } from "@/lib/auth";
import type { Billing } from "@/lib/billing";
import { useApi } from "@/lib/useApi";

type Member = { id: number; name: string; email: string; role: string; pending: boolean };
const ROLES = [
  { value: "admin", label: "Admin" },
  { value: "member", label: "Member" },
  { value: "viewer", label: "Viewer" },
];

export default function Team() {
  const user = useCurrentUser();
  const { data: members, failed, setData, reload } = useApi<Member[]>("/team");
  const { data: billing } = useApi<Billing>("/billing/status");
  const [email, setEmail] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [limit, setLimit] = useState("");
  const [notice, setNotice] = useState("");
  const isAdmin = user.role === "admin";

  async function act(action: () => Promise<void>) {
    setBusy(true);
    setError("");
    setLimit("");
    setNotice("");
    try {
      await action();
    } catch (err) {
      if (err instanceof PlanLimitError) setLimit(err.message);
      else setError(err instanceof Error ? err.message : "Please try again.");
    } finally {
      setBusy(false);
    }
  }

  const invite = (address: string) => act(async () => {
    const result = await api<{ email: string; email_sent: boolean }>("/team/invite", json({ email: address }));
    setEmail("");
    if (result.email_sent) setNotice(`Invitation sent to ${result.email}.`);
    else setError(`${result.email} was added, but the invitation email could not be sent. Try “Resend” later.`);
    reload();
  });

  const changeRole = (member: Member, role: string) => act(async () => {
    await request(`/team/${member.id}/role`, json({ role }, "PUT"));
    setData(members?.map(m => m.id === member.id ? { ...m, role } : m));
    setNotice(`${member.name} is now ${role === "admin" ? "an" : "a"} ${role}.`);
  });

  function remove(member: Member) {
    if (!confirm(`Remove ${member.name} (${member.email}) from your team? They lose access immediately. You keep their collections.`)) return;
    act(async () => {
      await request(`/team/${member.id}`, { method: "DELETE" });
      setData(members?.filter(m => m.id !== member.id));
      setNotice(`${member.name} was removed.`);
    });
  }

  return (
    <div className="max-w-3xl space-y-6">
      <div>
        <h1 className="font-display text-4xl font-bold">Team</h1>
        <p className="mt-2 text-sm text-ink/60">
          Admins manage the team, members can edit, viewers can only look.
          {members && billing && (billing.plan.max_members === null
            ? ` ${members.length} ${members.length === 1 ? "seat" : "seats"} used.`
            : ` ${members.length} of ${billing.plan.max_members} seats used.`)}
        </p>
      </div>

      {user.role !== "viewer" && (
        <form className="flex flex-wrap items-end gap-2" onSubmit={(e: FormEvent) => { e.preventDefault(); invite(email.trim()); }}>
          <label className="flex-1 min-w-60 text-sm font-semibold">Invite by email
            <input type="email" required className="field" value={email} placeholder="name@company.com"
              onChange={(e) => setEmail(e.target.value)} />
          </label>
          <button disabled={busy} className="btn-accent !py-3 disabled:opacity-50">Send invite</button>
        </form>
      )}
      {limit && <UpgradePrompt message={limit} />}
      {error && <p role="alert" className="text-sm text-red-700">{error}</p>}
      {notice && <p role="status" className="text-sm text-emerald-700">{notice}</p>}

      {failed && <p role="alert">Unable to load data.</p>}
      {!members && !failed && <p className="text-sm text-ink/60">Loading team…</p>}
      {members && (
        <ul className="card divide-y divide-ink/10">
          {members.map((m) => (
            <li key={m.id} className="flex flex-wrap items-center gap-3 px-5 py-4">
              <div aria-hidden className="h-10 w-10 shrink-0 rounded-full bg-ink text-white grid place-items-center font-bold">
                {m.name[0]?.toUpperCase()}
              </div>
              <div className="min-w-0 grow basis-40">
                <div className="font-medium truncate">
                  {m.name} {m.id === user.id && <span className="text-ink/60 font-normal">(you)</span>}
                </div>
                <div className="text-sm text-ink/60 truncate">{m.email}</div>
              </div>
              {m.pending && <span className="chip">Invited</span>}
              {m.pending && user.role !== "viewer" && (
                <button disabled={busy} onClick={() => invite(m.email)}
                  className="text-sm text-accentDark font-medium hover:underline disabled:opacity-50">Resend</button>
              )}
              {isAdmin && m.id !== user.id ? (
                <>
                  <select aria-label={`Role of ${m.name}`} value={m.role} disabled={busy}
                    onChange={(e) => changeRole(m, e.target.value)}
                    className="border border-ink/15 rounded-lg px-3 py-1.5 text-sm bg-white">
                    {ROLES.map((r) => <option key={r.value} value={r.value}>{r.label}</option>)}
                  </select>
                  <button disabled={busy} onClick={() => remove(m)} aria-label={`Remove ${m.name}`}
                    className="text-sm text-ink/60 hover:text-red-700 disabled:opacity-50">Remove</button>
                </>
              ) : (
                <span className="text-sm text-ink/60">{ROLES.find((r) => r.value === m.role)?.label}</span>
              )}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
