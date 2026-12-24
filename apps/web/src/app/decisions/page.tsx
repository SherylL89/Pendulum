"use client";

import { useEffect, useRef, useState } from "react";
import { api, json } from "@/lib/api";
import { useCurrentUser } from "@/lib/auth";

// ─── Types ────────────────────────────────────────────────────────────────────

type StrategyT = {
  floor: number | null;
  target: number | null;
  target_date: string | null;
  deadline: string | null;
  budget: string | null;
};

type StyleT = {
  sku: string; name: string; as_of: string; pace: string;
  price: string | null; cost: string | null;
  opening: number | null; receipts: number | null; sold: number | null;
  returns: number | null; restocked: number | null; stock: number | null;
  inbound: number | null; lead_days: number | null; pack: number | null;
  minimum: number | null; protected: "yes" | "no" | null; campaign: "yes" | "no" | null;
};

type OptionT = {
  cut: number; price: string; margin: string | null; units: number | null;
  profit: string; blocked: string | null;
};

type ReorderT = {
  at_delivery: number; requested: number; units: number;
  spend: string; overage: string; remaining: string;
};

type ItemT = {
  style: StyleT;
  missing: string[];
  options: OptionT[];
  reorder: ReorderT | null;
  required: string | null;
  sell_through: string | null;
  end_stock: number | null;
  status: string;
  priority: number;
  days: number | null;
  gap?: number;
  order_reason?: string;
  last_id: number | null;
  reviewed: boolean;
};

type ExecutionT = {
  executed: boolean; when: string;
  actual_price: string | null; units: number | null;
  id: number; stamp: string; actor: string;
};

type OutcomeT = {
  net_units: number; revenue: string; stock: number; context: string;
  id: number; baseline_units: string; unit_variance: string; gross_profit: string;
  stamp: string; actor: string;
};

type DecisionT = {
  id: number; sku: string; action: string; value: number;
  owner: string; note: string; review: string;
  evidence: ItemT; plan: StrategyT; plan_version: number;
  choice: OptionT | null;
  stamp: string; actor: string;
  execution: ExecutionT | null;
  outcome: OutcomeT | null;
};

type PlanState = {
  revision: number; mode: string; today: string;
  plan: StrategyT; plan_version: number;
  reserved: string; remaining: string | null;
  items: ItemT[];
  history: DecisionT[];
  columns: string[];
};

// ─── Helpers ──────────────────────────────────────────────────────────────────

function num(v: string | number | null | undefined): number {
  if (v == null) return NaN;
  return typeof v === "number" ? v : parseFloat(v);
}

function usd(v: string | number | null | undefined, digits = 2): string {
  const n = num(v);
  return isNaN(n) ? "—" : `$${n.toFixed(digits)}`;
}

function pct(v: string | number | null | undefined, digits = 1): string {
  const n = num(v);
  return isNaN(n) ? "—" : `${n.toFixed(digits)}%`;
}

function fmtDate(d: string | null | undefined): string {
  if (!d) return "—";
  return d.slice(0, 10);
}

function todayISO(): string {
  return new Date().toISOString().slice(0, 10);
}

function downloadCsv(columns: string[]) {
  const csv = columns.join(",") + "\n";
  const url = URL.createObjectURL(new Blob([csv], { type: "text/csv" }));
  const a = document.createElement("a");
  a.href = url;
  a.download = "planning-template.csv";
  a.click();
  URL.revokeObjectURL(url);
}

const FIELD_HELP: Record<string, string> = {
  sku: "Stable style code (letters, digits, . _ -).",
  name: "Style display name.",
  as_of: "Snapshot date YYYY-MM-DD. All rows must share one non-future date.",
  pace: "Recent net units per week, already adjusted for returns.",
  price: "Current ticket price in USD.",
  cost: "Landed unit cost in USD.",
  opening: "Units in sellable stock at the start of the period.",
  receipts: "Units received during the period.",
  sold: "Gross units sold (before returns).",
  returns: "Units returned.",
  restocked: "Returned units put back into sellable stock.",
  stock: "Closing sellable stock. Must equal opening + receipts − sold + restocked.",
  inbound: "Confirmed units due by the next possible delivery.",
  lead_days: "Days to that delivery.",
  pack: "Order quantity increment in units.",
  minimum: "Minimum order quantity in units.",
  protected: "yes or no. Protection blocks markdowns.",
  campaign: "yes or no. Buyer context only.",
};

// ─── Layout components ────────────────────────────────────────────────────────

function Card({ title, hint, children, className = "" }: {
  title?: string; hint?: string; children: React.ReactNode; className?: string;
}) {
  return (
    <section className={`card p-5 ${className}`}>
      {title && (
        <div className="flex items-baseline justify-between mb-4 gap-3">
          <h3 className="font-semibold">{title}</h3>
          {hint && <span className="text-[11px] text-ink/70 text-right leading-tight max-w-56">{hint}</span>}
        </div>
      )}
      {children}
    </section>
  );
}

function Note({ children }: { children: React.ReactNode }) {
  return <p className="text-xs text-ink/70 italic mt-2 leading-relaxed">{children}</p>;
}

function Err({ msg }: { msg: string }) {
  return <p role="alert" className="text-sm text-red-700 mt-2">{msg}</p>;
}

function Badge({ label, color }: { label: string; color: "amber" | "blue" | "green" | "red" | "gray" }) {
  const cls = {
    amber: "bg-amber-50 border-amber-200 text-amber-800",
    blue: "bg-blue-50 border-blue-200 text-blue-700",
    green: "bg-emerald-50 border-emerald-200 text-emerald-700",
    red: "bg-red-50 border-red-200 text-red-700",
    gray: "bg-ink/5 border-ink/15 text-ink/60",
  }[color];
  return <span className={`chip ${cls}`}>{label}</span>;
}

function statusColor(s: string): "amber" | "blue" | "green" | "red" | "gray" {
  if (s === "On track") return "green";
  if (s === "Review sell-through") return "amber";
  if (s === "Shortage risk") return "blue";
  if (s === "Data needed") return "gray";
  return "gray";
}

