import { describe, expect, it } from "vitest";
import { calibrationDots, calibrationGap, cents, efficiencyPaths, seconds } from "./analytics";

describe("efficiencyPaths", () => {
  it("draws truth for every point and breaks the price line where there was no trade yet", () => {
    const { price, truth } = efficiencyPaths(
      [
        { t: 0, price: null, truth: 0.5 },
        { t: 10, price: 40, truth: 0.6 },
        { t: 20, price: 60, truth: 0.7 },
      ],
      100,
      100,
    );
    expect(truth).toBe("M0.0,50.0 L50.0,40.0 L100.0,30.0");
    expect(price).toBe("M50.0,60.0 L100.0,40.0");
  });

  it("needs at least two points", () => {
    expect(efficiencyPaths([{ t: 0, price: 50, truth: 0.5 }])).toEqual({ price: "", truth: "" });
  });

  it("clamps out-of-range values", () => {
    const { price } = efficiencyPaths([{ t: 0, price: 150, truth: 1 }, { t: 1, price: -5, truth: 0 }], 10, 10);
    expect(price).toBe("M0.0,0.0 L10.0,10.0");
  });
});

describe("calibration", () => {
  const buckets = [
    { bucket: 2, avgPrice: 25, yesRate: 0.2, trades: 10 },
    { bucket: 7, avgPrice: 75, yesRate: 0.8, trades: 40 },
  ];

  it("places dots by price and yes rate", () => {
    const d = calibrationDots(buckets, 100);
    expect(d[0].cx).toBe(25);
    expect(d[0].cy).toBeCloseTo(80);
    expect(d[1].r).toBeGreaterThan(d[0].r);
  });

  it("measures the trade-weighted gap from the diagonal", () => {
    expect(calibrationGap(buckets)).toBeCloseTo((10 * 0.05 + 40 * 0.05) / 50);
    expect(calibrationGap([])).toBeNull();
  });
});

describe("formatting", () => {
  it("formats seconds and cents", () => {
    expect(seconds(null)).toBe("—");
    expect(seconds(2)).toBe("2.0 s");
    expect(seconds(42)).toBe("42 s");
    expect(seconds(125)).toBe("2 min 5 s");
    expect(cents(3.14)).toBe("3.1¢");
    expect(cents(null)).toBe("—");
  });
});
