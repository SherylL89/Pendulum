const fabrics = ["Linen", "Cotton", "Silk", "Wool", "Denim"];
const cuts = [
  "Shirt",
  "Trouser",
  "Tunic",
  "Skirt",
  "Jacket",
  "Dress",
  "Vest",
  "Short",
  "Coat",
  "Blazer",
];
export const styles = fabrics.flatMap((f) => cuts.map((c) => f + " " + c));
export const channels = ["Online", "Stores"];
export const horizons = [4, 8, 12];
export const methods = ["Recent average", "Last year"] as const;
export type Method = (typeof methods)[number];
const sizes = ["S", "M", "L"];
const sum = (xs: number[]) => xs.reduce((a, b) => a + b, 0);
const lift = 1.35;
export const weekDate = (i: number) => new Date(Date.UTC(2027, 0, 1 + 7 * i)).toISOString().slice(0, 10);

type RecordDay = {
  price: number;
  promo: boolean;
  sales: number;
  returns: number;
  receipt: number;
  closing: number;
  constrained: boolean;
};
export type Week = { normal: number | null; promo: boolean };

// One deterministic partition of the fictional company's 50 × 2 panel.
// Jan 1 2024 through Dec 31 2026. Returns follow fulfilled orders by seven days.
export function simulate(style: number, channel: number) {
  let state = 719 + 101 * style + channel;
  function random() {
    state = (Math.imul(1664525, state) + 1013904223) >>> 0;
    return state / 4294967296;
  }
  const launch = style === 48 ? 1082 : style % 4 === 3 ? 580 : 0;
  const end = style === 49 ? 1012 : 1096;
  const rate = (18 + (style % 9) * 3) * (channel ? 0.65 : 1);
  const weights = [0.28, 0.44, 0.28];
  const stock = weights.map(() => 0);
  const fulfilled = sizes.map(() => Array<number>(7).fill(0));
  const truth: number[] = [];
  const history: Week[] = [];
  const days = Array.from({ length: 1096 }, (_, d) => {
    const week = Math.floor((d - 4) / 7);
    const promo = (week + style) % 9 === 4;
    const active = d >= launch && d < end;
    const seasonal = 1 + 0.32 * Math.cos((2 * Math.PI * (week + style * 3)) / 52);
    const missing = random() < 0.022 || (style === 47 && week >= 148);
    let total = 0;
    const records = weights.map((weight, i): RecordDay | null => {
      const mean = rate * weight * seasonal * (d % 7 >= 5 ? 1.3 : 0.88);
      const demand = active ? Math.round(mean * (promo ? lift : 1) * (0.52 + random() * 0.96)) : 0;
      total += demand;
      const returns = Math.floor(fulfilled[i][d % 7] * 0.12 + random());
      const target = Math.round(rate * weight * 15);
      const receipt =
        active && (d === launch || (d % 7 === 4 && random() > 0.14))
          ? Math.max(0, target - stock[i])
          : 0;
      const available = stock[i] + receipt + returns;
      const sales = Math.min(demand, available);
      fulfilled[i][d % 7] = sales;
      stock[i] = available - sales;
      return missing || !active
        ? null
        : {
            sales,
            returns,
            receipt,
            closing: stock[i],
            constrained: stock[i] === 0,
            price: (60 + 5 * style) * (promo ? 0.8 : 1),
            promo,
          };
    });
    if (week >= 0) truth[week] = (truth[week] ?? 0) + total;
    return records;
  });
  for (let start = 4; start < days.length; start += 7) {
    const rows = days.slice(start, start + 7);
    const usable = rows.filter((row) => row.every((x) => x && !x.constrained));
    const promo = (history.length + style) % 9 === 4;
    const normal =
      usable.length < 5
        ? null
        : (sum(usable.map((row) => sum(row.map((x) => x!.sales)))) * 7) /
          usable.length /
          (promo ? lift : 1);
    history.push({ normal, promo });
  }
  const last = days[days.length - 1];
  return {
    days,
    history,
    truth,
    discontinued: end < days.length,
    onHand: last.some((x) => !x) ? null : sum(last.map((x) => x!.closing)),
  };
}

export function predict(past: Week[], method: Method, promos: boolean[]) {
  const recent = past.slice(-8).flatMap((w) => (w.normal === null ? [] : [w.normal]));
  if (recent.length < 4 || promos.length > 12) return null;
  const mean = sum(recent) / recent.length;
  const spread = Math.sqrt(sum(recent.map((x) => (x - mean) ** 2)) / recent.length);
  const predictions = [];
  for (const [i, promo] of promos.entries()) {
    const base = method === methods[0] ? mean : past[past.length - 52 + i]?.normal;
    if (base == null) return null;
    const units = Math.round(base * (promo ? lift : 1));
    const radius = Math.ceil(Math.max(units * 0.18, 1.5 * spread * (promo ? lift : 1)));
    predictions.push({ units, low: Math.max(0, units - radius), high: units + radius });
  }
  return predictions;
}

export function validate(history: Week[], truth: number[], method: Method, horizon: number) {
  let error = 0,
    bias = 0,
    actual = 0,
    covered = 0,
    n = 0,
    attempts = 0;
  for (let cut = 104; cut + horizon <= history.length; cut += 4) {
    attempts++;
    // Only the preplanned promotion calendar is known beyond this cutoff.
    const plan = history.slice(cut, cut + horizon).map((w) => w.promo);
    const rows = predict(history.slice(0, cut), method, plan);
    if (!rows) continue;
    rows.forEach(({ units, low, high }, i) => {
      const target = truth[cut + i];
      error += Math.abs(units - target);
      bias += units - target;
      actual += target;
      covered += Number(low <= target && target <= high);
      n++;
    });
  }
  return {
    n,
    attempts,
    mae: n ? error / n : null,
    wape: actual ? error / actual : null,
    bias: n ? bias / n : null,
    coverage: n ? covered / n : null,
  };
}

export function inventory(
  rows: { units: number }[],
  stock: number | null,
  incoming: string,
  lead: string,
) {
  if (
    stock === null ||
    !/^\d+$/.test(incoming) ||
    +incoming > 100000 ||
    !/^\d+$/.test(lead) ||
    +lead < 1 ||
    +lead > 12
  )
    return null;
  let balance = stock,
    lost = 0,
    reorder = 0;
  const weeks = rows.map(({ units }, i) => {
    if (i === +lead) balance += +incoming;
    const shortage = Math.max(0, units - balance);
    balance = Math.max(0, balance - units);
    if (i < +lead) lost += shortage;
    else reorder += shortage;
    return { balance, shortage };
  });
  return { weeks, lost, reorder: +lead >= rows.length ? null : reorder };
}
