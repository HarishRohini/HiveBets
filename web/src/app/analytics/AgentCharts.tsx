"use client";
import { useEffect, useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { analyticsApi, calibrationDots, calibrationGap, cents, efficiencyPaths } from "@/lib/analytics";
import { money } from "@/lib/format";
import { personaLabel } from "@/lib/persona";
import { Bars } from "@/components/LineChart";

const EMPTY = "Appears once the world engine has run simulated markets and the AI traders have traded in them.";

/** "Did the price track the true odds?" — market price against the hidden probability for one simulated market. */
export function EfficiencyCard() {
  const list = useQuery({ queryKey: ["an", "eff-list"], queryFn: analyticsApi.efficiencyMarkets, refetchInterval: 60000 });
  const markets = list.data ?? [];
  const [picked, setPicked] = useState<string | null>(null);
  useEffect(() => {
    // Open on a market that traded (has a price to compare), not one agents never touched.
    if (!picked && markets.length) setPicked((markets.find((m) => m.meanAbsErrorCents != null) ?? markets[0]).marketId);
  }, [markets, picked]);
  const eff = useQuery({
    queryKey: ["an", "eff", picked],
    queryFn: () => analyticsApi.efficiency(picked as string),
    enabled: !!picked,
    refetchInterval: 60000,
  });
  const paths = useMemo(() => efficiencyPaths(eff.data?.points ?? []), [eff.data]);
  const current = markets.find((m) => m.marketId === picked);

  return (
    <section aria-label="Price against true odds" className="card flex flex-col gap-3.5" data-testid="efficiency-chart">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <h2 className="text-[15px] font-semibold">Did the price track the true odds?</h2>
          <p className="mt-1 text-[13px] text-mute">
            {current ? `Average gap ${cents(current.meanAbsErrorCents)}${current.outcome ? ` · resolved ${current.outcome === "YES" ? "Yes" : "No"}` : ""}` : "Simulated markets, open to close"}
          </p>
        </div>
        {markets.length > 0 && (
          <label className="flex min-w-0 max-w-full flex-col gap-1 text-xs text-mute">
            <span className="sr-only">Market</span>
            <select
              data-testid="efficiency-market-select"
              value={picked ?? ""}
              onChange={(e) => setPicked(e.target.value)}
              className="max-w-[300px] truncate rounded-lg border border-edge bg-card px-3 py-2 text-[13px] text-ink"
            >
              {markets.map((m) => (
                <option key={m.marketId} value={m.marketId}>{m.question}</option>
              ))}
            </select>
          </label>
        )}
      </div>
      {markets.length === 0 || !eff.data?.available || !paths.truth ? (
        <p className="text-[13px] text-mute">{eff.data?.reason && markets.length ? eff.data.reason : EMPTY}</p>
      ) : (
        <>
          <svg role="img" aria-label="Market price against the hidden true odds over the life of the market" viewBox="0 0 800 240" preserveAspectRatio="none" className="block h-[240px] w-full">
            <path d="M0,60 H800 M0,120 H800 M0,180 H800" stroke="#262D36" strokeWidth={1} fill="none" vectorEffect="non-scaling-stroke" />
            <path d={paths.truth} stroke="#E6EDF3" strokeWidth={2} strokeDasharray="6 5" fill="none" vectorEffect="non-scaling-stroke" />
            <path d={paths.price} stroke="#58A6FF" strokeWidth={2} fill="none" vectorEffect="non-scaling-stroke" />
          </svg>
          <div className="flex flex-wrap gap-x-5 gap-y-2 text-xs text-mute">
            <span><span className="mr-1.5 inline-block h-0.5 w-3.5 bg-yes align-middle" />Market price</span>
            <span><span className="mr-1.5 inline-block w-3.5 border-t-2 border-dashed border-ink align-middle" />Hidden true odds</span>
            <span className="font-mono">0¢ – 100¢</span>
          </div>
        </>
      )}
    </section>
  );
}

/** "Are prices honest?" — when the market said 70%, did YES happen 70% of the time? */
export function CalibrationCard() {
  const q = useQuery({ queryKey: ["an", "calibration"], queryFn: analyticsApi.calibration, refetchInterval: 60000 });
  const buckets = q.data ?? [];
  const dots = calibrationDots(buckets);
  const gap = calibrationGap(buckets);
  return (
    <section aria-label="Calibration" className="card flex flex-col gap-3.5" data-testid="calibration-chart">
      <div>
        <h2 className="text-[15px] font-semibold">Are prices honest?</h2>
        <p className="mt-1 text-[13px] text-mute">When the market said 70%, did yes happen 70% of the time?</p>
      </div>
      {buckets.length === 0 ? (
        <p className="text-[13px] text-mute">{EMPTY}</p>
      ) : (
        <div className="flex flex-wrap items-center gap-5">
          <svg role="img" aria-label="Calibration: dots near the diagonal mean prices matched how often yes happened" viewBox="0 0 240 240" className="block h-[240px] w-[240px] flex-none border-b border-l border-edge">
            <path d="M0,240 L240,0" stroke="#9BA7B4" strokeWidth={1} strokeDasharray="4 4" fill="none" />
            {dots.map((d) => (
              <circle key={d.b.bucket} cx={d.cx} cy={d.cy} r={d.r} fill="#58A6FF">
                <title>{`${d.b.avgPrice.toFixed(0)}¢ → yes ${(d.b.yesRate * 100).toFixed(0)}% (${d.b.trades} trades)`}</title>
              </circle>
            ))}
          </svg>
          <ul className="flex min-w-[160px] flex-1 list-none flex-col gap-2.5 text-[13px] text-soft">
            <li>Across: price when traded</li>
            <li>Up: how often yes happened</li>
            <li><span className="mr-1.5 inline-block w-3.5 border-t-2 border-dashed border-mute align-middle" />Perfectly honest prices</li>
            <li><span className="mr-1.5 inline-block h-2.5 w-2.5 rounded-full bg-yes align-middle" />This market crowd (bigger = more trades)</li>
            {gap != null && <li className="font-mono text-ink">Average gap {(gap * 100).toFixed(1)} points</li>}
          </ul>
        </div>
      )}
    </section>
  );
}

/** "Which personas make money?" — average profit per AI trader, by persona group. */
export function PersonaCard() {
  const q = useQuery({ queryKey: ["an", "personas"], queryFn: analyticsApi.personas, refetchInterval: 60000 });
  const rows = q.data ?? [];
  return (
    <section aria-label="Profit by persona" className="card flex flex-col gap-3.5" data-testid="persona-bars">
      <div>
        <h2 className="text-[15px] font-semibold">Which personas make money?</h2>
        <p className="mt-1 text-[13px] text-mute">Average profit per agent, by persona group</p>
      </div>
      {rows.length === 0 ? (
        <p className="text-[13px] text-mute">{EMPTY}</p>
      ) : (
        <>
          <Bars
            rows={rows.map((r) => ({
              name: personaLabel(r.persona),
              value: r.avgProfitCents,
              label: money(Math.round(r.avgProfitCents), { sign: true }),
              tone: r.avgProfitCents < 0 ? "no" : "yes",
            }))}
          />
          <div className="flex flex-wrap gap-x-5 gap-y-2 text-xs text-mute">
            <span><span className="mr-1.5 inline-block h-2.5 w-2.5 rounded-sm bg-yes align-middle" />Profit</span>
            <span><span className="mr-1.5 inline-block h-2.5 w-2.5 rounded-sm bg-no align-middle" />Loss</span>
            <span>{rows.reduce((s, r) => s + r.agents, 0)} agents · {rows.reduce((s, r) => s + r.retired, 0)} went broke</span>
          </div>
        </>
      )}
    </section>
  );
}
