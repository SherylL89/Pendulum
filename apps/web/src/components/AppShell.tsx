"use client";

import { usePathname } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import Main from "./Main";
import Sidebar from "./Sidebar";
import TopBar from "./TopBar";

export default function AppShell({ children }: { children: React.ReactNode }) {
  const path = usePathname();
  if (["/onboarding", "/login", "/register", "/invite"].includes(path)) return children;
  return <Workspace path={path}>{children}</Workspace>;
}

function Workspace({ path, children }: { path: string; children: React.ReactNode }) {
  const drawer = useRef<HTMLDialogElement>(null);
  const [expanded, setExpanded] = useState(false);

  useEffect(() => {
    const dialog = drawer.current!;
    const desktop = window.matchMedia("(min-width: 1024px)");
    const close = () => dialog.close();
    close();
    desktop.addEventListener("change", close);
    return () => desktop.removeEventListener("change", close);
  }, [path]);

  return (
    <div className="flex min-h-screen">
      <a href="#main-content" className="sr-only focus:not-sr-only focus:fixed focus:z-50 focus:bg-white focus:p-4">
        Skip to content
      </a>
      <Sidebar drawer={drawer} onClose={() => setExpanded(false)} />
      <div className="flex-1 min-w-0 flex flex-col">
        <TopBar expanded={expanded} openMenu={() => {
          drawer.current?.showModal();
          setExpanded(true);
        }} />
        <Main>{children}</Main>
      </div>
    </div>
  );
}
