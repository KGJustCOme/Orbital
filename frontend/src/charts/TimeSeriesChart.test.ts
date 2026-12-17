import { describe, expect, it } from "vitest";
import type { Time } from "lightweight-charts";
import { dedupe, splitAtGaps } from "./TimeSeriesChart";

const pt = (t: number, value = 1) => ({ time: t as Time, value });

describe("splitAtGaps", () => {
  it("starts a new segment after every gap longer than the threshold", () => {
    const segs = splitAtGaps([pt(0), pt(60), pt(120), pt(4000), pt(4060), pt(9000)], 300_000);
    expect(segs.map((s) => s.map((p) => p.time))).toEqual([[0, 60, 120], [4000, 4060], [9000]]);
  });
  it("keeps one segment without a threshold or with regular data", () => {
    const pts = [pt(0), pt(60), pt(120)];
    expect(splitAtGaps(pts)).toEqual([pts]);
    expect(splitAtGaps(pts, 300_000)).toEqual([pts]);
    expect(splitAtGaps([], 300_000)).toEqual([]);
  });
});

describe("dedupe", () => {
  it("keeps the last value per timestamp, sorted", () => {
    expect(dedupe([pt(5, 1), pt(1, 2), pt(5, 3)])).toEqual([pt(1, 2), pt(5, 3)]);
  });
});
