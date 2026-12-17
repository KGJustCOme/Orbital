import { useEffect, useRef, useState } from "react";
import { AreaSeries, BaselineSeries, LineSeries, createChart, type Time } from "lightweight-charts";
import { baseChartOptions, toTime } from "./PriceChart";
import { dateTime, num } from "../lib/format";

export const SERIES = ["#f5f5f4", "#d9b062", "#9fe0b8", "#c8c8c2", "#e9cf94", "#6f6f69", "#9a9a94", "#f09a9a"];

export interface TSeries { id: string; name: string; color?: string; points: { t: number; v: number }[] }

interface Props {
  series: TSeries[];
  height?: number;
  kind?: "line" | "area" | "baseline" | "drawdown";
  baseline?: number;
  format?: (v: number) => string;
  emptyText?: string;
  /** Break the line where consecutive points are further apart than this (ms): no data was recorded
   *  there (e.g. ORBITAL was closed), so the chart must not draw a continuous path through it. */
  gapMs?: number;
}

/** Single-axis time series chart with crosshair tooltip and legend (>= 2 series). */
export default function TimeSeriesChart({ series, height = 260, kind = "line", baseline = 0, format = (v) => num(v, 2), emptyText = "Todavía no hay datos.", gapMs }: Props) {
  const box = useRef<HTMLDivElement>(null);
  // formatter via ref so inline lambdas from callers don't rebuild the chart on every render
  const fmtRef = useRef(format);
  fmtRef.current = format;
  const [tip, setTip] = useState<{ x: number; y: number; time: string; rows: { name: string; color: string; v: string }[] } | null>(null);
  const hasData = series.some((s) => s.points.length > 0);

  useEffect(() => {
    if (!box.current || !hasData) return;
    const chart = createChart(box.current, { ...baseChartOptions(height), handleScale: { axisPressedMouseMove: { time: true, price: false } } });
    const apis = series.flatMap((s, i) => {
      const color = s.color ?? SERIES[i % SERIES.length];
      const all = dedupe(s.points.map((p) => ({ time: toTime(p.t) as Time, value: p.v })));
      const priceFormat = { type: "custom" as const, formatter: (v: number) => fmtRef.current(v) };
      // One chart series per contiguous segment: lightweight-charts would draw a line straight through a
      // whitespace point, so separate series are the only way to show "no data recorded here".
      const segments = splitAtGaps(all, gapMs);
      return segments.map((data, k) => {
        const last = k === segments.length - 1;
        let api;
        if (kind === "baseline") {
          api = chart.addSeries(BaselineSeries, { baseValue: { type: "price", price: baseline }, lineWidth: 2, priceFormat,
            topLineColor: "#9fe0b8", topFillColor1: "rgba(159,224,184,0.22)", topFillColor2: "rgba(159,224,184,0.02)",
            bottomLineColor: "#f09a9a", bottomFillColor1: "rgba(240,154,154,0.02)", bottomFillColor2: "rgba(240,154,154,0.22)", priceLineVisible: false,
            lastValueVisible: last });
        } else if (kind === "drawdown") {
          api = chart.addSeries(AreaSeries, { lineColor: "#f09a9a", topColor: "rgba(240,154,154,0.05)", bottomColor: "rgba(240,154,154,0.28)",
            lineWidth: 2, priceFormat, invertFilledArea: true, priceLineVisible: false, lastValueVisible: last } as never);
        } else if (kind === "area") {
          api = chart.addSeries(AreaSeries, { lineColor: color, topColor: `${color}40`, bottomColor: `${color}05`, lineWidth: 2, priceFormat, priceLineVisible: false, lastValueVisible: last });
        } else {
          api = chart.addSeries(LineSeries, { color, lineWidth: 2, priceFormat, priceLineVisible: false, lastValueVisible: last && series.length <= 4 });
        }
        api.setData(data);
        return { api, s, color };
      });
    });
    chart.timeScale().fitContent();
    chart.subscribeCrosshairMove((p) => {
      if (!p.point || p.time == null) { setTip(null); return; }
      const rows = apis.flatMap(({ api, s, color }) => {
        const d = p.seriesData.get(api) as { value?: number } | undefined;
        return d?.value == null ? [] : [{ name: s.name, color, v: fmtRef.current(d.value) }];
      });
      if (!rows.length) { setTip(null); return; }
      const utc = (p.time as number) * 1000;
      setTip({ x: p.point.x, y: p.point.y, time: dateTime(utc + new Date(utc).getTimezoneOffset() * 60000), rows });
    });
    return () => chart.remove();
  }, [series, height, kind, baseline, hasData, gapMs]);

  if (!hasData) return <div className="empty" style={{ height }}>{emptyText}</div>;
  const w = box.current?.clientWidth ?? 600;
  return (
    <div className="chart-box">
      {series.length >= 2 && (
        <div className="chart-legend" aria-label="legend">
          {series.map((s, i) => <span key={s.id}><i style={{ background: s.color ?? SERIES[i % SERIES.length] }} />{s.name}</span>)}
        </div>
      )}
      <div ref={box} style={{ height }} role="img" aria-label={series.map((s) => s.name).join(", ")} />
      {tip && (
        <div className="chart-tip" style={{ left: Math.min(tip.x + 14, w - 190), top: Math.max(4, tip.y - 10 + (series.length >= 2 ? 26 : 0)) }}>
          <div className="dim" style={{ marginBottom: 3 }}>{tip.time}</div>
          {tip.rows.map((r) => (
            <div key={r.name} style={{ display: "flex", gap: 10, justifyContent: "space-between" }}>
              <span><i style={{ display: "inline-block", width: 8, height: 8, borderRadius: 2, background: r.color, marginRight: 6 }} />{r.name}</span><span>{r.v}</span>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

/** Split a sorted series wherever consecutive points are more than ``gapMs`` apart. */
export function splitAtGaps<T extends { time: Time }>(pts: T[], gapMs?: number): T[][] {
  if (!pts.length) return [];
  if (!gapMs) return [pts];
  const gapS = gapMs / 1000;
  const out: T[][] = [[pts[0]]];
  for (let i = 1; i < pts.length; i++) {
    if ((pts[i].time as number) - (pts[i - 1].time as number) > gapS) out.push([]);
    out[out.length - 1].push(pts[i]);
  }
  return out;
}

export function dedupe<T extends { time: Time }>(pts: T[]): T[] {
  const m = new Map<number, T>();
  for (const p of pts) m.set(p.time as number, p);
  return [...m.entries()].sort((a, b) => a[0] - b[0]).map(([, v]) => v);
}
