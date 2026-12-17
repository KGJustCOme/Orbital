import { useEffect, useRef, useState } from "react";
import {
  CandlestickSeries, ColorType, CrosshairMode, HistogramSeries, LineSeries, LineStyle, createChart, createSeriesMarkers,
  type IChartApi, type SeriesMarker, type Time, type UTCTimestamp,
} from "lightweight-charts";
import type { CandleResponse } from "../lib/api";
import { price as fmtPrice, num, compact, dateTime, pct, LOCALE } from "../lib/format";

export const CHART_COLORS = {
  up: "#9fe0b8", down: "#f09a9a", text: "#77776f", grid: "rgba(255,255,255,0.04)", border: "rgba(255,255,255,0.08)",
  ema9: "#f5f5f4", ema21: "#d9b062", ema200: "#9a9a94", bb: "rgba(149,161,177,0.55)", rsi: "#f5f5f4",
  macd: "#f5f5f4", signal: "#d9b062", crosshair: "rgba(217,176,98,0.45)",
};

/** Lightweight-charts renders UTC; shift epoch-ms to local wall time for display. */
export const toTime = (ms: number) => (Math.floor(ms / 1000) - new Date(ms).getTimezoneOffset() * 60) as UTCTimestamp;

export function baseChartOptions(height: number) {
  return {
    height,
    autoSize: true,
    layout: { background: { type: ColorType.Solid, color: "transparent" }, textColor: CHART_COLORS.text,
      fontFamily: "JetBrains Mono, Consolas, monospace", fontSize: 11, attributionLogo: false,
      panes: { separatorColor: CHART_COLORS.border, separatorHoverColor: "rgba(217,176,98,0.25)", enableResize: true } },
    grid: { vertLines: { color: CHART_COLORS.grid }, horzLines: { color: CHART_COLORS.grid } },
    rightPriceScale: { borderColor: CHART_COLORS.border },
    // Spanish date labels and decimal comma on the axes (series with a custom formatter keep theirs)
    localization: { locale: LOCALE, priceFormatter: (p: number) => fmtPrice(p) },
    timeScale: { borderColor: CHART_COLORS.border, timeVisible: true, secondsVisible: false, rightOffset: 4 },
    crosshair: { mode: CrosshairMode.Normal,
      vertLine: { color: CHART_COLORS.crosshair, labelBackgroundColor: "#1a1a1a", style: LineStyle.Dashed },
      horzLine: { color: CHART_COLORS.crosshair, labelBackgroundColor: "#1a1a1a", style: LineStyle.Dashed } },
  } as const;
}

export interface ChartMarker { t: number; side: "buy" | "sell"; text: string }

interface Props {
  data: CandleResponse;
  height?: number;
  showEma?: boolean;
  showBands?: boolean;
  showLevels?: boolean;
  showOscillators?: boolean;
  markers?: ChartMarker[];
}

const NO_MARKERS: ChartMarker[] = [];   // stable default: a fresh [] would re-run the chart effect every render

