import Papa from "papaparse";

export const maxBytes = 2 * 1024 * 1024;
export const sources = ["Generic CSV", "Judge.me", "Yotpo"] as const;
export type Source = typeof sources[number];

const fields = {
  review: ["review_id", "reviewid", "id"],
  product: ["product_id", "productid", "external_product_id", "product_handle", "product_sku", "sku"],
  variant: ["variant_id", "variant", "variant_sku"],
  date: ["review_date", "date", "created_at", "created_date", "review_creation_date"],
  rating: ["rating", "review_rating", "score", "review_score", "stars"],
  text: ["body", "review_content", "review_body", "review_text", "content", "text", "review"],
  language: ["language", "review_language", "locale", "lang"],
  source: ["source", "review_source"],
  type: ["review_type", "type"],
  tenant: ["tenant_id", "tenantid", "tenant", "workspace_id", "workspaceid"],
};
type Field = keyof typeof fields;

const rules = [
  ["Fit", /\b(?:fit[s]?|sizing|size[sd]?|small|large|big|tight|loose|roomy|snug)\b/, /\b(?:small|tight|snug)\b|\bsize[d]? up\b/, /\b(?:large|big|loose|roomy)\b|\bsize[d]? down\b/],
  ["Length", /\b(?:length|short|long|hem|inseam)\b/, /\b(?:perfect|great|ideal|right)\b/, /\b(?:too|very) (?:short|long)\b/],
  ["Comfort", /\b(?:comfort|comfortable|uncomfortable|comfy|itchy|scratchy)\b/, /\b(?:comfortable|comfy)\b/, /\b(?:uncomfortable|itchy|scratchy)\b/],
  ["Construction", /\b(?:quality|construction|stitching|seams?|zipper|made|sewn)\b/, /\b(?:high|great|good|excellent|solid|well|sturdy)\b/, /\b(?:poor|bad|low|cheap|broken|uneven|loose|flimsy|terrible|poorly)\b/],
  ["Durability", /\b(?:durable|durability|lasted|pilled|pilling|tore|faded|shr[aou]nk|fell apart|held up|broke)\b/, /\b(?:durable|held up|lasted years)\b/, /\b(?:pilled|pilling|tore|faded|shr[aou]nk|fell apart|broke)\b/],
  ["Fabric feel", /\b(?:fabric|material|cotton|silk|wool|linen|soft|scratchy|itchy)\b/, /\b(?:beautiful|soft|smooth|lovely|great|nice|luxurious)\b/, /\b(?:rough|scratchy|itchy|cheap|stiff|thin)\b/],
  ["Value", /\b(?:price|value|worth|overpriced|expensive|affordable)\b/, /\b(?:great|good|worth|affordable|excellent)\b/, /\b(?:poor|bad|overpriced|expensive)\b/],
  ["Return or exchange", /\b(?:return(?:s|ed|ing)?|exchange(?:s|d)?|exchanging|sent back)\b/, /\b(?:easy|simple|smooth)\b/, /\b(?:difficult|hard|slow|painful)\b/],
] as const;

function newTopics() {
  return rules.map(([name]) => ({ name, mentions: 0, first: 0, second: 0, trueSize: 0, mixed: 0, unknown: 0 }));
}

