import Link from "next/link";

const mix = [
  ["Dresses", 384, 96], ["Tops", 326, 52], ["Pants", 248, 38], ["Knitwear", 186, 44], ["Outerwear", 136, 26],
] as const;

export default function Preview({ stores, viewer }: { stores: number; viewer: boolean }) {
  return <section className="card overflow-hidden" aria-label="Dashboard preview">
    <div className="bg-indigo-50 p-6 flex flex-wrap justify-between items-center gap-3">
      <div>
        <h2 className="font-display text-xl font-bold">{stores ? "Ready for your first collection" : "Build your competitor watchlist"}</h2>
        <p className="text-sm mt-1 text-ink/70">{!stores ? "Add a Shopify store to start comparing products and prices." :
          viewer ? "A team member can refresh your stores now." :
          "Select Refresh data to collect products now. Large stores can take several minutes."}</p>
      </div>
      <Link href="/watchlists" className="btn">{stores ? "Check watchlists" : "Add stores"} →</Link>
    </div>
    <div className="p-6 space-y-5">
      <div className="flex items-center gap-3 flex-wrap">
        <span className="rounded-md bg-indigo-100 text-accentDark px-2.5 py-1 text-xs font-bold uppercase tracking-wider">Sample data</span>
        <p className="text-sm text-ink/60">Your first complete collection will replace this example.</p>
      </div>
      <div className="grid sm:grid-cols-3 gap-4 border-b border-ink/10 pb-5">
        {[["Eligible products", "1,280"], ["Advertised discounts", "256"], ["Share of eligible products discounted", "20%"]].map(([label, value]) =>
          <div key={label}><div className="text-sm text-ink/60">{label}</div><div className="font-display text-3xl font-bold">{value}</div></div>)}
      </div>
      <div className="grid lg:grid-cols-2 gap-8">
        <div>
          <h3 className="font-bold mb-1">Assortment by category</h3>
          <div className="flex gap-4 text-xs text-ink/60 mb-4"><span><b className="text-accent">●</b> No discount shown</span><span><b className="text-indigo-300">●</b> Advertised discount</span></div>
          {mix.map(([name, count, sale]) => <div key={name} className="flex items-center text-sm gap-3 my-3">
            <span className="w-20">{name}</span>
            <div className="flex-1 flex h-3 rounded overflow-hidden bg-ink/5" title={sale + " advertised discounts"}>
              <div className="bg-accent" style={{width: (count-sale)/384*100+"%"}}/>
              <div className="bg-indigo-300" style={{width: sale/384*100+"%"}}/>
            </div><span className="tabular-nums">{count}</span>
          </div>)}
        </div>
        <div>
          <h3 className="font-bold">Example price changes</h3>
          <p className="text-xs text-ink/60 mt-1 mb-3">Comparisons need complete collections on two different days.</p>
          {[["Wool wrap coat", 320, 192], ["Silk midi dress", 240, 168], ["Wide-leg trousers", 160, 120], ["Ribbed cardigan", 110, 88]].map(([name, was, now]) =>
            <div key={name} className="flex gap-3 py-2.5 border-t border-ink/10 text-sm items-center">
              <span className="mr-auto">{name}</span><s className="text-ink/50">${was}</s><strong>${now}</strong>
              <span className="text-emerald-800 bg-emerald-50 px-2 rounded">−{Math.round(100-Number(now)/Number(was)*100)}%</span>
            </div>)}
        </div>
      </div>
    </div>
  </section>;
}
