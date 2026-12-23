import { EVENT_LABEL, formatDate, formatPrice, type Change, type Confidence } from "@/lib/signals";

const CONFIDENCE_STYLE: Record<Confidence, string> = {
  high: "!bg-ink !text-white !border-ink",
  medium: "!border-ink font-semibold",
  low: "text-ink/60",
};

export function ConfidenceChip({ value }: { value: Confidence }) {
  return <span className={`chip capitalize ${CONFIDENCE_STYLE[value]}`}>{value}</span>;
}

/** When a change happened is only known to within two complete collections. */
function observed(c: Change) {
  if (c.event === "delisting" || c.event === "possible_delisting") {
    return `Missing since ${formatDate(c.observed_on)}` +
      (c.confirmed_on ? `, confirmed ${formatDate(c.confirmed_on)}` : ", not yet confirmed");
  }
  return c.uncertainty_days > 0
    ? `Between ${formatDate(c.previous_on)} and ${formatDate(c.observed_on)} (${c.uncertainty_days} ${c.uncertainty_days === 1 ? "day" : "days"} without complete data)`
    : formatDate(c.observed_on);
}

/** Which variants changed, when, and at what price. */
export default function SignalEvidence({ changes, currency }: { changes: Change[]; currency: string | null }) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-sm">
        <thead className="text-left text-xs text-ink/60">
          <tr>
            <th className="py-2 pr-4 font-semibold">Variant</th>
            <th className="py-2 pr-4 font-semibold">Change</th>
            <th className="py-2 pr-4 font-semibold">Observed</th>
            <th className="py-2 font-semibold">Price</th>
          </tr>
        </thead>
        <tbody>
          {changes.map((c) => (
            <tr key={`${c.variant_id}-${c.observed_on}-${c.event}`} className="border-t border-ink/10">
              <td className="py-2 pr-4">{[c.size, c.color].filter(Boolean).join(" / ") || "No size listed"}</td>
              <td className="py-2 pr-4">{EVENT_LABEL[c.event]}</td>
              <td className="py-2 pr-4">{observed(c)}</td>
              <td className="py-2 whitespace-nowrap">
                {formatPrice(c.price, currency)}
                {c.compare_at_price !== null && c.compare_at_price > c.price && (
                  <s className="ml-2 text-ink/60">{formatPrice(c.compare_at_price, currency)}</s>
                )}
                {c.marked_down && <span className="ml-2 text-ink/60">Markdown</span>}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
