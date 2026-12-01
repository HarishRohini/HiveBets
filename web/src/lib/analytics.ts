/** Phase 4 analytics: types, fetchers and pure chart helpers for the admin Analytics screen. */
import { API_URL } from "./config";
import { ApiError } from "./api";

export interface AgentSummary {
  avgPricingErrorCents: number | null;
  reactionSeconds: number | null;
  agents: number;
  agentsRetired: number;
}

export interface EfficiencyMarket {
  marketId: string;
  question: string;
  status: string;
  outcome: "YES" | "NO" | null;
  points: number;
  meanAbsErrorCents: number | null;
  lastAt: string | null;
}

export interface EfficiencyPoint {
  t: number; // epoch seconds
  price: number | null; // YES price in cents, null before the first trade
  truth: number; // hidden probability 0..1
}

export interface Efficiency {
  marketId: string;
  available: boolean;
  question?: string;
  outcome?: "YES" | "NO" | null;
  meanAbsErrorCents?: number | null;
  reason?: string;
  points: EfficiencyPoint[];
}

export interface CalibrationBucket {
  bucket: number;
  avgPrice: number;
  yesRate: number;
  trades: number;
}

export interface PersonaProfit {
  persona: string;
  agents: number;
  avgProfitCents: number;
  retired: number;
}

export interface Reaction {
  medianSeconds: number | null;
  samples: number;
  byMarket: { marketId: string; headlines: number; samples: number; medianSeconds: number | null }[];
}

async function get<T>(path: string): Promise<T> {
  let res: Response;
  try {
    res = await fetch(API_URL + path, { credentials: "include", cache: "no-store" });
  } catch {
    throw new ApiError(0, "NETWORK", "Can't reach the server. Check that the stack is running.");
  }
  const text = await res.text();
  let body: unknown;
  try {
    body = text ? JSON.parse(text) : undefined;
  } catch {
    body = undefined;
  }
  if (!res.ok) {
    const b = body as { error?: string; message?: string } | undefined;
    throw new ApiError(res.status, b?.error ?? `HTTP_${res.status}`, b?.message ?? (res.status === 403 ? "Not allowed." : "Request failed."));
  }
  return body as T;
}

export const analyticsApi = {
  summary: () => get<AgentSummary>("/api/analytics/summary"),
  efficiencyMarkets: () => get<EfficiencyMarket[]>("/api/analytics/efficiency"),
  efficiency: (id: string) => get<Efficiency>(`/api/analytics/markets/${encodeURIComponent(id)}/efficiency`),
  calibration: () => get<CalibrationBucket[]>("/api/analytics/calibration"),
  personas: () => get<PersonaProfit[]>("/api/analytics/personas"),
  reaction: () => get<Reaction>("/api/analytics/reaction"),
};

/** SVG paths for price (cents) and hidden truth (as cents) on a 0-100 scale; price gaps start a new segment. */
export function efficiencyPaths(points: EfficiencyPoint[], width = 800, height = 240): { price: string; truth: string } {
  if (points.length < 2) return { price: "", truth: "" };
  const t0 = points[0].t;
  const span = Math.max(1, points[points.length - 1].t - t0);
  const x = (t: number) => ((t - t0) / span) * width;
  const y = (cents: number) => height - (Math.max(0, Math.min(100, cents)) / 100) * height;
  const truth = points.map((p, i) => `${i === 0 ? "M" : "L"}${x(p.t).toFixed(1)},${y(p.truth * 100).toFixed(1)}`).join(" ");
  let price = "";
  let pen = false;
  for (const p of points) {
    if (p.price == null) {
      pen = false;
      continue;
    }
    price += `${pen ? " L" : (price ? " M" : "M")}${x(p.t).toFixed(1)},${y(p.price).toFixed(1)}`;
    pen = true;
  }
  return { price, truth };
}

/** Calibration dots: x = average traded price (0..1), y = how often YES happened; r grows with trades. */
export function calibrationDots(buckets: CalibrationBucket[], size = 240): { cx: number; cy: number; r: number; b: CalibrationBucket }[] {
  const maxTrades = Math.max(1, ...buckets.map((b) => b.trades));
  return buckets.map((b) => ({
    cx: (Math.max(0, Math.min(100, b.avgPrice)) / 100) * size,
    cy: size - Math.max(0, Math.min(1, b.yesRate)) * size,
    r: 3 + 5 * Math.sqrt(b.trades / maxTrades),
    b,
  }));
}

/** Brier-style gap between price and outcome frequency, weighted by trades (0 = perfectly honest prices). */
export function calibrationGap(buckets: CalibrationBucket[]): number | null {
  const n = buckets.reduce((s, b) => s + b.trades, 0);
  if (n === 0) return null;
  return buckets.reduce((s, b) => s + b.trades * Math.abs(b.avgPrice / 100 - b.yesRate), 0) / n;
}

export function seconds(s: number | null | undefined): string {
  if (s == null) return "—";
  if (s < 60) return `${s < 10 ? s.toFixed(1) : Math.round(s)} s`;
  return `${Math.floor(s / 60)} min ${Math.round(s % 60)} s`;
}

export function cents(c: number | null | undefined): string {
  return c == null ? "—" : `${c.toFixed(1)}¢`;
}
