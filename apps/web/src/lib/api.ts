import { logout, SESSION } from "./session";

const BASE = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";

export async function request(path: string, init?: RequestInit) {
  const headers = new Headers(init?.headers);
  const token = localStorage.getItem(SESSION);
  if (token) headers.set("Authorization", `Bearer ${token}`);
  const res = await fetch(BASE + path, { cache: "no-store", ...init, headers });
  if (res.status === 401 && token && token === localStorage.getItem(SESSION)) logout();
  if (!res.ok) {
    const detail = (await res.json().catch(() => null))?.detail;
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

export type ProductT = {
  id: number; name: string; brand: string; retailer: string; category: string;
  price: number; change_pct: number; sales_rank: number; review_rank: number;
  launch_date: string; attrs: Record<string, unknown>; image_hue: number;
  image_url?: string;
};
