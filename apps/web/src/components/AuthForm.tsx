"use client";

import Link from "next/link";
import { FormEvent, useState } from "react";
import { json, request } from "@/lib/api";
import { expiresAt, SESSION } from "@/lib/session";
import Logo from "./Logo";

const TITLE = { login: "Log in", register: "Create your account", invite: "Join your team" };

export default function AuthForm({ mode }: { mode: keyof typeof TITLE }) {
  const register = mode === "register";
  const invite = mode === "invite";
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const title = TITLE[mode];

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const fields = new FormData(event.currentTarget);
    let email = String(fields.get("email")).trim();
    const password = String(fields.get("password"));
    const company = String(fields.get("company") ?? "").trim();
    if (register && !company) return setError("Enter your company name.");
    if (Array.from(password.trim()).length < 12 || new TextEncoder().encode(password).length > 72) {
      return setError("Use at least 12 characters excluding surrounding spaces and at most 72 bytes.");
    }
    setBusy(true);
    setError("");
    let created = false;
    try {
      if (register) {
        await request("/auth/register", json({ email, password, company }));
        created = true;
      }
      if (invite) {
        const token = new URLSearchParams(window.location.hash.slice(1)).get("token") ?? "";
        email = (await (await request("/team/accept", json({ token, password }))).json()).email;
        created = true;
      }
      const response = await request("/auth/login", json({ email, password }));
      const token = response.headers.get("Authorization")?.match(/^Bearer (\S+)$/i)?.[1];
      if (!token || expiresAt(token) <= Date.now()) throw new Error("No valid session returned.");
      localStorage.setItem(SESSION, token);
      window.location.replace(register ? "/onboarding" : "/dashboard");
    } catch (err) {
      setError(created ? "Your account was created. Log in to continue." :
        err instanceof Error ? err.message : "Please try again.");
      setBusy(false);
    }
  }

  return (
    <main className="min-h-screen grid place-items-center px-5 py-10">
      <div className="w-full max-w-md text-center space-y-8">
        <Logo className="text-3xl" />
        <form className="card p-7 sm:p-9 space-y-5 text-left text-sm" onSubmit={submit}>
          <h1 className="font-display font-bold text-3xl">{title}</h1>
          {register && <label className="block font-semibold">Company name
            <input name="company" className="field" autoComplete="organization" required maxLength={120} />
          </label>}
          {invite ? <p>Choose a password to accept your invitation.</p> : <label className="block font-semibold">Email
            <input name="email" type="email" className="field" autoComplete="email" required />
          </label>}
          <label className="block font-semibold">Password
            <input name="password" className="field" type="password" required
              autoComplete={register || invite ? "new-password" : "current-password"} />
            {(register || invite) && <span className="block mt-2 text-xs font-normal text-ink/60">Use at least 12 characters.</span>}
          </label>
          {error && <p role="alert" className="text-red-700">{error}</p>}
          <button disabled={busy} className="btn-accent w-full justify-center py-3 disabled:opacity-50">
            {busy ? "Please wait…" : title}
          </button>
        </form>
        <p className="text-sm">{register || invite ? "Already have an account?" : "New to Pendulum?"}{" "}
          <Link href={register || invite ? "/login" : "/register"} className="text-accentDark font-bold hover:underline">
            {register || invite ? "Log in" : "Create an account"}
          </Link>
        </p>
      </div>
    </main>
  );
}
