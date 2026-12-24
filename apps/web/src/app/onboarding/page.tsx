"use client";

import { useRouter } from "next/navigation";
import { FormEvent, useState } from "react";
import Logo from "@/components/Logo";
import UpgradePrompt from "@/components/UpgradePrompt";
import { api, json, PlanLimitError } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { useApi } from "@/lib/useApi";

// The categories products are normalized to (CATEGORIES in apps/api/enrich.py).
const CATEGORIES = [
  "Dresses", "Tops", "Knitwear", "Outerwear", "Pants", "Jeans", "Skirts", "Shorts", "Jumpsuits",
  "Suits & Sets", "Swimwear", "Activewear", "Lingerie & Sleepwear", "Shoes", "Bags", "Jewelry", "Accessories",
];

const STEPS = ["Company", "Competitors", "Categories", "What’s next"];
type Setup = { company: string; urls: string[]; categories: string[]; step: number };

export default function Onboarding() {
  const { data, failed, reload } = useApi<Setup>("/onboarding");
  if (failed) return <main className="text-center p-10">
    <p role="alert">We couldn’t load your setup.</p>
    <button className="btn mt-4" onClick={reload}>Retry</button>
  </main>;
  return data ? <SetupForm initial={data} /> : <p className="p-10">Loading setup…</p>;
}

function SetupForm({ initial }: { initial: Setup }) {
  const router = useRouter();
  const { user, logout } = useAuth();
  const [step, setStep] = useState(initial.step === 5 ? 1 : initial.step);
  const [company, setCompany] = useState(initial.company);
  const [stores, setStores] = useState(initial.urls.join("\n"));
  const [categories, setCategories] = useState(initial.categories.filter(c => CATEGORIES.includes(c)));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [limit, setLimit] = useState("");

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setLimit("");
    const urls = stores.trim().split(/\s+/).filter(Boolean);
    if (step === 1 && !company.trim()) return setError("Enter your company name.");
    if (step === 2 && urls.some(url => !/^https?:\/\//i.test(url))) {
      return setError("Enter store URLs beginning with https:// or http://.");
    }
    if (step === 3 && !categories.length) return setError("Choose at least one category.");
    const path = ["company", "competitors", "categories", "complete"][step - 1];
    const body = [{ company: company.trim() }, { urls }, { categories }, {}][step - 1];
    setBusy(true);
    setError("");
    try {
      const result = await api<{ step: number; urls?: string[] }>(`/onboarding/${path}`, json(body, "PUT"));
      if (result.urls) setStores(result.urls.join("\n"));
      if (result.step === 5) router.replace("/dashboard");
      else setStep(result.step);
    } catch (err) {
      if (err instanceof PlanLimitError) setLimit(err.message);
      else setError(err instanceof Error ? err.message : "Unable to save. Please try again.");
    } finally {
      setBusy(false);
    }
  }

  return <main>
    <header className="bg-ink py-5 text-center"><Logo className="text-2xl" light /></header>
    <div className="max-w-3xl mx-auto px-5 py-10 space-y-6">
      <ol className="flex gap-2">
        {STEPS.map((label, i) => <li key={label} aria-current={step === i + 1 ? "step" : undefined}
          className={`flex-1 border-t-4 pt-2 text-xs sm:text-sm ${step > i ? "border-accent font-bold" : "border-ink/10 text-ink/60"}`}>
          {i + 1}. {label}
        </li>)}
      </ol>
      <form className="card p-6 sm:p-9 space-y-6" onSubmit={save}>
        <h1 className="font-display text-3xl font-bold">{STEPS[step - 1]}</h1>
        <fieldset disabled={busy} className="space-y-4">
          {step === 1 && <>
            <p className="text-ink/60 break-all">Signed in as {user.email}</p>
            <label className="block font-semibold">Company name
              <input className="field" required maxLength={120} autoComplete="organization"
                value={company} onChange={e => setCompany(e.target.value)} />
            </label>
          </>}
          {step === 2 && <>
            <label className="block font-semibold">Competitor store URLs
              <textarea className="field text-sm" rows={6} value={stores} placeholder="https://store.example.com"
                onChange={e => setStores(e.target.value)} />
            </label>
            <p className="text-sm text-ink/70">Enter one URL per line. We’ll check each store against our supported Shopify sources and save your watchlist. Leave blank to continue without competitors.</p>
          </>}
          {step === 3 && <>
            <p>Choose up to three categories for your dashboard.</p>
            <div className="grid sm:grid-cols-3 gap-3">
              {CATEGORIES.map(item => {
                const checked = categories.includes(item);
                return <label key={item} className="flex items-center gap-2 text-sm">
                  <input type="checkbox" checked={checked} disabled={!checked && categories.length >= 3}
                    className="accent-accent" onChange={() => setCategories(checked
                      ? categories.filter(c => c !== item) : [...categories, item])} />
                  {item}
                </label>;
              })}
            </div>
          </>}
          {step === 4 && <>
            {!stores && <p>Add a supported store in setup to start tracking competitors.</p>}
            <p><strong>Tomorrow</strong>, after the first successful collection, you’ll see a baseline of products and prices for your tracked stores.</p>
            <p><strong>In two weeks</strong>, daily observations will let you compare price changes, new arrivals and availability over time.</p>
          </>}
        </fieldset>
        {limit && <UpgradePrompt message={limit} />}
        {error && <p role="alert" className="text-sm text-red-700 break-words">{error}</p>}
        <div className="flex justify-between gap-3">
          {step > 1 && <button type="button" className="btn" disabled={busy}
            onClick={() => { setError(""); setLimit(""); setStep(step - 1); }}>Back</button>}
          <button disabled={busy} className="btn-accent ml-auto disabled:opacity-50">
            {busy ? "Saving…" : step === 4 ? "Go to dashboard" : step === 2 && stores.trim() ? "Check and save stores" : "Save and continue"}
          </button>
        </div>
      </form>
      <button className="text-sm underline" onClick={logout}>Log out</button>
    </div>
  </main>;
}
