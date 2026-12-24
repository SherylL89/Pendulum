"use client";

import { useMemo, useState } from "react";
import {
  channels,
  horizons,
  inventory,
  methods,
  predict,
  simulate,
  styles,
  validate,
  weekDate,
} from "./model";

const initial = { style: 6, channel: 0, horizon: 8, method: 0, promo: 2, incoming: "350", lead: "2" };
const note = "text-sm text-ink/70";
const number = (x?: number | null) => (x == null ? "—" : x.toLocaleString("en-US"));
const date = (i: number, offset = 0) =>
  new Date(Date.parse(weekDate(i)) + offset * 86400000).toLocaleDateString("en-US", {
    month: "short",
    day: "numeric",
    timeZone: "UTC",
  });

export default function Forecast() {
  const [scenario, set] = useState(initial);
  const { style, channel, horizon, method, promo, incoming, lead } = scenario;
  const { history, truth, onHand, discontinued } = useMemo(
    () => simulate(style, channel),
    [style, channel],
  );
  const scores = useMemo(
    () => horizons.flatMap((h) => methods.map((m) => ({ h, m, ...validate(history, truth, m, h) }))),
    [history, truth],
  );
  const weeks = Array.from({ length: horizon }, (_, i) => i);
  const rows = discontinued
    ? null
    : predict(
        history,
        methods[method],
        weeks.map((i) => i === promo),
      );
  const plan = rows && inventory(rows, onHand, incoming, lead);
  const total = (key: "units" | "low" | "high") => rows?.reduce((a, r) => a + r[key], 0);
  const peak = Math.max(1, ...(rows ?? []).map((r) => r.high));
  const shortages = plan?.weeks.flatMap((w, i) => (w.shortage ? [date(i)] : []));
  const usable = history.slice(-8).filter((w) => w.normal !== null).length;

  return (
    <div className="min-w-0 space-y-6">
      <header className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <span className="inline-block rounded-full bg-accent/10 px-3 py-1 text-sm font-semibold text-accent">
            Demo · Synthetic data
          </span>
          <h1 className="my-2 font-display text-4xl font-bold">Demand forecast</h1>
          <p className={note}>
            Alder &amp; Loom · Fictional retailer · January 1, 2027. No live data or orders.
          </p>
        </div>
        <button className="btn" onClick={() => set(initial)}>
          Reset demo
        </button>
      </header>
      <section className="card grid gap-4 p-5 text-sm font-semibold sm:grid-cols-2 xl:grid-cols-4">
        <label>
          Style
          <select
            className="field"
            value={style}
            onChange={(e) => set({ ...scenario, style: +e.target.value })}
          >
            {styles.map((s, i) => (
              <option key={s} value={i}>
                {s}
                {i === 47 ? " · Missing history" : i === 48 ? " · New" : i === 49 ? " · Retired" : ""}
              </option>
            ))}
          </select>
        </label>
        <label>
          Channel
          <select
            className="field"
            value={channel}
            onChange={(e) => set({ ...scenario, channel: +e.target.value })}
          >
            {channels.map((c, i) => (
              <option key={c} value={i}>
                {c}
              </option>
            ))}
          </select>
        </label>
        <label>
          Baseline
          <select
            className="field"
            value={method}
            onChange={(e) => set({ ...scenario, method: +e.target.value })}
          >
            {methods.map((m, i) => (
              <option key={m} value={i}>
                {m}
              </option>
            ))}
          </select>
        </label>
        <label>
          Horizon
          <select
            className="field"
            value={horizon}
            onChange={(e) => {
              const h = +e.target.value;
              set({ ...scenario, horizon: h, promo: promo >= h ? -1 : promo });
            }}
          >
            {horizons.map((h) => (
              <option key={h} value={h}>
                {h} weeks
              </option>
            ))}
          </select>
        </label>
        <label>
          Promotion week
          <select
            className="field"
            value={promo}
            onChange={(e) => set({ ...scenario, promo: +e.target.value })}
          >
            <option value={-1}>No promotion</option>
            {weeks.map((i) => (
              <option key={i} value={i}>
                {date(i)} – {date(i, 6)}
              </option>
            ))}
          </select>
        </label>
        <label>
          Incoming units
          <input
            className="field"
            type="number"
            min="0"
            max="100000"
            value={incoming}
            onChange={(e) => set({ ...scenario, incoming: e.target.value })}
          />
        </label>
        <label>
          Lead time (weeks)
          <input
            className="field"
            type="number"
            min="1"
            max="12"
            value={lead}
            onChange={(e) => set({ ...scenario, lead: e.target.value })}
          />
        </label>
        <div>
          On hand · all sizes<p className="mt-3 text-xl">{number(onHand)} units</p>
        </div>
      </section>

      <section className="card space-y-4 p-5">
        <h2 className="text-xl font-bold">
          {styles[style]} · {channels[channel]}
        </h2>
        <div aria-live="polite">
          {!rows ? (
            <p>
              {discontinued
                ? "Style retired."
                : usable < 4
                  ? "Too little recent history."
                  : "Last year has gaps. Try Recent average."}{" "}
              Forecast and reorder withheld.
            </p>
          ) : (
            <div className="grid gap-4 sm:grid-cols-3">
              <div>
                <p className={note}>{horizon}-week demand</p>
                <strong className="text-3xl text-accent">{number(total("units"))}</strong>
                <p className={note}>
                  Range {number(total("low"))}–{number(total("high"))} units
                </p>
              </div>
              <div>
                <p className={note}>First stockout week</p>
                <strong className="text-3xl">{shortages ? (shortages[0] ?? "None") : "—"}</strong>
                {plan && <p className={note}>{number(plan.lost)} unmet before delivery</p>}
              </div>
              <div>
                <p className={note}>Suggested extra units</p>
                <strong className="text-3xl">{number(plan?.reorder)}</strong>
                {plan && (
                  <p className={note}>
                    {plan.reorder === null ? "Delivery outside horizon" : "For delivery " + date(+lead)}
                  </p>
                )}
              </div>
            </div>
          )}
          {rows && !plan && (
            <p className="mt-3 text-amber-800">
              Stock projection and reorder withheld.{" "}
              {onHand === null
                ? "Closing stock is unknown."
                : "Enter whole units (0–100,000) and lead weeks (1–12)."}
            </p>
          )}
        </div>
        {rows && (
          <div className="overflow-x-auto">
            <table className="w-full whitespace-nowrap text-right text-sm tabular-nums">
              <thead>
                <tr className="text-ink/70">
                  <th className="py-2 text-left">Week of</th>
                  <th>Demand</th>
                  <th className="px-4">Range</th>
                  <th>Closing stock</th>
                  <th className="pl-4">Unmet units</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((r, i) => (
                  <tr key={i} className="border-t border-ink/10">
                    <th className="py-3 pr-3 text-left">
                      {date(i)} {promo === i && <span className="chip text-accent">Promo</span>}
                    </th>
                    <td>
                      <div className="flex items-center justify-end gap-3">
                        <div className="relative hidden h-3 w-full rounded bg-paper md:block">
                          <div
                            className="absolute h-full rounded bg-accent/20"
                            style={{ width: (r.high / peak) * 100 + "%" }}
                          />
                          <div
                            className="absolute h-full rounded bg-accent"
                            style={{ width: (r.units / peak) * 100 + "%" }}
                          />
                        </div>
                        {number(r.units)}
                      </div>
                    </td>
                    <td className="px-4">
                      {r.low}–{r.high}
                    </td>
                    <td>{number(plan?.weeks[i].balance)}</td>
                    <td className={plan?.weeks[i].shortage ? "font-bold text-amber-800" : ""}>
                      {number(plan?.weeks[i].shortage)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        <p className={note}>
          {usable} of 8 recent weeks usable. A 20% discount lifts gross demand 35% for one week. Incoming
          stock arrives after the lead time. Unmet units are lost. Suggested extras cover remaining
          demand on the same delivery date and are excluded from closing stock. No future returns
          assumed.
        </p>
      </section>

      <section className="card space-y-3 p-5">
        <h2 className="text-xl font-bold">Forecast validation</h2>
        <p className={note}>
          Demo · Synthetic data. Every four weeks in 2026, predict the full horizon from prior sales and
          scheduled promotions. Compare each week with hidden demand. Overlapping windows count
          separately. Methods can skip different windows.
        </p>
        <div className="overflow-x-auto">
          <table className="w-full whitespace-nowrap text-right text-sm tabular-nums">
            <thead>
              <tr>
                {[
                  "Baseline",
                  "Weeks",
                  "Windows scored",
                  "MAE (units)",
                  "WAPE",
                  "Bias (units)",
                  "Coverage",
                ].map((x) => (
                  <th key={x} className="px-2 py-2 first:text-left">
                    {x}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {scores.map((s) => (
                <tr
                  key={s.h + s.m}
                  className={s.h === horizon ? "bg-accent/5" : "border-t border-ink/10"}
                >
                  <th className="px-2 py-2 text-left">{s.m}</th>
                  <td className="px-2">{s.h}</td>
                  <td className="px-2">
                    {s.n / s.h} / {s.attempts}
                  </td>
                  {[s.mae, s.wape, s.bias, s.coverage].map((v, i) => (
                    <td key={i} className="px-2">
                      {v === null ? "—" : i % 2 ? (v * 100).toFixed(1) + "%" : v.toFixed(1)}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <p className={note}>
          MAE averages absolute errors. WAPE divides total absolute error by total demand. Positive bias
          means overprediction. Coverage counts the share inside the range. Dashes indicate unavailable
          results. Synthetic scores cannot establish merchant accuracy.
        </p>
        <details className={note}>
          <summary className="cursor-pointer font-semibold">History and range assumptions</summary>
          <p className="mt-2">
            Daily history spans 2024–26 across 50 styles, two channels and three sizes. We scale at least
            five complete, unconstrained days to a week and remove promotion lift. Both methods need four
            usable weeks in the last eight. Recent average uses their mean. Last year needs each
            corresponding week 52 weeks earlier. Ranges extend by the larger of 18% or 1.5 recent
            standard deviations adjusted for promotion, floored at zero. Totals sum weekly bounds. These
            are illustrative ranges without a guaranteed probability.
          </p>
        </details>
      </section>
    </div>
  );
}
