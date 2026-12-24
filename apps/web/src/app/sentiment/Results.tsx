import type { preview } from "./preview";

type Report = ReturnType<typeof preview>;
const heading = "font-display text-xl font-bold";
const hint = "text-sm text-ink/70";
function share(n: number, total: number) {
  return total ? `${n} of ${total} (${(100 * n / total).toFixed(1)}%)` : "No sample";
}

export default function Results({ data, demo }: { data: Report; demo: boolean }) {
  const fit = data.topics[0];
  return <>
    <section className="card space-y-3 p-5">
      <h2 className={heading}>{demo ? "Demo · Synthetic data" : "Local preview"} · {data.source}</h2>
      <p className="text-lg"><strong>{data.included} of {data.rows} rows included</strong> across {data.products} product IDs</p>
      <p className={hint}>{data.dated ? `${data.start} to ${data.end}` : "No valid dates"} · {data.dated} of {data.included} dated · {data.assumedEnglish} assumed English</p>
      <p className="text-sm">Excluded · {data.duplicate} likely duplicates · {data.unmatched} missing product or site reviews · {data.restricted} restricted or unclear visibility · {data.otherLanguage} non-English · {data.invalid} empty or oversized texts</p>
      <details className={hint}>
        <summary className="cursor-pointer font-semibold">Field mapping and coverage</summary>
        <p className="mt-2">Recognized fields include {data.mapped.join(", ")}. Product IDs are unverified. No catalog is connected.</p>
        <p>Of {data.included} included rows, {data.coverage.review} have review IDs, {data.coverage.variant} have variants,
          {" "}{data.coverage.rating} have 1–5 ratings and {data.coverage.source} have a source field. The file label comes from your selection.</p>
        <p>Repeated review IDs or identical normalized text on the same date count once. Without dates, text matches only within a product. Short identical reviews may merge.</p>
      </details>
    </section>
    {data.included > 0 && <section className="card overflow-hidden">
      <div className="space-y-2 p-5">
        <h2 className={heading}>What reviewers mention</h2>
        <p>{share(fit.mentions, data.included)} mention fit.
          {fit.mentions > 0 && <> Of those, <strong>{share(fit.first, fit.mentions)}</strong> suggest a small fit.</>}</p>
        <p className={hint}>Each review counts once per topic. Fit uses small, large and true to size. Other topics use positive and negative sentiment.</p>
      </div>
      <div className="overflow-x-auto" tabIndex={0} role="region" aria-label="Topic counts">
        <table className="w-full whitespace-nowrap text-right text-sm tabular-nums [&_th]:p-3 [&_td]:p-3 [&_tr]:border-t [&_tr]:border-ink/10">
          <thead className="bg-paper"><tr><th className="text-left">Topic</th><th>Mentioned</th><th>Positive</th><th>Negative</th><th>Mixed</th><th>Unknown</th><th>Unmentioned</th></tr></thead>
          <tbody>{data.topics.map(t => <tr key={t.name}>
            <th scope="row" className="text-left">{t.name}</th>
            <td>{share(t.mentions, data.included)}</td>
            {t === fit ? <td colSpan={2}>{t.first} small · {t.second} large · {t.trueSize} true</td> : <><td>{t.first}</td><td>{t.second}</td></>}
            <td>{t.mixed}</td><td>{t.unknown}</td><td>{data.included - t.mentions}</td>
          </tr>)}</tbody>
        </table>
      </div>
      <p className={hint + " p-5"}>English keyword rules can miss nuance and negation. Unknown means a topic was detected without a clear signal.
        Check labels against the original file before acting. Counts describe reviews, not unique buyers or the share of units returned.
        Small samples are unstable. No rankings or validated accuracy claims.</p>
    </section>}
  </>;
}