function Field({ label, name, type = "text", value, onChange, min, max, step, required, placeholder }: {
  label: string; name?: string; type?: string; value: string; onChange: (v: string) => void;
  min?: string; max?: string; step?: string; required?: boolean; placeholder?: string;
}) {
  return (
    <div>
      <label className="block text-xs font-medium text-ink/60 mb-1">{label}{required && !label.endsWith("*") && " *"}</label>
      <input
        aria-label={label} type={type} name={name} value={value} onChange={(e) => onChange(e.target.value)}
        min={min} max={max} step={step} required={required} placeholder={placeholder}
        className="field text-sm"
      />
    </div>
  );
}

// ─── Strategy form ────────────────────────────────────────────────────────────

function StrategyForm({ state, onUpdate }: { state: PlanState; onUpdate: (s: PlanState) => void }) {
  const viewer = useCurrentUser().role === "viewer";
  const p = state.plan;
  const [floor, setFloor] = useState(p.floor != null ? String(p.floor) : "");
  const [target, setTarget] = useState(p.target != null ? String(p.target) : "");
  const [targetDate, setTargetDate] = useState(p.target_date ?? "");
  const [deadline, setDeadline] = useState(p.deadline ?? "");
  const [budget, setBudget] = useState(p.budget != null ? String(p.budget) : "");
  const [saving, setSaving] = useState(false);
  const [err, setErr] = useState("");
  const [open, setOpen] = useState(false);

  // Sync when plan changes externally
  useEffect(() => {
    setFloor(p.floor != null ? String(p.floor) : "");
    setTarget(p.target != null ? String(p.target) : "");
    setTargetDate(p.target_date ?? "");
    setDeadline(p.deadline ?? "");
    setBudget(p.budget != null ? String(p.budget) : "");
  }, [state.revision, p.floor, p.target, p.target_date, p.deadline, p.budget]);

  async function save(e: React.FormEvent) {
    e.preventDefault();
    if (saving) return;
    setErr("");
    setSaving(true);
    try {
      const plan: Record<string, unknown> = {};
      if (floor !== "") plan.floor = parseInt(floor, 10);
      if (target !== "") plan.target = parseInt(target, 10);
      if (targetDate !== "") plan.target_date = targetDate;
      if (deadline !== "") plan.deadline = deadline;
      if (budget !== "") plan.budget = budget;
      const next = await api<PlanState>(`/planning/${state.mode}/strategy`,
        json({ revision: state.revision, plan }));
      onUpdate(next);
      setOpen(false);
    } catch (e2: unknown) {
      setErr(e2 instanceof Error ? e2.message : "Save failed.");
    } finally {
      setSaving(false);
    }
  }

  const summary = [
    p.floor != null ? `${p.floor}% floor` : null,
    p.target != null && p.target_date ? `${p.target}% by ${fmtDate(p.target_date)}` : null,
    p.deadline ? `clear ${fmtDate(p.deadline)}` : null,
    p.budget != null ? `budget ${usd(p.budget, 0)}` : null,
  ].filter(Boolean).join(" · ");

  return (
    <Card title="Strategy" hint="Guardrails used in every calculation.">
      {!open && (
        <div className="flex items-center justify-between gap-4">
          <p className="text-sm text-ink/60">{summary || "No strategy set. All fields are optional."}</p>
          {!viewer && <button className="btn text-sm shrink-0" onClick={() => setOpen(true)}>Edit</button>}
        </div>
      )}
      {open && (
        <form onSubmit={save} className="space-y-4">
          <div className="grid grid-cols-1 sm:grid-cols-2 md:grid-cols-3 gap-4">
            <Field label="Minimum gross margin %" type="number" value={floor}
              onChange={setFloor} min="0" max="100" placeholder="e.g. 55" />
            <Field label="Sell-through target %" type="number" value={target}
              onChange={setTarget} min="1" max="100" placeholder="e.g. 80" />
            <Field label="Milestone date" type="date" value={targetDate}
              onChange={setTargetDate} />
            <Field label="Final clearance date" type="date" value={deadline}
              onChange={setDeadline} />
            <Field label="Buying budget ($)" type="number" value={budget}
              onChange={setBudget} min="0" step="0.01" placeholder="e.g. 2000" />
          </div>
          {err && <Err msg={err} />}
          <div className="flex flex-wrap gap-2">
            <button type="submit" disabled={saving} className="btn-accent">
              {saving ? "Saving…" : "Save strategy"}
            </button>
            <button type="button" className="btn" onClick={() => { setOpen(false); setErr(""); }}>
              Cancel
            </button>
          </div>
          <Note>Target and milestone date must be set together. Target must precede clearance date. Budget cannot be below committed reorders ({usd(state.reserved)}).</Note>
        </form>
      )}
    </Card>
  );
}

// ─── Team import ──────────────────────────────────────────────────────────────

