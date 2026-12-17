import { useMemo, useState } from "react";
import PriceChart from "../charts/PriceChart";
import TimeSeriesChart from "../charts/TimeSeriesChart";
import { api } from "../lib/api";
import { pct, strategyName, time, usd, signedUsd } from "../lib/format";
import { useFetch, useLive } from "../lib/store";
import { Empty, LoadState, Panel, Seg, Toggle } from "../components/ui";

const TFS = ["1m", "5m", "15m", "1h", "4h", "1d"] as const;
const RANGES = ["24h", "7d", "30d"] as const;
const RANGE_H: Record<string, number> = { "24h": 24, "7d": 168, "30d": 720 };

export default function Analytics() {
  const { status, version } = useLive();
  const symbols = status?.market.symbols ?? ["BTC/USDT"];
  const [symbol, setSymbol] = useState("BTC/USDT");
  const [tf, setTf] = useState<(typeof TFS)[number]>("1h");
  const [opts, setOpts] = useState({ ema: true, bands: true, levels: true, osc: true });
  const [range, setRange] = useState<(typeof RANGES)[number]>("7d");
  const candles = useFetch(() => api.candles(symbol, tf, 500), [symbol, tf], 60_000);
  const port = useFetch(() => api.portfolio(RANGE_H[range]), [range, version.portfolio]);
  const curves = useFetch(() => api.strategyCurves(), [version.position]);

  const equity = useMemo(() => [{ id: "e", name: "Valor simulado", points: (port.data?.snapshots ?? []).map((s) => ({ t: s.ts, v: s.equity })) }], [port.data]);
  const dd = useMemo(() => [{ id: "d", name: "Caída", points: (port.data?.snapshots ?? []).map((s) => ({ t: s.ts, v: -s.drawdown_pct })) }], [port.data]);
  const strat = useMemo(() => Object.entries(curves.data?.curves ?? {}).sort().map(([id, pts]) => ({ id, name: strategyName(id), points: pts.map((p) => ({ t: p.t, v: p.pnl })) })), [curves.data]);
  const fmtUsd = useMemo(() => (v: number) => usd(v), []);
  const fmtSigned = useMemo(() => (v: number) => signedUsd(v), []);
  const fmtPct = useMemo(() => (v: number) => pct(v, 2, false), []);

  return (
    <div className="page">
      <Panel title={<>Análisis de precio · {symbol} · {tf}</>} flush actions={
        <div className="toolbar">
          <select className="input mono" value={symbol} onChange={(e) => setSymbol(e.target.value)} aria-label="Activo">{symbols.map((s) => <option key={s}>{s}</option>)}</select>
          <Seg options={TFS} value={tf} onChange={setTf} label="Temporalidad" />
          {([["ema", "EMAs"], ["bands", "Bollinger"], ["levels", "Soportes/resist."], ["osc", "RSI/MACD"]] as const).map(([k, l]) => (
            <span key={k} className="toolbar" style={{ gap: 5 }}><Toggle checked={opts[k]} label={l} onChange={(v) => setOpts({ ...opts, [k]: v })} /><span className="dim" style={{ fontSize: 11 }}>{l}</span></span>))}
        </div>}>
        {candles.error ? <Empty>{candles.error}</Empty> : candles.data ? (
          <>
            <PriceChart data={candles.data} height={620} showEma={opts.ema} showBands={opts.bands} showLevels={opts.levels} showOscillators={opts.osc} />
            <div className="chart-legend" style={{ paddingBottom: 10 }}>
              {opts.ema && <><span><i style={{ background: "#338ced" }} />EMA 9</span><span><i style={{ background: "#e76624" }} />EMA 21</span><span><i style={{ background: "#9887ef" }} />EMA 200</span></>}
              {opts.bands && <span><i style={{ background: "rgba(149,161,177,0.7)" }} />Bollinger (20, 2)</span>}
              {opts.levels && <span className="dim">S / R = soporte / resistencia estimados</span>}
              {opts.osc && <span className="dim">RSI(14) con 30/70 · MACD(12,26,9): línea, señal, histograma</span>}
              <span className="source-tag" style={{ marginLeft: "auto" }}>fuente {candles.data.source} · {candles.data.candles.length} velas · descargado {time(candles.data.fetched_at)}</span>
            </div>
          </>
        ) : <LoadState rows={10} />}
      </Panel>

      <div className="grid g-2">
        <Panel title="Rendimiento de la cartera simulada" flush actions={<Seg options={RANGES} value={range} onChange={setRange} label="Periodo" />}>
          {port.data ? <TimeSeriesChart series={equity} gapMs={5 * 60_000} kind="baseline" baseline={port.data.initial_balance} height={260} format={fmtUsd}
            emptyText="Todavía no hay instantáneas en este periodo (se guardan cada minuto mientras ORBITAL está en marcha)." /> : <LoadState error={port.error} rows={6} onRetry={port.reload} />}
        </Panel>
        <Panel title="Caída desde el máximo (%)" flush>
          {port.data ? <TimeSeriesChart series={dd} gapMs={5 * 60_000} kind="drawdown" height={260} format={fmtPct} emptyText="Todavía no hay instantáneas en este periodo." /> : <LoadState error={port.error} rows={6} onRetry={port.reload} />}
        </Panel>
      </div>
      <Panel title="Rendimiento por estrategia · beneficio/pérdida simulado realizado acumulado (USDT)" flush>
        {curves.data ? <TimeSeriesChart series={strat} height={300} format={fmtSigned} emptyText="Todavía no hay operaciones simuladas cerradas. Las curvas aparecen al cerrarse posiciones." /> : <LoadState error={curves.error} rows={6} onRetry={curves.reload} />}
      </Panel>
    </div>
  );
}
