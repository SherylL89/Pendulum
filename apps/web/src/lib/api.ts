import { logout, SESSION } from "./session";

const BASE = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";

/** The tenant's plan limit was reached. The message names the upgrade. */
export class PlanLimitError extends Error {}

export async function request(path: string, init?: RequestInit) {
  const headers = new Headers(init?.headers);
  const token = localStorage.getItem(SESSION);
  if (token) headers.set("Authorization", `Bearer ${token}`);
  const res = await fetch(BASE + path, { cache: "no-store", ...init, headers });
  if (res.status === 401 && token && token === localStorage.getItem(SESSION)) logout();
  if (!res.ok) {
    const detail = (await res.json().catch(() => null))?.detail;
    if (res.status === 402) throw new PlanLimitError(detail);
    throw new Error(typeof detail === "string" ? detail : res.status === 422
      ? "Check the information you entered." : "Request failed. Please try again.");
  }
  return res;
}

export async function api<T>(path: string, init?: RequestInit): Promise<T> {
  return (await request(path, init)).json();
}

export function json(body: unknown, method = "POST"): RequestInit {
  return { method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) };
}

export function post<T>(path: string, body?: unknown): Promise<T | null> {
  return api<T>(path, json(body)).catch(() => null);
}

/** A collected product. Prices are in `currency` and null when no complete collection saw it. */
export type Offer = {
  variant_id: number; size: string | null; color: string | null; price: number; compare_at_price: number | null;
};

export type ProductT = {
  market: string | null; review_price: boolean; exclusion: string | null;
  price_offer: Offer | null; discount_offer: Offer | null;
  id: number; name: string; brand: string; source: string; currency: string | null;
  category: string; subcategory: string | null; material: string | null; color: string | null;
  print: string | null; image_url: string; published_on: string | null; first_seen_on: string;
  price: number | null; price_max: number | null; discount_pct: number | null;
  change_pct: number | null; change_since: string | null;
  variants: number; available: number; observed_on: string | null; listed: boolean;
  signal: { signal_type: "demand" | "sellout"; confidence: "high" | "medium" | "low"; observed_on: string } | null;
};

export type Tracking = { sources: number; complete_days: number };