function UploadSection({ state, onUpdate }: { state: PlanState; onUpdate: (s: PlanState) => void }) {
  const [file, setFile] = useState<File | null>(null);
  const [authorized, setAuthorized] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [err, setErr] = useState("");
  const [showHelp, setShowHelp] = useState(false);
  const fileRef = useRef<HTMLInputElement>(null);

  async function upload(e: React.FormEvent) {
    e.preventDefault();
    if (uploading || !file || !authorized) return;
    setErr("");
    setUploading(true);
    try {
      const csv = await file.text();
      const next = await api<PlanState>(`/planning/${state.mode}/upload`,
        json({ revision: state.revision, csv, authorized: true }));
      onUpdate(next);
      setFile(null);
      setAuthorized(false);
      if (fileRef.current) fileRef.current.value = "";
    } catch (e2: unknown) {
      setErr(e2 instanceof Error ? e2.message : "Upload failed.");
    } finally {
      setUploading(false);
    }
  }

  return (
    <Card title="Import snapshot" hint="Replace the active snapshot with a new CSV.">
      <div className="flex flex-wrap gap-2 mb-4">
        <button className="btn text-sm" onClick={() => downloadCsv(state.columns)}>
          Download CSV template
        </button>
        <button className="btn text-sm" onClick={() => setShowHelp(!showHelp)}>
          {showHelp ? "Hide" : "Show"} field help
        </button>
      </div>

      {showHelp && (
        <div className="mb-4 card bg-paper p-4 text-xs space-y-1 leading-relaxed">
          {state.columns.map((col) => (
            <div key={col} className="flex flex-wrap gap-2">
              <span className="font-mono font-semibold text-accent shrink-0 w-24">{col}</span>
              <span className="text-ink/60">{FIELD_HELP[col] ?? "See documentation."}</span>
            </div>
          ))}
          <Note>
            Up to 200 styles. One category, season, channel and snapshot date per file. Leave unknown
            values blank (not zero). Zero means measured zero. Required: sku, name, as_of, pace.
          </Note>
        </div>
      )}

      <form onSubmit={upload} className="space-y-4">
        <div>
          <label className="block text-xs font-medium text-ink/60 mb-1">CSV file *</label>
          <input
            ref={fileRef}
            type="file"
            accept=".csv,text/csv"
            required
            aria-label="CSV file" className="block w-full max-w-full text-sm"
            onChange={(e) => setFile(e.target.files?.[0] ?? null)}
          />
        </div>
        <label className="flex items-start gap-2 cursor-pointer text-sm">
          <input
            type="checkbox"
            checked={authorized}
            onChange={(e) => setAuthorized(e.target.checked)}
            className="mt-0.5 accent-ink"
          />
          <span>
            I confirm this file contains only authorized data for the signed-in team, one US online category in USD,
            and no personal information. Snapshots cannot replace a newer date.
          </span>
        </label>
        {err && <Err msg={err} />}
        <button type="submit" disabled={uploading || !file || !authorized} className="btn-accent">
          {uploading ? "Uploading…" : "Upload snapshot"}
        </button>
      </form>

      {state.items.length > 0 && (
        <p className="text-xs text-ink/70 mt-3">
          Active snapshot: {state.items[0]?.style.as_of} · {state.items.length} style{state.items.length !== 1 ? "s" : ""}
        </p>
      )}
    </Card>
  );
}

// ─── Scenario table ───────────────────────────────────────────────────────────

