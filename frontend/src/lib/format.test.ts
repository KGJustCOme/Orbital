import { describe, expect, it } from "vitest";
import { NA, age, pct, price, signedUsd, strategyName, tone } from "./format";

describe("format", () => {
  it("never renders missing values as zero", () => {
    for (const f of [price, (x: number | null) => pct(x), (x: number | null) => signedUsd(x)]) {
      expect(f(null)).toBe(NA);
      expect(f(Number.NaN)).toBe(NA);
    }
    expect(age(null)).toBe(NA);
  });
  it("adapts price precision to magnitude", () => {
    expect(price(45123.456)).toBe("45,123.46");
    expect(price(1.23456)).toBe("1.2346");
    expect(price(0.0451234)).toBe("0.04512");
  });
  it("signs percentages and P&L", () => {
    expect(pct(1.234)).toBe("+1.23%");
    expect(pct(-1.234)).toBe("−1.23%");
    expect(signedUsd(-5)).toBe("−5.00");
    expect(tone(2)).toBe("up");
    expect(tone(-2)).toBe("down");
    expect(tone(0)).toBe("");
  });
  it("names strategies", () => {
    expect(strategyName("macd_trend")).toBe("MACD Trend");
    expect(strategyName("my_new_strategy")).toBe("My New Strategy");
  });
});
