import Papa from "papaparse";

export const endDate = "2026-12-24";
export const startDate = "2025-01-01";
export const header = "series_id,units,basis,month,release_date,value";
export const metadata = "CPIAPPNS,1982-84=100,NSA";
export const maxBytes = 512 * 1024;

export type Release = { month: string; date: string; value: number };

function validDate(date: string) {
  return (
    /^\d{4}-\d{2}-\d{2}$/.test(date) &&
    Number.isFinite(Date.parse(date)) &&
    new Date(date).toISOString().slice(0, 10) === date
  );
}

export function parseSeries(text: string): Release[] {
  const { data, errors } = Papa.parse<string[]>(text, { delimiter: ",", skipEmptyLines: "greedy" });
  const fields = data.shift();
  if (errors.length || fields?.length !== 6 || fields.join(",") !== header || !data.length) {
    throw new Error("Check the CSV header, quoting and data rows.");
  }
  const keys = new Set<string>();
  return data.map((row, i) => {
    const [, , , month, date, raw] = row;
    const key = month + "/" + date;
    if (
      row.length !== 6 ||
      row.slice(0, 3).join(",") !== metadata ||
      !validDate(month + "-01") ||
      !validDate(date) ||
      date.slice(0, 7) <= month ||
      !/^\d{1,6}(\.\d{1,6})?$/.test(raw) ||
      Number(raw) <= 0 ||
      keys.has(key)
    ) {
      throw new Error(
        `Invalid or duplicate release in record ${i + 1}. Check series, dates and index value.`,
      );
    }
    keys.add(key);
    return { month, date, value: Number(raw) };
  });
}

function monthAt(year: number, monthIndex: number) {
  return new Date(Date.UTC(year, monthIndex, 1)).toISOString().slice(0, 7);
}

export const demo: Release[] = Array.from({ length: 48 }, (_, i) => ({
  month: monthAt(2023, i),
  date: monthAt(2023, i + 1) + "-12",
  value: Number((120 + i * 0.18 + [-4, -1, 2, 3, 2, -1, -3, 0, 4, 5, 2, -2][i % 12]).toFixed(2)),
}));
demo.push({ month: "2026-09", date: "2026-11-05", value: 132.2 });

function panel(year: number, m: number) {
  const prices = [80, 100, 120].map(
    (base, i) =>
      base + (year - 2023) * (i + 1) + [-12, -5, 2, 6, 4, -7, -10, 0, 8, 10, -4, -9][m] * (i + 1),
  );
  return prices.reduce((sum, price) => sum + price, 0) / prices.length;
}

function change(now?: number, prior?: number) {
  return now && prior ? (now / prior - 1) * 100 : null;
}

export function compare(series: Release[], cutoff: string) {
  if (!validDate(cutoff) || cutoff < startDate || cutoff > endDate) return [];
  const latest = new Map<string, Release & { count: number }>();
  for (const release of series) {
    if (release.date > cutoff) continue;
    const prev = latest.get(release.month);
    latest.set(release.month, {
      ...(prev && prev.date > release.date ? prev : release),
      count: (prev?.count ?? 0) + 1,
    });
  }
  const [year, monthNumber] = cutoff.split("-").map(Number);
  return Array.from({ length: 12 }, (_, i) => {
    const month = monthAt(year, monthNumber - 13 + i);
    const [y, m] = month.split("-").map(Number);
    const current = latest.get(month);
    const prior = latest.get(monthAt(y - 1, m - 1));
    const price = panel(y, m - 1);
    const priorPrice = panel(y - 1, m - 1);
    return {
      month,
      current,
      prior,
      price,
      priorPrice,
      indexChange: change(current?.value, prior?.value),
      priceChange: change(price, priorPrice),
    };
  });
}