function ScenarioTable({ item }: { item: ItemT }) {
  const holdProfit = item.options.find((o) => o.cut === 0)?.profit;
  return (
    <div className="overflow-x-auto mt-3">
      <table className="w-full text-sm">
        <thead>
          <tr className="text-left text-xs text-ink/70 border-b border-ink/10">
            <th className="pb-2 font-medium">Option</th>
            <th className="pb-2 font-medium text-right">Price</th>
            <th className="pb-2 font-medium text-right">Margin</th>
            <th className="pb-2 font-medium text-right">Break-even units</th>
            <th className="pb-2 font-medium text-right">Gross profit (hold pace)</th>
            <th className="pb-2 font-medium">Status</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-ink/5">
          {item.options.map((o) => {
            const isHold = o.cut === 0;
            const blocked = !!o.blocked;
            return (
              <tr key={o.cut} className={blocked ? "opacity-40" : ""}>
                <td className="py-2 font-medium">
                  {isHold ? "Hold" : `${o.cut}% off`}
                </td>
                <td className="py-2 text-right tabular-nums">{usd(o.price)}</td>
                <td className="py-2 text-right tabular-nums">{pct(o.margin)}</td>
                <td className="py-2 text-right tabular-nums">
                  {isHold ? <span className="text-ink/70">baseline</span> : (o.units != null ? o.units : "—")}
                </td>
                <td className="py-2 text-right tabular-nums">
                  {usd(o.profit)}
                  {!isHold && holdProfit && o.profit && !blocked && (
                    <span className="ml-1 text-xs text-ink/70">
                      ({num(o.profit) >= num(holdProfit) ? "+" : ""}
                      {usd(num(o.profit) - num(holdProfit))})
                    </span>
                  )}
                </td>
                <td className="py-2 text-xs">
                  {blocked
                    ? <span className="text-red-600">{o.blocked}</span>
                    : <span className="text-emerald-600">Eligible</span>}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
      <Note>
        Break-even is whole units needed to match hold gross profit. Profit uses projected hold-pace
        sales, capped at available supply. Not a demand forecast.
        {item.end_stock != null && ` Projected end stock at hold pace: ${item.end_stock} units.`}
      </Note>
    </div>
  );
}

// ─── Reorder section ──────────────────────────────────────────────────────────

function ReorderSection({ item }: { item: ItemT }) {
  const r = item.reorder;
  const s = item.style;
  if (item.order_reason) {
    return (
      <div className="mt-3 p-3 bg-ink/4 rounded-lg text-sm text-ink/60">
        Reorder: {item.order_reason}
      </div>
    );
  }
  if (!r) return null;
  return (
    <div className="mt-3 p-3 bg-ink/4 rounded-lg text-sm space-y-1">
      <div className="font-medium text-xs text-ink/70 uppercase tracking-wide mb-2">Reorder analysis</div>
      <div className="grid grid-cols-2 md:grid-cols-3 gap-x-6 gap-y-1 text-sm">
        <div><span className="text-ink/70">At delivery:</span> {r.at_delivery} units</div>
        <div><span className="text-ink/70">Requested:</span> {r.requested} units</div>
        <div><span className="text-ink/70">Budget-limited qty:</span> {r.units} units</div>
        <div><span className="text-ink/70">Spend:</span> {usd(r.spend)}</div>
        <div><span className="text-ink/70">Overage:</span> {usd(r.overage)}</div>
        <div><span className="text-ink/70">Remaining budget:</span> {usd(r.remaining)}</div>
      </div>
      {num(r.overage) > 0 && (
        <p className="text-xs text-amber-700">
          Requested quantity exceeds budget. A separately authorized budget revision is required
          before accepting an overage.
        </p>
      )}
      {r.requested === 0 && <p>No reorder needed at the current pace.</p>}
      {r.requested > 0 && r.units === 0 && (
        <p className="text-xs text-red-700">
          No units fit within budget and minimum order ({s.minimum} units). Consider increasing the budget.
        </p>
      )}
    </div>
  );
}

// ─── Decision form ────────────────────────────────────────────────────────────

type DecisionAction = "hold" | "markdown" | "reorder" | "defer" | "reject" | "dispute";

function DecideForm({ item, state, onUpdate }: {
  item: ItemT; state: PlanState; onUpdate: (s: PlanState) => void;
}) {
  const user = useCurrentUser();
  const [open, setOpen] = useState(false);
  const [action, setAction] = useState<DecisionAction>(item.missing.length ? "defer" : "hold");
  const [cut, setCut] = useState(String(item.options.find(o => o.cut > 0 && !o.blocked)?.cut ?? 0));
  const [units, setUnits] = useState(() => {
    const r = item.reorder;
    if (!r) return "";
    return String(r.units > 0 ? r.units : (item.style.minimum ?? ""));
  });
  const [owner, setOwner] = useState(user.name || user.email);
  const [note, setNote] = useState("");
  const [review, setReview] = useState("");
  const [saving, setSaving] = useState(false);
  const [err, setErr] = useState("");

  const s = item.style;
  const eligibleOptions = item.options.filter((o) => o.cut > 0 && !o.blocked);
  const r = item.reorder;
  const hasData = item.missing.length === 0;
  const hasPriorOpen = item.last_id != null && state.history.some(
    (d) => d.sku === s.sku && ["hold", "markdown", "reorder"].includes(d.action) && !d.execution
  );

  if (user.role === "viewer") return null;

  function valueForAction(): number {
    if (action === "hold") return 0;
    if (action === "markdown") return parseInt(cut, 10) || 0;
    if (action === "reorder") return parseInt(units, 10) || 0;
    return 0;
  }

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    if (saving) return;
    setErr("");
    setSaving(true);
    try {
      const next = await api<PlanState>(`/planning/${state.mode}/decide`, json({
        revision: state.revision,
        sku: s.sku,
        action,
        value: valueForAction(),
        owner,
        note,
        review,
      }));
      onUpdate(next);
      setOpen(false);
      setNote("");
      setReview("");
    } catch (e2: unknown) {
      setErr(e2 instanceof Error ? e2.message : "Failed to record decision.");
    } finally {
      setSaving(false);
    }
  }

  if (!open) {
    return (
      <button
        className="btn text-sm mt-3"
        onClick={() => setOpen(true)}
        disabled={hasPriorOpen}
        title={hasPriorOpen ? "Resolve the prior open decision first." : ""}
      >
        Record decision
      </button>
    );
  }

  return (
    <form onSubmit={submit} className="mt-3 space-y-4 border-t border-ink/10 pt-4">
      <div className="text-xs font-semibold text-ink/70 uppercase tracking-wide">Record decision</div>

      {/* Action */}
      <div>
        <label className="block text-xs font-medium text-ink/60 mb-1">Action *</label>
        <div className="flex flex-wrap gap-2">
          {(["hold", "markdown", "reorder", "defer", "reject", "dispute"] as const).map((a) => {
            const disabled =
              (a === "hold" && !hasData) ||
              (a === "markdown" && (!hasData || eligibleOptions.length === 0)) ||
              (a === "reorder" && (!hasData || !r || r.units === 0));
            return (
              <button
                key={a}
                type="button"
                disabled={disabled}
                onClick={() => { setAction(a); setErr(""); }}
                className={`px-3 py-1.5 rounded-lg border text-sm capitalize transition-colors
                  ${action === a
                    ? "bg-ink text-white border-ink"
                    : "border-ink/15 hover:bg-ink/5 disabled:opacity-30 disabled:pointer-events-none"}`}
              >
                {a === "markdown" ? "Markdown" : a.charAt(0).toUpperCase() + a.slice(1)}
              </button>
            );
          })}
        </div>
        {action === "hold" && !hasData && (
          <p className="text-xs text-amber-700 mt-1">Complete missing inputs before recording an action decision.</p>
        )}
        {action === "markdown" && eligibleOptions.length === 0 && hasData && (
          <p className="text-xs text-amber-700 mt-1">No eligible markdown steps.</p>
        )}
      </div>

      {/* Markdown step */}
      {action === "markdown" && eligibleOptions.length > 0 && (
        <div>
          <label className="block text-xs font-medium text-ink/60 mb-1">Price step *</label>
          <div className="flex flex-wrap gap-2">
            {eligibleOptions.map((o) => (
              <button
                key={o.cut}
                type="button"
                onClick={() => setCut(String(o.cut))}
                className={`px-3 py-1.5 rounded-lg border text-sm tabular-nums transition-colors
                  ${cut === String(o.cut)
                    ? "bg-ink text-white border-ink"
                    : "border-ink/15 hover:bg-ink/5"}`}
              >
                {o.cut}% off — {usd(o.price)} ({pct(o.margin)})
              </button>
            ))}
          </div>
        </div>
      )}

      {/* Reorder units */}
      {action === "reorder" && r && r.units > 0 && (
        <div>
          <label className="block text-xs font-medium text-ink/60 mb-1">
            Units * (pack of {s.pack}, min {s.minimum}, max {r.units})
          </label>
          <input
            type="number"
            value={units}
            onChange={(e) => setUnits(e.target.value)}
            min={String(s.minimum)}
            max={String(r.units)}
            step={String(s.pack)}
            required
            className="field text-sm w-40"
          />
          {units && (
            <p className="text-xs text-ink/70 mt-1">
              Spend: {usd(num(s.cost) * parseInt(units || "0", 10))} ·
              Remaining budget after: {usd(num(state.remaining ?? "0") - num(s.cost) * parseInt(units || "0", 10))}
            </p>
          )}
        </div>
      )}

      <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
        <Field label="Owner *" value={owner} onChange={setOwner} required />
        <Field label="Review date *" type="date" value={review} onChange={setReview}
          min={todayISO()} required />
      </div>

      <div>
        <label className="block text-xs font-medium text-ink/60 mb-1">Reason / note *</label>
        <textarea
          value={note}
          onChange={(e) => setNote(e.target.value)}
          required
          maxLength={500}
          rows={3}
          className="field text-sm resize-none"
          placeholder="State the reason for this decision."
        />
        <p className="text-xs text-ink/70 mt-1 text-right">{note.length}/500</p>
      </div>

      {err && <Err msg={err} />}

      <div className="flex flex-wrap gap-2">
        <button type="submit" disabled={saving} className="btn-accent">
          {saving ? "Recording…" : "Record decision"}
        </button>
        <button type="button" className="btn" onClick={() => { setOpen(false); setErr(""); }}>
          Cancel
        </button>
      </div>

      <Note>
        Recorded decisions are advisory and append-only. Confirm any execution separately after it
        happens outside Pendulum. No orders or price changes are sent.
      </Note>
    </form>
  );
}

// ─── Item row ─────────────────────────────────────────────────────────────────

function ItemRow({ item, state, onUpdate }: {
  item: ItemT; state: PlanState; onUpdate: (s: PlanState) => void;
}) {
  const [expanded, setExpanded] = useState(false);
  const s = item.style;
  const color = statusColor(item.status);
  const stale = (item.missing ?? []).includes("fresh snapshot");

  return (
    <li className="border-b border-ink/10 last:border-0">
      <button
        className="w-full text-left px-4 py-3 hover:bg-ink/2 transition-colors"
        onClick={() => setExpanded(!expanded)}
        aria-expanded={expanded}
      >
        <div className="flex flex-wrap items-start justify-between gap-x-4 gap-y-1">
          <div className="min-w-0">
            <span className="font-semibold">{s.name}</span>
            <span className="ml-2 text-xs text-ink/70 font-mono">{s.sku}</span>
            {item.reviewed && <span className="ml-2 text-xs text-emerald-600">Reviewed</span>}
            {stale && <span className="ml-2 text-xs text-amber-600">Stale data</span>}
            {s.campaign === "yes" && <span className="ml-2 text-xs text-blue-600">Campaign</span>}
            {s.protected === "yes" && <span className="ml-2 text-xs text-ink/70">Protected</span>}
          </div>
          <div className="flex flex-wrap items-center gap-2 min-w-0">
            <Badge label={item.status} color={color} />
            {item.sell_through != null && (
              <span className="text-xs text-ink/70 tabular-nums">{pct(item.sell_through)} ST</span>
            )}
            {item.required != null && (
              <span className="text-xs text-ink/70 tabular-nums">
                need {num(item.required).toFixed(1)}/wk vs {num(s.pace).toFixed(1)} recent
              </span>
            )}
          </div>
        </div>
        {item.missing.length > 0 && (
          <p className="text-xs text-amber-700 mt-1">
            Missing: {item.missing.join(", ")}
          </p>
        )}
      </button>

      {expanded && (
        <div className="px-4 pb-4">
          {/* Key figures */}
          <div className="grid grid-cols-2 md:grid-cols-4 gap-3 mb-3">
            <div className="card bg-paper p-3">
              <div className="text-xs text-ink/70">Price / cost</div>
              <div className="font-semibold tabular-nums">{usd(s.price)} / {usd(s.cost)}</div>
            </div>
            <div className="card bg-paper p-3">
              <div className="text-xs text-ink/70">Stock + inbound</div>
              <div className="font-semibold tabular-nums">
                {s.stock ?? "—"} + {s.inbound ?? "—"}
              </div>
            </div>
            <div className="card bg-paper p-3">
              <div className="text-xs text-ink/70">Pace (net/wk)</div>
              <div className="font-semibold tabular-nums">{num(s.pace).toFixed(1)}</div>
            </div>
            <div className="card bg-paper p-3">
              <div className="text-xs text-ink/70">Days to clearance</div>
              <div className="font-semibold tabular-nums">{item.days ?? "—"}</div>
            </div>
          </div>

          {item.gap != null && item.required != null && (
            <p className="text-sm text-ink/60 mb-3">
              Gap to target: {item.gap} units by {fmtDate(state.plan.target_date)}
              — needs {num(item.required).toFixed(1)}/wk vs {num(s.pace).toFixed(1)} recent.
            </p>
          )}

          {item.missing.length > 0 && (
            <div className="p-3 bg-amber-50 border border-amber-200 rounded-lg text-sm text-amber-800 mb-3">
              <strong>Scenario unavailable.</strong> Missing inputs: {item.missing.join(", ")}.
              {stale && " Snapshot older than 7 days — scenarios are locked."}
            </div>
          )}

          {item.missing.length === 0 && item.options.length > 0 && (
            <ScenarioTable item={item} />
          )}

          {(item.reorder || item.order_reason) && (
            <ReorderSection item={item} />
          )}

          <DecideForm item={item} state={state} onUpdate={onUpdate} />
        </div>
      )}
    </li>
  );
}

// ─── Execute form ─────────────────────────────────────────────────────────────

function ExecuteForm({ decision, state, onUpdate }: {
  decision: DecisionT; state: PlanState; onUpdate: (s: PlanState) => void;
}) {
  const [open, setOpen] = useState(false);
  const [executed, setExecuted] = useState<"yes" | "no" | "">("");
  const [when, setWhen] = useState("");
  const [actualPrice, setActualPrice] = useState(
    decision.choice?.price ?? ""
  );
  const [actualUnits, setActualUnits] = useState(String(decision.value));
  const [saving, setSaving] = useState(false);
  const [err, setErr] = useState("");

  if (useCurrentUser().role === "viewer") return null;
  const isReorder = decision.action === "reorder";

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    if (saving || executed === "") return;
    setErr("");
    setSaving(true);
    try {
      const body: Record<string, unknown> = {
        revision: state.revision,
        executed: executed === "yes",
        when,
      };
      if (executed === "yes") {
        if (isReorder) body.units = parseInt(actualUnits, 10);
        else body.actual_price = actualPrice;
      }
      const next = await api<PlanState>(`/planning/${state.mode}/execute/${decision.id}`, json(body));
      onUpdate(next);
      setOpen(false);
    } catch (e2: unknown) {
      setErr(e2 instanceof Error ? e2.message : "Failed to record execution.");
    } finally {
      setSaving(false);
    }
  }

  if (!open) {
    return (
      <button className="btn text-sm" onClick={() => setOpen(true)}>
        Confirm or cancel execution
      </button>
    );
  }

  const decisionDate = fmtDate(decision.stamp);

  return (
    <form onSubmit={submit} className="space-y-4 mt-2">
      <div className="text-xs font-semibold text-ink/70 uppercase tracking-wide">Record execution</div>

      <div>
        <label className="block text-xs font-medium text-ink/60 mb-1">Was this carried out? *</label>
        <div className="flex flex-wrap gap-2">
          {(["yes", "no"] as const).map((v) => (
            <button key={v} type="button"
              onClick={() => setExecuted(v)}
              className={`px-4 py-1.5 rounded-lg border text-sm transition-colors
                ${executed === v ? "bg-ink text-white border-ink" : "border-ink/15 hover:bg-ink/5"}`}>
              {v === "yes" ? "Yes — executed" : "No — did not proceed"}
            </button>
          ))}
        </div>
      </div>

      <Field label="Date *" type="date" value={when} onChange={setWhen}
        min={decisionDate} max={todayISO()} required />

      {executed === "yes" && !isReorder && (
        <Field label={`Actual price ($) — approved was ${usd(decision.choice?.price)}`}
          type="number" value={String(actualPrice)} onChange={setActualPrice}
          min="0" step="0.01" required />
      )}

      {executed === "yes" && isReorder && (
        <Field label={`Units — approved was ${decision.value}`}
          type="number" value={actualUnits} onChange={setActualUnits}
          min="1" required />
      )}

      {err && <Err msg={err} />}

      <div className="flex flex-wrap gap-2">
        <button type="submit" disabled={saving || executed === ""} className="btn-accent">
          {saving ? "Recording…" : "Record execution"}
        </button>
        <button type="button" className="btn" onClick={() => { setOpen(false); setErr(""); }}>
          Cancel
        </button>
      </div>
      <Note>
        Record the execution only after it happens outside Pendulum. This record is append-only.
        If the actual price or quantity differs from the approved choice, cancel the decision and
        record a new one.
      </Note>
    </form>
  );
}

// ─── Outcome form ─────────────────────────────────────────────────────────────

function OutcomeForm({ decision, state, onUpdate }: {
  decision: DecisionT; state: PlanState; onUpdate: (s: PlanState) => void;
}) {
  const [open, setOpen] = useState(false);
  const [netUnits, setNetUnits] = useState("");
  const [revenue, setRevenue] = useState("");
  const [stockEnd, setStockEnd] = useState("");
  const [context, setContext] = useState("");
  const [saving, setSaving] = useState(false);
  const [err, setErr] = useState("");

  if (useCurrentUser().role === "viewer") return null;
  const reviewDate = decision.review;
  const today = todayISO();
  const windowOpen = today >= reviewDate;

  if (!open) {
    return (
      <button className="btn text-sm" onClick={() => setOpen(true)} disabled={!windowOpen}
        title={!windowOpen ? `Review window opens ${reviewDate}` : ""}>
        Record outcome
        {!windowOpen && <span className="ml-1 text-xs text-ink/70">(opens {reviewDate})</span>}
      </button>
    );
  }

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    if (saving) return;
    setErr("");
    setSaving(true);
    try {
      const next = await api<PlanState>(`/planning/${state.mode}/outcome/${decision.id}`, json({
        revision: state.revision,
        net_units: parseInt(netUnits, 10),
        revenue,
        stock: parseInt(stockEnd, 10),
        context,
      }));
      onUpdate(next);
      setOpen(false);
    } catch (e2: unknown) {
      setErr(e2 instanceof Error ? e2.message : "Failed to record outcome.");
    } finally {
      setSaving(false);
    }
  }

  const exec = decision.execution!;
  const style = decision.evidence.style;
  const baseline = num(style.pace) * ((new Date(reviewDate).getTime() - new Date(exec.when).getTime()) / (1000 * 86400) + 1) / 7;

  return (
    <form onSubmit={submit} className="space-y-4 mt-2">
      <div className="text-xs font-semibold text-ink/70 uppercase tracking-wide">Record outcome</div>
      <div className="p-3 bg-ink/4 rounded-lg text-sm space-y-1">
        <div><span className="text-ink/70">Executed:</span> {fmtDate(exec.when)} · review window: {fmtDate(exec.when)} to {reviewDate}</div>
        <div><span className="text-ink/70">Baseline pace:</span> {num(style.pace).toFixed(1)} net/wk ≈ {baseline.toFixed(1)} net units expected over window</div>
      </div>

      <div className="grid grid-cols-1 sm:grid-cols-2 md:grid-cols-3 gap-4">
        <Field label="Net units sold *" type="number" value={netUnits} onChange={setNetUnits}
          min="-10000000" required />
        <Field label="Net revenue ($) *" type="number" value={revenue} onChange={setRevenue}
          min="0" step="0.01" required />
        <Field label="Closing stock *" type="number" value={stockEnd} onChange={setStockEnd}
          min="0" required />
      </div>

      <div>
        <label className="block text-xs font-medium text-ink/60 mb-1">Context / confounders *</label>
        <textarea
          value={context}
          onChange={(e) => setContext(e.target.value)}
          required maxLength={500} rows={3}
          className="field text-sm resize-none"
          placeholder="Note any overlapping campaigns, stockouts, returns in progress, or other factors. Variance cannot establish causation."
        />
        <p className="text-xs text-ink/70 mt-1 text-right">{context.length}/500</p>
      </div>

      {err && <Err msg={err} />}

      <div className="flex flex-wrap gap-2">
        <button type="submit" disabled={saving} className="btn-accent">
          {saving ? "Recording…" : "Record outcome"}
        </button>
        <button type="button" className="btn" onClick={() => { setOpen(false); setErr(""); }}>
          Cancel
        </button>
      </div>
      <Note>
        Before/after comparisons are descriptive. A claim of incremental lift requires an
        appropriate comparison group. Flag campaign overlaps, missing days and returns in progress.
      </Note>
    </form>
  );
}

// ─── History item ─────────────────────────────────────────────────────────────

function HistoryItem({ decision, state, onUpdate }: {
  decision: DecisionT; state: PlanState; onUpdate: (s: PlanState) => void;
}) {
  const [expanded, setExpanded] = useState(false);
  const d = decision;
  const style = d.evidence.style;
  const canExecute = !!d.choice && !d.execution;
  const canOutcome = d.execution?.executed && !d.outcome;

  const actionLabel = d.action === "markdown"
    ? `Markdown ${d.value}% off`
    : d.action === "reorder"
    ? `Reorder ${d.value} units`
    : d.action.charAt(0).toUpperCase() + d.action.slice(1);

  return (
    <li className="border-b border-ink/10 last:border-0">
      <button
        className="w-full text-left px-4 py-3 hover:bg-ink/2 transition-colors"
        onClick={() => setExpanded(!expanded)}
        aria-expanded={expanded}
      >
        <div className="flex flex-wrap items-start justify-between gap-2">
          <div>
            <span className="font-medium">{style.name}</span>
            <span className="ml-2 text-xs font-mono text-ink/70">{style.sku}</span>
            <span className="ml-3 text-sm text-ink/60">{actionLabel}</span>
          </div>
          <div className="flex flex-wrap gap-2 items-center text-xs min-w-0">
            {d.execution?.executed && <Badge label="Executed" color="green" />}
            {d.execution && !d.execution.executed && <Badge label="Not executed" color="gray" />}
            {!d.execution && d.choice && <Badge label="Awaiting execution" color="amber" />}
            {d.outcome && <Badge label="Outcome recorded" color="blue" />}
            <span className="text-ink/70">{fmtDate(d.stamp)}</span>
          </div>
        </div>
        <div className="text-xs text-ink/70 mt-0.5">
          Owner: {d.owner} · Review: {fmtDate(d.review)} · {d.note.slice(0, 80)}{d.note.length > 80 ? "…" : ""}
        </div>
      </button>

      {expanded && (
        <div className="px-4 pb-4 text-sm space-y-4">
          {/* Frozen evidence summary */}
          <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
            <div className="card bg-paper p-3">
              <div className="text-xs text-ink/70">Price at decision</div>
              <div className="font-semibold">{usd(style.price)}</div>
            </div>
            <div className="card bg-paper p-3">
              <div className="text-xs text-ink/70">Cost at decision</div>
              <div className="font-semibold">{usd(style.cost)}</div>
            </div>
            <div className="card bg-paper p-3">
              <div className="text-xs text-ink/70">Strategy floor</div>
              <div className="font-semibold">{d.plan.floor != null ? `${d.plan.floor}%` : "—"}</div>
            </div>
            <div className="card bg-paper p-3">
              <div className="text-xs text-ink/70">Snapshot date</div>
              <div className="font-semibold">{fmtDate(style.as_of)}</div>
            </div>
          </div>

          <div>
            <div className="text-xs font-medium text-ink/70 uppercase tracking-wide mb-1">Full note</div>
            <p className="text-sm text-ink/70">{d.note}</p>
          </div>

          {d.choice && (
            <div className="p-3 bg-ink/4 rounded-lg space-y-1">
              <div className="text-xs font-semibold text-ink/70 uppercase tracking-wide mb-1">Approved choice</div>
              {d.action === "reorder" ? (
                <div>{d.value} units · {usd((d.evidence as ItemT & { style: StyleT }).style.cost)} cost/unit</div>
              ) : (
                <div>{d.value === 0 ? "Hold" : `${d.value}% off`} · {usd(d.choice.price)} · {pct(d.choice.margin)} margin · break-even {d.choice.units ?? "—"} units</div>
              )}
            </div>
          )}

          {d.execution && (
            <div className="p-3 bg-ink/4 rounded-lg space-y-1">
              <div className="text-xs font-semibold text-ink/70 uppercase tracking-wide mb-1">Execution</div>
              {d.execution.executed ? (
                <div>
                  Executed {fmtDate(d.execution.when)} by {d.execution.actor}
                  {d.execution.actual_price && ` · actual price ${usd(d.execution.actual_price)}`}
                  {d.execution.units && ` · ${d.execution.units} units`}
                </div>
              ) : (
                <div>Not executed · recorded {fmtDate(d.execution.when)} by {d.execution.actor}</div>
              )}
            </div>
          )}

          {d.outcome && (
            <div className="p-3 bg-ink/4 rounded-lg space-y-1">
              <div className="text-xs font-semibold text-ink/70 uppercase tracking-wide mb-1">Outcome</div>
              <div>Net units: {d.outcome.net_units} · Revenue: {usd(d.outcome.revenue)} · End stock: {d.outcome.stock}</div>
              <div className="text-ink/60">Baseline: {d.outcome.baseline_units} units · Variance: {d.outcome.unit_variance} units · Gross profit: {usd(d.outcome.gross_profit)}</div>
              <p className="text-ink/70 italic text-xs mt-1">{d.outcome.context}</p>
              <Note>Variance is descriptive. It cannot establish whether the decision caused performance differences.</Note>
            </div>
          )}

          {canExecute && (
            <ExecuteForm decision={d} state={state} onUpdate={onUpdate} />
          )}

          {canOutcome && (
            <OutcomeForm decision={d} state={state} onUpdate={onUpdate} />
          )}
        </div>
      )}
    </li>
  );
}

// ─── Main page ────────────────────────────────────────────────────────────────

type Mode = "demo" | "team";

export default function DecisionsPage() {
  const [mode, setMode] = useState<Mode>("demo");
  const [state, setState] = useState<PlanState | null>(null);
  const [loading, setLoading] = useState(true);
  const [failed, setFailed] = useState(false);

  const generation = useRef(0);
  async function load(m: Mode) {
    const request = ++generation.current;
    setLoading(true);
    setFailed(false);
    try {
      const s = await api<PlanState>(`/planning/${m}`);
      if (request === generation.current) setState(s);
    } catch {
      if (request === generation.current) setFailed(true);
    } finally {
      if (request === generation.current) setLoading(false);
    }
  }

  useEffect(() => { load(mode); }, [mode]);

  function switchMode(m: Mode) {
    if (m === mode) return;
    generation.current++;
    setState(null);
    setMode(m);
  }

  const currentGeneration = generation.current;
  function onUpdate(next: PlanState) {
    if (currentGeneration === generation.current) setState(next);
  }

  const viewer = useCurrentUser().role === "viewer";
  const pendingExec = state?.history.filter((d) => d.choice && !d.execution) ?? [];
  const pendingOutcome = state?.history.filter((d) => d.execution?.executed && !d.outcome) ?? [];

  return (
    <div className="space-y-6 [overflow-wrap:anywhere]">
      {/* Header */}
      <header>
        <h1 className="font-display text-4xl font-bold">Decision Center</h1>
        <p className="mt-2 text-sm text-ink/60 max-w-2xl">
          Weekly trade planning — advisory pilot. No orders, price changes or customer records.
          Confirm costs, stock, lead times and campaign context independently before acting.
        </p>
      </header>

      {viewer && <Note>Read-only access. A team editor can record decisions and import data.</Note>}
      {/* Mode tabs */}
      <div className="flex gap-1 p-1 bg-ink/5 rounded-xl w-fit">
        {(["demo", "team"] as const).map((m) => (
          <button
            key={m}
            aria-pressed={mode === m}
            onClick={() => switchMode(m)}
            className={`px-5 py-2 rounded-lg text-sm font-medium transition-colors ${
              mode === m ? "bg-white shadow-sm text-ink" : "text-ink/70 hover:text-ink"
            }`}
          >
            {m === "demo" ? "Demo" : "Team"}
          </button>
        ))}
      </div>

      {mode === "demo" && (
        <div className="text-xs text-ink/70 p-3 bg-ink/4 rounded-lg max-w-2xl">
          <strong>Demo workspace.</strong> Synthetic US womenswear. SK01 has 77 net sales, 103 stock,
          6 units/wk pace. SH02 has strong pace. DR03 moderate. JK04 incomplete.
          Your team shares this exercise. It stays separate from the Team workspace.
        </div>
      )}

      {mode === "team" && (
        <div className="text-xs text-ink/70 p-3 bg-ink/4 rounded-lg max-w-2xl">
          <strong>Team workspace.</strong> Shared with all members of your team.
          Imports replace the current view. Previously uploaded costs and stock remain stored. Decisions, executions and outcomes are recorded here.
        </div>
      )}

      {failed && (
        <div className="card p-6">
          <p role="alert" className="text-sm">Unable to load the decision center.</p>
          <button className="btn mt-3" onClick={() => load(mode)}>Retry</button>
        </div>
      )}

      {loading && !state && (
        <div className="space-y-4">
          {[1, 2, 3].map((i) => (
            <div key={i} className="card p-5 animate-pulse h-20" />
          ))}
        </div>
      )}

      {state && (
        <>
          {/* Budget summary */}
          {state.plan.budget != null && (
            <div className="flex flex-wrap gap-4 text-sm">
              <div className="card px-4 py-2.5">
                <span className="text-ink/70">Budget: </span>
                <span className="font-semibold tabular-nums">{usd(state.plan.budget)}</span>
              </div>
              <div className="card px-4 py-2.5">
                <span className="text-ink/70">Reserved: </span>
                <span className="font-semibold tabular-nums">{usd(state.reserved)}</span>
              </div>
              <div className="card px-4 py-2.5">
                <span className="text-ink/70">Remaining: </span>
                <span className={`font-semibold tabular-nums ${num(state.remaining ?? 0) < 0 ? "text-red-700" : ""}`}>
                  {usd(state.remaining)}
                </span>
              </div>
            </div>
          )}

          {/* Pending attention */}
          {(pendingExec.length > 0 || pendingOutcome.length > 0) && (
            <div className="card p-4 border-amber-200 bg-amber-50">
              <div className="text-sm font-semibold text-amber-800 mb-1">Needs attention</div>
              <ul className="text-sm text-amber-700 space-y-0.5">
                {pendingExec.map((d) => (
                  <li key={d.id}>· {d.evidence.style.name} — confirm or cancel execution (by {fmtDate(d.review)})</li>
                ))}
                {pendingOutcome.map((d) => (
                  <li key={d.id}>
                    · {d.evidence.style.name} — record outcome
                    {todayISO() >= d.review
                      ? " (window open)"
                      : ` (opens ${fmtDate(d.review)})`}
                  </li>
                ))}
              </ul>
            </div>
          )}

          {/* Strategy */}
          <StrategyForm state={state} onUpdate={onUpdate} />

          {/* Import (team only) */}
          {mode === "team" && !viewer && (
            <UploadSection state={state} onUpdate={onUpdate} />
          )}

          {/* Weekly agenda */}
          <section>
            <div className="flex items-baseline justify-between mb-3">
              <h2 className="font-display text-2xl font-bold">
                Weekly agenda
                {state.items.length > 0 && (
                  <span className="ml-2 text-base font-normal text-ink/70">
                    {state.items.length} style{state.items.length !== 1 ? "s" : ""}
                  </span>
                )}
              </h2>
              <span className="text-xs text-ink/70">
                Snapshot {state.items[0]?.style.as_of ?? "pending"} · ranked by priority
              </span>
            </div>

            {state.items.length === 0 && mode === "demo" && (
              <div className="card p-8 text-sm text-ink/60 text-center">
                Demo data loading…
              </div>
            )}

            {state.items.length === 0 && mode === "team" && (
              <div className="card p-8 text-sm text-ink/60 text-center">
                No styles yet. Upload a CSV snapshot to populate the agenda.
              </div>
            )}

            {state.items.length > 0 && (
              <ul className="card divide-y divide-ink/10">
                {state.items.map((item) => (
                  <ItemRow key={item.style.sku} item={item} state={state} onUpdate={onUpdate} />
                ))}
              </ul>
            )}
          </section>

          {/* History */}
          <section>
            <h2 className="font-display text-2xl font-bold mb-3">
              Decision history
              {state.history.length > 0 && (
                <span className="ml-2 text-base font-normal text-ink/70">
                  {state.history.length} record{state.history.length !== 1 ? "s" : ""}
                </span>
              )}
            </h2>

            {state.history.length === 0 && (
              <div className="card p-8 text-sm text-ink/60 text-center">
                No decisions recorded yet.
              </div>
            )}

            {state.history.length > 0 && (
              <ul className="card divide-y divide-ink/10">
                {state.history.map((d) => (
                  <HistoryItem key={d.id} decision={d} state={state} onUpdate={onUpdate} />
                ))}
              </ul>
            )}
          </section>

          <Note>
            Revision {state.revision} · mode {state.mode} · strategy version {state.plan_version}.
            All decisions are advisory and append-only. Strategy, upload, decision, execution and
            outcome events cannot be modified. Record confounders in context notes.
          </Note>
        </>
      )}
    </div>
  );
}