function classify(text: string, topics: ReturnType<typeof newTopics>) {
  const clauses = text.split(/[,.!?;\n]|\b(?:but|however|although|yet|and)\b/);
  rules.forEach(([name, mention, first, second], i) => {
    const matches = clauses.filter(c => mention.test(c));
    if (!matches.length) return;
    const topic = topics[i];
    topic.mentions++;
    const labels = new Set<"first" | "second" | "trueSize">();
    for (const c of matches) {
      if (/\b(?:not|never|no|isn't|wasn't|didn't|don't|doesn't)\b/.test(c)) {
        if (name === "Value" && /\bnot worth\b/.test(c)) labels.add("second");
        continue;
      }
      if (first.test(c)) labels.add("first");
      if (second.test(c)) labels.add("second");
      if (name === "Fit" && /\btrue[ -]to[ -]size\b/.test(c)) labels.add("trueSize");
    }
    if (labels.size > 1) topic.mixed++;
    else if (!labels.size) topic.unknown++;
    else for (const label of labels) topic[label]++;
  });
}

function day(value: string) {
  const date = value.match(/^\d{4}-\d{2}-\d{2}(?=$|[T ])/i)?.[0];
  return date && Number.isFinite(Date.parse(date)) && new Date(date).toISOString().startsWith(date) ? date : "";
}

const normalize = (s: string) => s.trim().toLowerCase().replace(/[^a-z0-9]+/g, "_").replace(/^_|_$/g, "");
const restricted = /^(?:review_?)?(?:is_?)?(?:private|hidden|published|public|visibility|status|curated|approved|archived|deleted|unpublished|rejected|spam)$/;
function visible(key: string, value: string) {
  if (key === "curated" && value === "ok") return true;
  if (/private|hidden|archived|deleted|unpublished|rejected|spam/.test(key)) return /^(false|0|no|n)$/.test(value);
  return /^(true|1|yes|y|public|published|approved|visible)$/.test(value);
}

export function preview(csv: string, tenant: number, source: Source) {
  if (!sources.includes(source)) throw Error("Invalid source");
  if (!Number.isSafeInteger(tenant) || tenant <= 0) throw Error("Invalid workspace");
  if (csv.length > maxBytes || /[\0\uFFFD]/.test(csv)) throw Error("Invalid file");
  const { data, errors } = Papa.parse<string[]>(csv, {
    delimiter: ",", skipEmptyLines: "greedy", preview: 5002,
  });
  if (errors.length || data.length < 2 || data.length > 5001) throw Error("Invalid CSV");
  const headers = data[0].map(normalize);
  if (headers.length > 100 || new Set(headers).size !== headers.length) throw Error("Invalid headers");
  const keys = Object.keys(fields) as Field[];
  const columns = new Map(keys.map(key => [key, fields[key].map(f => headers.indexOf(f)).find(i => i >= 0)]));
  if (columns.get("text") === undefined) throw Error("Missing review text");
  const privacy = headers.flatMap((key, i) => restricted.test(key) ? [i] : []);
  const tenantColumns = headers.flatMap((key, i) => fields.tenant.includes(key) ? [i] : []);
  const seenIds = new Set<string>(), copies = new Set<string>(), products = new Set<string>();
  const report = {
    source, rows: data.length - 1, included: 0, duplicate: 0, unmatched: 0, restricted: 0, invalid: 0,
    otherLanguage: 0, assumedEnglish: 0, dated: 0, start: "", end: "", products: 0,
    mapped: keys.filter(k => columns.get(k) !== undefined),
    coverage: { review: 0, variant: 0, rating: 0, source: 0 }, topics: newTopics(),
  };
  for (const row of data.slice(1)) {
    if (row.length !== headers.length) throw Error("Inconsistent columns");
    if (tenantColumns.some(i => row[i].trim() !== String(tenant))) throw Error("Workspace mismatch");
    const get = (k: Field) => row[columns.get(k) ?? -1]?.trim() ?? "";
    if (privacy.some(i => !visible(headers[i], normalize(row[i])))) { report.restricted++; continue; }
    const product = get("product");
    if (!product || /^(site|store|site_review|store_review|0|null|n_a)$/.test(normalize(product)) ||
        /^(site|store|site_review|store_review)$/.test(normalize(get("type")))) {
      report.unmatched++; continue;
    }
    const text = get("text").toLowerCase().replace(/’/g, "'").replace(/\s+/g, " ");
    if (!text || text.length > 10000) { report.invalid++; continue; }
    const lang = get("language");
    if (lang && !/^(en(?:[-_]\w+)?|english)$/i.test(lang)) { report.otherLanguage++; continue; }
    const id = get("review"), date = day(get("date"));
    const copy = JSON.stringify([date, text, date ? "" : product]);
    const duplicate = (id && seenIds.has(id)) || copies.has(copy);
    if (id) seenIds.add(id);
    copies.add(copy);
    if (duplicate) { report.duplicate++; continue; }
    report.included++;
    products.add(product);
    if (!lang) report.assumedEnglish++;
    if (id) report.coverage.review++;
    if (get("variant")) report.coverage.variant++;
    if (get("source")) report.coverage.source++;
    if (/^[1-5](?:\.0+)?$/.test(get("rating"))) report.coverage.rating++;
    if (date) {
      report.dated++;
      if (!report.start || date < report.start) report.start = date;
      if (date > report.end) report.end = date;
    }
    // Keep common contact patterns out of keyword matches. Never return excerpts.
    classify(text.replace(/(?:^|\s)\S*@[^\s@]+|https?:\/\/\S+|\+?\d[\d ()-]{6,}\d/g, " "), report.topics);
  }
  report.products = products.size;
  return report;
}
