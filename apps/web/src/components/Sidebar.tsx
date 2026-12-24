"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import Logo from "./Logo";
import { groups } from "./navigation";

type SidebarProps = { drawer: React.RefObject<HTMLDialogElement>; onClose: () => void };

export default function Sidebar({ drawer, onClose }: SidebarProps) {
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
  const close = () => drawer.current?.close();
  const navigation = (
    <nav aria-label="Primary" className="space-y-6 px-2 pb-6 pt-3">
      {groups.map(({ title, items }) => (
        <div key={title}>
          <h2 className="mb-2 px-2.5 text-xs font-bold uppercase tracking-[0.07em] text-ink/75">{title}</h2>
          {items.filter(item => connected || item.href !== "/calibration").map(({ href, label, icon, tag }) => {
            const current = path === href || (href === "/signals" && path.startsWith("/signals/"));
            return (
              <Link key={href} href={href} aria-current={current ? "page" : undefined} onClick={close}
                className={`flex min-h-11 lg:min-h-9 items-center gap-2 rounded-lg px-1.5 py-1.5 text-[15px] lg:text-sm leading-5 transition-colors ${
                  current ? "bg-accent/15 font-bold" : "font-semibold hover:bg-accent/5"
                }`}>
                <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor"
                  strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" className="shrink-0">
                  <path d={icon} />
                </svg>
                <span className={tag ? "lg:text-[13px]" : undefined}>{label}</span>
                {tag && <span className="-ml-0.5 rounded-md bg-accent/10 px-1 text-[11px] font-bold text-accentDark">{tag}</span>}
                {href === "/newsletters" && unread > 0 && (
                  <span className="ml-auto min-w-5 rounded-full bg-accent px-1 text-center text-xs font-bold leading-5 text-white">
                    {unread > 99 ? "99+" : unread}<span className="sr-only"> unread</span>
                  </span>
                )}
              </Link>
            );
          })}
        </div>
      ))}
    </nav>
  );
  const brand = <Link href="/dashboard" onClick={close} className="flex h-16 items-center px-6">
    <Logo className="text-[28px]" />
  </Link>;

  return <>
    <aside className="sticky top-0 hidden h-dvh w-60 shrink-0 overflow-y-auto border-r border-ink/10 bg-white lg:block">
      {brand}
      {navigation}
    </aside>
    <dialog id="site-navigation" aria-label="Navigation" ref={drawer} onClose={onClose}
      className="m-0 h-dvh max-h-none w-72 max-w-[90vw] overflow-y-auto overscroll-contain bg-white text-ink backdrop:bg-black/35"
      onClick={event => { if (event.clientX >= event.currentTarget.getBoundingClientRect().right) close(); }}
      onKeyDown={event => {
        if (event.key !== "Tab") return;
        const controls = event.currentTarget.querySelectorAll<HTMLElement>("button, a[href]");
        const first = controls[0], last = controls[controls.length - 1];
        if (event.target === (event.shiftKey ? first : last)) {
          event.preventDefault();
          (event.shiftKey ? last : first).focus();
        }
      }}>
      <div className="sticky top-0 flex items-center justify-between bg-white pr-2">
        <button type="button" aria-label="Close menu" onClick={close} className="order-last grid size-11 place-items-center rounded-lg hover:bg-paper">
          <svg aria-hidden="true" width="20" height="20" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2">
            <path d="M5 5l14 14M5 19 19 5" />
          </svg>
        </button>
        {brand}
      </div>
      {navigation}
    </dialog>
  </>;
}
