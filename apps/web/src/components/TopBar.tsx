"use client";

import { useCurrentUser } from "@/lib/auth";
import { usePathname } from "next/navigation";

export default function TopBar({ expanded, toggle }: { expanded: boolean; toggle?: () => void }) {
  const user = useCurrentUser();
  const path = usePathname();
  if (path === "/onboarding") return null;
  return (
    <header className="h-16 bg-[#8e8e8e] flex items-center justify-end gap-4 px-6 shrink-0">
      <div className="h-10 w-10 rounded-full bg-neutral-200 grid place-items-center font-bold text-ink">
        {user.email[0].toUpperCase()}
      </div>
      <button className="text-white/80 hover:text-white text-xl tracking-widest" aria-label="Menu"
        aria-expanded={toggle ? expanded : undefined} aria-controls={toggle ? "site-navigation" : undefined}
        onClick={toggle}>
        •••
      </button>
    </header>
  );
}
