"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { useAuth } from "@/lib/auth";
import { breadcrumb } from "./navigation";

export default function TopBar({ expanded, openMenu }: { expanded: boolean; openMenu: () => void }) {
  const path = usePathname();
  const { user, logout } = useAuth();
  const { group, label } = breadcrumb(path);
  const [open, setOpen] = useState(false);
  const account = useRef<HTMLDivElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);

  useEffect(() => { setOpen(false); }, [path]);
  useEffect(() => {
    if (!open) return;
    function dismiss(event: PointerEvent) {
      if (!account.current?.contains(event.target as Node)) setOpen(false);
    }
    document.addEventListener("pointerdown", dismiss);
    return () => document.removeEventListener("pointerdown", dismiss);
  }, [open]);

  return (
    <header className="flex min-h-14 items-center gap-3 border-b border-ink/15 bg-white px-4 sm:px-6 lg:px-8">
      <button type="button" aria-expanded={expanded} aria-controls="site-navigation" aria-haspopup="dialog"
        onClick={event => { event.currentTarget.focus(); openMenu(); }} className="flex min-h-11 items-center gap-2 rounded-lg text-sm font-bold lg:hidden">
        <svg aria-hidden="true" width="19" height="19" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2">
          <path d="M2 5h20M2 12h20M2 19h20" />
        </svg>
        Menu
      </button>
      <div className="min-w-0 text-sm sm:text-base">
        <span className="hidden text-ink/75 sm:inline">{group}<span aria-hidden="true" className="mx-3">/</span></span>
        <span className="font-bold">{label}</span>
      </div>
      <div ref={account} className="relative ml-auto shrink-0"
        onBlur={event => { if (event.relatedTarget && !event.currentTarget.contains(event.relatedTarget)) setOpen(false); }}
        onKeyDown={event => {
          if (open && event.key === "Escape") {
            setOpen(false);
            trigger.current?.focus();
          }
        }}>
        <button ref={trigger} type="button" aria-label="Account menu" aria-expanded={open} aria-controls="account-actions"
          className="flex min-h-11 items-center gap-2 rounded-lg" onClick={event => { event.currentTarget.focus(); setOpen(!open); }}>
          <span className="grid size-8 place-items-center rounded-full bg-accent/15 font-bold">
            {(user.name.trim() || user.email).charAt(0).toUpperCase()}
          </span>
          <svg aria-hidden="true" width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.8">
            <path d="m2 5 6 6 6-6" />
          </svg>
        </button>
        <div id="account-actions" hidden={!open} onClick={() => setOpen(false)}
          className="absolute right-0 top-full z-40 mt-1 w-64 max-w-[calc(100vw-2rem)] rounded-xl border border-ink/15 bg-white p-2 text-sm shadow-lg">
          <div className="mb-1 border-b border-ink/10 px-3 py-2 [overflow-wrap:anywhere]">
            <p className="font-bold">{user.name}</p>
            <p className="text-ink/75">{user.email}</p>
          </div>
          <Link href="/settings" className="block rounded-lg px-3 py-3 hover:bg-paper">Settings</Link>
          <Link href="/onboarding" className="block rounded-lg px-3 py-3 hover:bg-paper">Redo setup</Link>
          <button className="w-full rounded-lg px-3 py-3 text-left hover:bg-paper" onClick={logout}>Log out</button>
        </div>
      </div>
    </header>
  );
}
