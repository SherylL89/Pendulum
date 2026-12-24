"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import Logo from "./Logo";

const NAV = [
  { href: "/dashboard", label: "Dashboard" },
  { href: "/signals", label: "Signals" },
  { href: "/watchlists", label: "Watchlists" },
  { href: "/reports", label: "Reports" },
  { href: "/performance", label: "Performance" },
  { href: "/assortment", label: "Assortment" },
  { href: "/matches", label: "Style matches" },
  { href: "/markdowns", label: "Markdown intelligence" },
  { href: "/benchmark", label: "Benchmark" },
  { href: "/feeds", label: "Retailer feeds" },
  { href: "/sentiment", label: "Review sentiment" },
  { href: "/forecast", label: "Forecast demo" },
  { href: "/seasonality", label: "Seasonality" },
  { href: "/collections", label: "Collection" },
  { href: "/newsletters", label: "Newsletters", badgeKey: "unread" },
  { href: "/trends", label: "Trend Report" },
  { href: "/calibration", label: "Calibration" },
  { href: "/settings/store", label: "Shopify store" },
  { href: "/team", label: "Team" },
  { href: "/settings", label: "Settings" },
  { href: "/settings/billing", label: "Billing" },
];

export default function Sidebar() {
  const { user, logout } = useAuth();
  const path = usePathname();
  const [connected, setConnected] = useState(false);
  useEffect(() => {
    const controller = new AbortController();
    const clear = () => { controller.abort(); setConnected(false); };
    window.addEventListener("store-change", clear);
    api<{ connected: boolean }>("/store/status", { signal: controller.signal })
      .then(d => { if (!controller.signal.aborted) setConnected(d.connected); })
      .catch(() => { if (!controller.signal.aborted) setConnected(false); });
    return () => { controller.abort(); window.removeEventListener("store-change", clear); };
  }, [path]);
  const [unread, setUnread] = useState(0);
  useEffect(() => {
    const refresh = () => api<{ count: number }>("/newsletters/unread-count")
      .then((d) => setUnread(d.count))
      .catch(() => setUnread(0));
    refresh();
    window.addEventListener("newsletter-read", refresh);
    return () => window.removeEventListener("newsletter-read", refresh);
  }, [path]);
  if (path === "/onboarding") return null;
  return (
    <aside className="w-60 shrink-0 min-h-screen bg-white border-r border-ink/10 flex flex-col">
      <Link href="/dashboard" className="px-6 h-16 flex items-center">
        <Logo className="text-2xl" />
      </Link>
      <nav className="px-6 py-6 space-y-1">
        {NAV.filter(n => connected || n.href !== "/calibration").map((n) => {
          const active = n.href === "/settings" ? path === n.href : path.startsWith(n.href);
          const badge = n.badgeKey === "unread" ? unread : 0;
          return (
            <Link
              key={n.href}
              href={n.href}
              className={`flex items-center justify-between py-2.5 text-[15px] transition-colors ${
                active ? "font-bold text-ink" : "text-ink/70 hover:text-ink"
              }`}
            >
              {n.label}
              {badge > 0 ? (
                <span className="ml-2 h-5 min-w-5 px-1 grid place-items-center rounded-full bg-accent text-white text-[11px] font-bold">
                  {badge > 99 ? "99+" : badge}
                </span>
              ) : null}
            </Link>
          );
        })}
      </nav>
      <div className="mt-auto px-6 py-5 text-sm space-y-2">
        <div className="font-bold truncate">{user.name}</div>
        <div className="text-ink/60 truncate" title={user.email}>{user.email}</div>
        <button className="block underline" onClick={logout}>Log out</button>
        <Link href="/onboarding" className="underline hover:text-ink">Redo setup</Link>
      </div>
    </aside>
  );
}
