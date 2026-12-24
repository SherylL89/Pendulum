"use client";

import { usePathname } from "next/navigation";
import { useState } from "react";
import Main from "@/components/Main";
import Sidebar from "@/components/Sidebar";
import TopBar from "@/components/TopBar";

export default function AppShell({ children }: { children: React.ReactNode }) {
  const path = usePathname();
  const [menu, setMenu] = useState(false);
  const compact = ["/markdowns", "/matches", "/compare", "/reports", "/assortment", "/newsletters", "/feeds", "/sentiment", "/forecast", "/seasonality"].includes(path);
  if (path === "/onboarding" || path === "/login" || path === "/register" || path === "/invite") return children;
  return (
    <div className="flex min-h-screen">
      <div id="site-navigation" className={compact ? (menu ? "max-md:fixed max-md:inset-y-0 max-md:overflow-y-auto max-md:z-40 md:contents" : "hidden md:contents") : "contents"}
        onClick={() => setMenu(false)}>
        <Sidebar />
      </div>
      <div className="flex-1 min-w-0 flex flex-col">
        <TopBar expanded={menu} toggle={compact ? () => setMenu(!menu) : undefined} />
        <Main>{children}</Main>
      </div>
    </div>
  );
}
