"use client";

import { createContext, useContext, useEffect, useState } from "react";
import { usePathname } from "next/navigation";
import { api } from "./api";
import { expiresAt, logout, SESSION } from "./session";

type User = { id: number; email: string; name: string; role: string; tenant_id: number; operator: boolean };
const Auth = createContext<User | null>(null);

export function useCurrentUser() {
  const user = useContext(Auth);
  if (!user) throw new Error("A signed-in user is required");
  return user;
}

export function useAuth() {
  return { user: useCurrentUser(), logout };
}

export function AuthGuard({ children }: { children: React.ReactNode }) {
  const path = usePathname();
  const isPublic = path === "/login" || path === "/register" || path === "/invite";
  const [user, setUser] = useState<User>();
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    if (isPublic) return;
    const remaining = expiresAt(localStorage.getItem(SESSION) || "") - Date.now();
    if (remaining <= 0) return logout();
    const controller = new AbortController();
    const { signal } = controller;
    api<User>("/auth/me", { signal })
      .then(profile => { if (!signal.aborted) setUser(profile); })
      .catch(() => { if (!signal.aborted) setFailed(true); });
    const timer = window.setTimeout(logout, remaining);
    function sync(event: StorageEvent) {
      if (!event.key || event.key === SESSION) window.location.reload();
    }
    window.addEventListener("storage", sync);
    return () => {
      controller.abort();
      window.clearTimeout(timer);
      window.removeEventListener("storage", sync);
    };
  }, [isPublic]);

  if (isPublic) return children;
  if (failed) return <main className="p-10 text-center">
    <p role="alert">We couldn’t verify your session.</p>
    <button className="btn mt-4" onClick={() => location.reload()}>Retry</button>
    <button className="btn ml-2" onClick={logout}>Log out</button>
  </main>;
  if (!user) return <p className="p-10 text-center">Checking your session…</p>;
  return <Auth.Provider value={user}>{children}</Auth.Provider>;
}
