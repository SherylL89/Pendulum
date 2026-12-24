"use client";

import { useParams } from "next/navigation";

import Link from "next/link";
import SignalEvidence, { ConfidenceChip } from "@/components/SignalEvidence";
import Swatch from "@/components/Swatch";
import { formatDate, formatSummary, TYPE_LABEL, type SignalHistory } from "@/lib/signals";
import { useApi } from "@/lib/useApi";

/** Every signal of one product. /product/[id] shows its prices and variants. */
export default function SignalProduct() {
  const params = useParams<{ id: string }>();
  const { data: p, failed } = useApi<SignalHistory>(`/signals/${params.id}`);

  return (
    <div className="space-y-5 [overflow-wrap:anywhere] [&_table]:min-w-[28rem]">
      <Link href="/signals" className="text-sm text-accentDark font-medium hover:underline">Back to signals</Link>
      {failed && <p role="alert">Unable to load data.</p>}
      {!p && !failed && <p className="text-sm text-ink/75">Loading product…</p>}
      {p && (
        <>
          <div className="flex flex-col sm:flex-row gap-4">
            <Swatch hue={(p.product_id * 47) % 360} src={p.image_url} className="h-24 w-20 sm:h-40 sm:w-32 shrink-0" />
            <div>
              <h1 className="font-display text-2xl sm:text-4xl font-bold">{p.name}</h1>
              <p className="mt-2 text-ink/75">{[p.brand, p.category].filter(Boolean).join(", ")}</p>
              <p className="text-sm text-ink/75">Observed at {p.source.replace(/^https?:\/\//, "")}</p>
              <Link href={`/product/${p.product_id}`} className="mt-2 inline-block text-sm text-accentDark font-medium hover:underline">View prices and variants</Link>
            </div>
          </div>

          <section className="space-y-3">
            <h2 className="font-display text-2xl font-bold">Signals</h2>
            {p.signals.length === 0 && <p className="text-sm text-ink/75">No signals for this product yet.</p>}
            {p.signals.map((s) => (
              <div key={`${s.observed_on}-${s.signal_type}`} className="card p-4 sm:p-5">
                <div className="flex flex-wrap items-center gap-3 text-sm">
                  <span className="font-semibold">{TYPE_LABEL[s.signal_type]}</span>
                  <ConfidenceChip value={s.confidence} />
                  <time dateTime={s.observed_on} className="text-ink/75">{formatDate(s.observed_on)}</time>
                </div>
                <p className="mt-2 text-sm">{formatSummary(s.summary)}</p>
                <div className="mt-2"><SignalEvidence changes={s.evidence} currency={p.currency} /></div>
              </div>
            ))}
          </section>

          {p.changes.length > 0 && (
            <section className="space-y-3">
              <h2 className="font-display text-2xl font-bold">All observed availability changes</h2>
              <div className="card p-4 sm:p-5"><SignalEvidence changes={p.changes} currency={p.currency} /></div>
            </section>
          )}
        </>
      )}
    </div>
  );
}
