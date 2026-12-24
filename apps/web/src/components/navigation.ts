const icons = {
  home: "M3 10 12 2l9 8v11h-7v-7h-4v7H3Z",
  signal: "m2 18 7-8 5 5 8-10m-5 0h5v5",
  chart: "M2 21h20M4 21v-8h3v8m4 0V3h3v18m4 0V9h3v12",
  trophy: "M6 3h12v7a6 6 0 0 1-12 0ZM6 5H2v2q0 5 5 5m11-7h4v2q0 5-5 5m-5 4v5m-5 0h10",
  layers: "m2 8 10-5 10 5-10 5Zm0 4 10 5 10-5M2 16l10 5 10-5",
  hanger: "M10 6a2 2 0 1 1 3 1.7L12 9v2L2 18v1h20v-1l-10-7",
  tag: "M12 3h9v9L11 22 2 13Zm5 4v1",
  news: "M3 3h18v18H3Zm4 4h4v4H7Zm8 0h2m-2 4h2M7 15h10M7 18h7",
  image: "M3 3h18v18H3Zm0 14 6-6 5 5 3-3 4 4M15 8a1 1 0 1 0 2 0 1 1 0 1 0-2 0",
  chat: "M6 18Q2 15 2 11a10 8 0 1 1 10 8l-2-.2L4 21Z",
  calendar: "M3 5h18v16H3Zm0 5h18M7 3v4m10-4v4",
  target: "M2 12a10 10 0 1 0 20 0 10 10 0 1 0-20 0m4 0a6 6 0 1 0 12 0 6 6 0 1 0-12 0m4 0a2 2 0 1 0 4 0 2 2 0 1 0-4 0",
  scale: "M12 2v19m-5 0h10M3 6h18M5 6l-4 10h8Zm14 0-4 10h8ZM1 16q4 5 8 0m6 0q4 5 8 0",
  star: "m12 2 3 6 7 1-5 5 1 7-6-3-6 3 1-7-5-5 7-1Z",
  folder: "M3 4h7l2 3h9v13H3Z",
  feed: "M4 4a16 16 0 0 1 16 16M4 10a10 10 0 0 1 10 10M4 18a2 2 0 1 0 4 0 2 2 0 1 0-4 0",
  controls: "M3 7h5m4 0h9M3 17h9m4 0h5M8 4h4v6H8Zm4 10h4v6h-4Z",
  store: "M3 10 5 3h14l2 7q-3 5-6 0-3 5-6 0-3 5-6 0Zm2 3v8h14v-8",
  team: "M6 8a4 4 0 1 0 8 0 4 4 0 1 0-8 0M2 21a8 6 0 0 1 16 0M17 4q6 4 0 8m2 3q3 1 3 6",
  settings: "M9 5l1-3h4l1 3 3 1 3 0 1 4-3 2 1 3 1 2-3 3-3-1-1 3h-4l-1-3-3 1-3-3 2-5-3-2 1-4h3ZM8 12a4 4 0 1 0 8 0 4 4 0 1 0-8 0",
  card: "M2 5h20v14H2Zm0 5h20M6 15h4",
};

type Item = { href: string; label: string; icon: string; tag?: "Demo" | "Preview" };
export const groups: { title: string; items: Item[] }[] = [
  { title: "Overview", items: [
    { href: "/dashboard", label: "Dashboard", icon: icons.home },
    { href: "/decisions", label: "Decision center", icon: icons.target },
    { href: "/signals", label: "Signals", icon: icons.signal },
    { href: "/reports", label: "Reports", icon: icons.chart },
  ] },
  { title: "Competitive intelligence", items: [
    { href: "/performance", label: "Performance", icon: icons.trophy },
    { href: "/assortment", label: "Assortment", icon: icons.layers },
    { href: "/matches", label: "Style matches", icon: icons.hanger },
    { href: "/markdowns", label: "Markdown intelligence", icon: icons.tag },
  ] },
  { title: "Market intelligence", items: [
    { href: "/newsletters", label: "Newsletters", icon: icons.news },
    { href: "/trends", label: "Trend inspiration", icon: icons.image },
    { href: "/sentiment", label: "Review sentiment", icon: icons.chat, tag: "Preview" },
    { href: "/seasonality", label: "Seasonality", icon: icons.calendar, tag: "Demo" },
  ] },
  { title: "Planning", items: [
    { href: "/forecast", label: "Forecast", icon: icons.target, tag: "Demo" },
    { href: "/benchmark", label: "Benchmark", icon: icons.scale },
    { href: "/calibration", label: "Calibration", icon: icons.controls },
  ] },
  { title: "Workspace", items: [
    { href: "/watchlists", label: "Watchlists", icon: icons.star },
    { href: "/collections", label: "Collections", icon: icons.folder },
    { href: "/feeds", label: "Retailer feeds", icon: icons.feed, tag: "Preview" },
  ] },
  { title: "Account", items: [
    { href: "/settings", label: "Settings", icon: icons.settings },
    { href: "/settings/store", label: "Shopify store", icon: icons.store },
    { href: "/team", label: "Team", icon: icons.team },
    { href: "/settings/billing", label: "Billing", icon: icons.card },
  ] },
];

export function breadcrumb(path: string) {
  if (path.startsWith("/product/")) return { group: "Overview", label: "Product history" };
  if (path.startsWith("/signals/")) return { group: "Signals", label: "Signal details" };
  for (const group of groups) {
    const item = group.items.find(item => item.href === path);
    if (item) return { group: group.title, label: item.label };
  }
  return { group: "Overview", label: "Pendulum" };
}
