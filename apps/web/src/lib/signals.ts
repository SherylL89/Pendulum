export type SignalType = "demand" | "sellout" | "restock";
export type Confidence = "high" | "medium" | "low";

export type Change = {
  variant_id: number;
  size: string | null;
  color: string | null;
  event: "sellout" | "restock" | "possible_delisting" | "delisting";
  previous_on: string;
  observed_on: string;
  uncertainty_days: number;
  confirmed_on: string | null;
  sold_out_on: string | null;
  price: number;
  compare_at_price: number | null;
  marked_down: boolean;
};

export type SignalT = {
  signal_type: SignalType;
  confidence: Confidence;
  observed_on: string;
  marked_down: boolean;
  summary: string;
  evidence: Change[];
};

export type SignalProduct = {
  product_id: number;
  name: string;
  brand: string;
  category: string;
  image_url: string;
  source: string;
  currency: string | null;
};

export type SignalList = {
  tracking: { sources: number; complete_days: number };
  total: number;
  brands: string[];
  categories: string[];
  items: (SignalProduct & SignalT)[];
};

export type SignalHistory = SignalProduct & { signals: SignalT[]; changes: Change[] };

export const TYPE_LABEL: Record<SignalType, string> = {
  demand: "Inferred demand",
  sellout: "Sellout",
  restock: "Restock",
};

export const EVENT_LABEL: Record<Change["event"], string> = {
  sellout: "Sold out",
  restock: "Back in stock",
  possible_delisting: "Possibly delisted",
  delisting: "Delisted",
};

// API dates have no time; reading them as UTC keeps the day the same everywhere.
export const formatDate = (day: string) =>
  new Date(`${day}T00:00:00Z`).toLocaleDateString("en-US", {
    month: "short", day: "numeric", year: "numeric", timeZone: "UTC",
  });

export const formatSummary = (summary: string) => summary.replace(/\b\d{4}-\d{2}-\d{2}\b/g, formatDate);

export const formatPrice = (amount: number, currency: string | null) =>
  currency
    ? new Intl.NumberFormat("en-US", { style: "currency", currency }).format(amount)
    : amount.toFixed(2);