export default function PriceChart({ data, height = 560, showEma = true, showBands = false, showLevels = true, showOscillators = true, markers = NO_MARKERS }: Props) {
  const box = useRef<HTMLDivElement>(null);
  const chartRef = useRef<IChartApi | null>(null);
  const [legend, setLegend] = useState<Record<string, string> | null>(null);

  useEffect(() => {
    if (!box.current) return;
    const chart = createChart(box.current, baseChartOptions(height));
    chartRef.current = chart;
    const cs = data.candles;
    const ind = data.indicators;
    const t = cs.map((c) => toTime(c.t));
    // indicators are computed on closed candles only; align by index
    const line = (vals: (number | null)[]) => vals.flatMap((v, i) => (v == null || t[i] == null ? [] : [{ time: t[i] as Time, value: v }]));

    const candle = chart.addSeries(CandlestickSeries, {
      upColor: CHART_COLORS.up, downColor: CHART_COLORS.down, borderVisible: false,
      wickUpColor: CHART_COLORS.up, wickDownColor: CHART_COLORS.down, priceLineColor: "rgba(217,176,98,0.6)",
      priceFormat: { type: "price", precision: precisionFor(cs[cs.length - 1]?.c), minMove: 1 / 10 ** precisionFor(cs[cs.length - 1]?.c) },
    });
    candle.setData(cs.map((c, i) => ({ time: t[i], open: c.o, high: c.h, low: c.l, close: c.c })));

    const vol = chart.addSeries(HistogramSeries, { priceScaleId: "vol", priceFormat: { type: "volume" }, lastValueVisible: false, priceLineVisible: false });
    chart.priceScale("vol").applyOptions({ scaleMargins: { top: 0.82, bottom: 0 } });
    vol.setData(cs.map((c, i) => ({ time: t[i], value: c.v, color: c.c >= c.o ? "rgba(159,224,184,0.32)" : "rgba(240,154,154,0.32)" })));

    const ovl = { lineWidth: 2 as const, lastValueVisible: false, priceLineVisible: false, crosshairMarkerVisible: false };
    if (showEma) {
      chart.addSeries(LineSeries, { ...ovl, color: CHART_COLORS.ema9 }).setData(line(ind.ema_fast));
      chart.addSeries(LineSeries, { ...ovl, color: CHART_COLORS.ema21 }).setData(line(ind.ema_mid));
      chart.addSeries(LineSeries, { ...ovl, color: CHART_COLORS.ema200 }).setData(line(ind.ema_trend));
    }
    if (showBands) {
      for (const k of ["bb_upper", "bb_lower"]) chart.addSeries(LineSeries, { ...ovl, lineWidth: 1, color: CHART_COLORS.bb }).setData(line(ind[k]));
      chart.addSeries(LineSeries, { ...ovl, lineWidth: 1, lineStyle: LineStyle.Dotted, color: CHART_COLORS.bb }).setData(line(ind.bb_middle));
    }
    if (showLevels) {
      data.levels.supports.slice(0, 2).forEach((l) => candle.createPriceLine({ price: l.price, color: "rgba(159,224,184,0.45)", lineWidth: 1, lineStyle: LineStyle.LargeDashed, axisLabelVisible: true, title: "S" }));
      data.levels.resistances.slice(0, 2).forEach((l) => candle.createPriceLine({ price: l.price, color: "rgba(240,154,154,0.45)", lineWidth: 1, lineStyle: LineStyle.LargeDashed, axisLabelVisible: true, title: "R" }));
    }
    if (markers.length) {
      const first = cs[0]?.t ?? 0;
      const ms: SeriesMarker<Time>[] = markers.filter((m) => m.t >= first).sort((a, b) => a.t - b.t).map((m) => ({
        time: toTime(snapTo(m.t, cs.map((c) => c.t))), position: m.side === "buy" ? "belowBar" : "aboveBar",
        color: m.side === "buy" ? CHART_COLORS.up : CHART_COLORS.down, shape: m.side === "buy" ? "arrowUp" : "arrowDown", text: m.text, size: 1,
      }));
      createSeriesMarkers(candle, ms);
    }

    if (showOscillators) {
      const rsi = chart.addSeries(LineSeries, { color: CHART_COLORS.rsi, lineWidth: 2, priceLineVisible: false, lastValueVisible: true }, 1);
      rsi.setData(line(ind.rsi));
      [70, 30].forEach((lv) => rsi.createPriceLine({ price: lv, color: "rgba(149,161,177,0.35)", lineWidth: 1, lineStyle: LineStyle.Dashed, axisLabelVisible: false, title: "" }));
      const hist = chart.addSeries(HistogramSeries, { priceLineVisible: false, lastValueVisible: false }, 2);
      hist.setData(ind.macd_hist.flatMap((v, i) => (v == null ? [] : [{ time: t[i], value: v, color: v >= 0 ? "rgba(159,224,184,0.55)" : "rgba(240,154,154,0.55)" }])));
      chart.addSeries(LineSeries, { color: CHART_COLORS.macd, lineWidth: 2, priceLineVisible: false, lastValueVisible: false }, 2).setData(line(ind.macd));
      chart.addSeries(LineSeries, { color: CHART_COLORS.signal, lineWidth: 2, priceLineVisible: false, lastValueVisible: false }, 2).setData(line(ind.macd_signal));
      const panes = chart.panes();
      panes[0]?.setStretchFactor(3.2);
      panes[1]?.setStretchFactor(1);
      panes[2]?.setStretchFactor(1);
    }
    chart.timeScale().setVisibleLogicalRange({ from: Math.max(0, cs.length - 160), to: cs.length + 3 });

    const describe = (i: number) => {
      const c = cs[i];
      if (!c) return null;
      // indicators exist for closed bars only; a forming bar shows the last closed values
      i = Math.min(i, ind.rsi.length - 1);
      const out: Record<string, string> = {
        time: dateTime(c.t), O: fmtPrice(c.o), H: fmtPrice(c.h), L: fmtPrice(c.l), C: fmtPrice(c.c), Vol: compact(c.v),
        chg: pct(((c.c - c.o) / c.o) * 100),
      };
      if (showEma) { out.EMA9 = fmtPrice(ind.ema_fast[i]); out.EMA21 = fmtPrice(ind.ema_mid[i]); out.EMA200 = fmtPrice(ind.ema_trend[i]); }
      if (showOscillators) { out.RSI = num(ind.rsi[i], 1); out.MACD = num(ind.macd_hist[i], 4); }
      if (!c.closed) out.state = "forming";
      return out;
    };
    setLegend(describe(cs.length - 1));
    chart.subscribeCrosshairMove((p) => {
      if (p.logical == null || p.logical < 0 || p.logical >= cs.length) { setLegend(describe(cs.length - 1)); return; }
      setLegend(describe(Math.round(p.logical)));
    });
    return () => { chart.remove(); chartRef.current = null; };
  }, [data, height, showEma, showBands, showLevels, showOscillators, markers]);

  return (
    <div className="chart-box">
      {legend && (
        <div className="mono" style={{ position: "absolute", top: 6, left: 10, zIndex: 3, fontSize: 11, display: "flex", gap: 10, flexWrap: "wrap", pointerEvents: "none", color: "var(--text-secondary)", maxWidth: "88%" }}>
          <span style={{ color: "var(--text-primary)" }}>{legend.time}</span>
          {([["O", "A"], ["H", "Máx"], ["L", "Mín"], ["C", "C"]] as const).map(([k, l]) => <span key={k} title={{ O: "Apertura", H: "Máximo", L: "Mínimo", C: "Cierre" }[k]}><span className="dim">{l}</span> {legend[k]}</span>)}
          <span className={legend.chg.startsWith("−") || legend.chg.startsWith("-") ? "down" : "up"}>{legend.chg}</span>
          <span><span className="dim">Vol</span> {legend.Vol}</span>
          {legend.EMA9 && <><span style={{ color: CHART_COLORS.ema9 }}>EMA9 {legend.EMA9}</span><span style={{ color: CHART_COLORS.ema21 }}>EMA21 {legend.EMA21}</span><span style={{ color: CHART_COLORS.ema200 }}>EMA200 {legend.EMA200}</span></>}
          {legend.RSI && <span><span className="dim">RSI</span> {legend.RSI}</span>}
          {legend.MACD && <span><span className="dim">MACD-H</span> {legend.MACD}</span>}
          {legend.state && <span className="badge warning" style={{ padding: "0 5px" }}>vela en formación</span>}
        </div>
      )}
      <div ref={box} style={{ height }} aria-label={`${data.symbol} ${data.timeframe} candlestick chart`} role="img" />
    </div>
  );
}

function precisionFor(p: number | undefined): number {
  if (!p) return 2;
  return p >= 1000 ? 2 : p >= 100 ? 3 : p >= 1 ? 4 : p >= 0.01 ? 5 : 7;
}

function snapTo(t: number, times: number[]): number {
  let best = times[0];
  for (const x of times) { if (x <= t) best = x; else break; }
  return best;
}
