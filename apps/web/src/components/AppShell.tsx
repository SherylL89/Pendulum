"use client";

import { usePathname } from "next/navigation";
import Main from "@/components/Main";
import Sidebar from "@/components/Sidebar";
import TopBar from "@/components/TopBar";

export default function AppShell({ children }: { children: React.ReactNode }) {
  const path = usePathname();
  if (path === "/onboarding" || path === "/login" || path === "/register" || path === "/invite") return children;
  return (
    <div className="flex min-h-screen">
      <Sidebar />
      <div className="flex-1 min-w-0 flex flex-col">
        <TopBar />
        <Main>{children}</Main>
      </div>
    </div>
  );
}
