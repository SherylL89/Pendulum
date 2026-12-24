"use client";

import Link from "next/link";
import { useState } from "react";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { useApi } from "@/lib/useApi";

type Store = { connected: false } | {
  connected: true;
  shop_domain: string;
  last_synced_at: string | null;
  status: "synced" | "failed" | "pending";
};

export default function StoreSettings() {
  const { user } = useAuth();
  const { data, failed, reload, setData } = useApi<Store>("/store/status");
  const [shop, setShop] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function changeStore() {
    if (data?.connected && !window.confirm(
      "Disconnect " + data.shop_domain + "? This revokes access and deletes imported sales and calibration results."
    )) return;
    setBusy(true);
    setError("");
    try {
      if (data?.connected) {
        setData(await api<Store>("/store/disconnect", { method: "DELETE" }));
        window.dispatchEvent(new Event("store-change"));
        setBusy(false);
      } else {
        const { url } = await api<{ url: string }>(
          "/store/connect?as_json=true&shop=" + encodeURIComponent(shop.trim()), { credentials: "include" }
        );
        window.location.assign(url);
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : "Please try again.");
      setBusy(false);
    }
  }

  return <div className="max-w-3xl space-y-6">
    <h1 className="text-3xl font-bold">Shopify store</h1>
    <section className="card p-6 space-y-5">
      {failed ? <button className="btn" onClick={reload}>Retry loading store</button> :
        !data ? <p>Checking connection…</p> : data.connected ? <>
          <h2 className="font-semibold text-xl break-all">{data.shop_domain}</h2>
          <dl className="grid grid-cols-[auto_1fr] gap-x-6 gap-y-2 text-sm">
            <dt>Sync status</dt><dd>{{ pending: "Waiting for first sync", synced: "Synced", failed: "Sync failed" }[data.status]}</dd>
            <dt>Last successful sync</dt><dd>{data.last_synced_at ? new Date(data.last_synced_at).toLocaleString() : "Never"}</dd>
          </dl>
          <div className="flex gap-3">
            <Link className="btn-accent" href="/calibration">View calibration</Link>
            {user.role !== "viewer" && <button className="btn" disabled={busy} onClick={changeStore}>Disconnect</button>}
          </div>
        </> : user.role === "viewer" ? <p>Ask a team member to connect your store.</p> :
          <form className="space-y-5" onSubmit={e => { e.preventDefault(); changeStore(); }}>
            <p>Compare Pendulum’s demand signals with actual sales. Shopify will ask for read access to products, orders and inventory.</p>
            <label className="block text-sm font-semibold">Shopify domain
              <input className="field" required placeholder="your-store.myshopify.com" value={shop}
                onChange={e => setShop(e.target.value)} autoCapitalize="none" />
            </label>
            <button className="btn-accent" disabled={busy}>{busy ? "Opening Shopify…" : "Connect your Shopify store"}</button>
          </form>}
      {error && <p role="alert" className="text-red-700">{error}</p>}
    </section>
    <p className="text-sm text-ink/70">Your sales data is never shared. We use aggregated, anonymized coefficients only.</p>
  </div>;
}
