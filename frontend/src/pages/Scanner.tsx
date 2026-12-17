import { useMemo, useState } from "react";
import { api, type ScannerRow } from "../lib/api";
import { age, compact, num, pct, price, time, tone } from "../lib/format";
import { useFetch, useLive } from "../lib/store";
import { Badge, Banner, DataTable, Empty, LivePrice, Panel, Skeleton, Unavailable } from "../components/ui";

const TREND_KIND: Record<string, string> = { UPTREND: "buy", WEAK_UPTREND: "buy", DOWNTREND: "sell", WEAK_DOWNTREND: "sell", RANGE: "", UNKNOWN: "" };
const TREND_ES: Record<string, string> = { UPTREND: "alcista", WEAK_UPTREND: "alcista débil", DOWNTREND: "bajista", WEAK_DOWNTREND: "bajista débil", RANGE: "lateral", UNKNOWN: "desconocida" };

export default function Scanner() {
  const { tickers, prevPrices, version } = useLive();
  const scan = useFetch(() => api.scanner(), [version.analysis], 15_000);
  const [filter, setFilter] = useState("");
  const [trend, setTrend] = useState("ALL");

  const rows = useMemo(() => (scan.data ?? []).map((r) => ({ ...r, ticker: tickers[r.symbol] ?? r.ticker }))
    .filter((r) => r.symbol.toLowerCase().includes(filter.toLowerCase()))
    .filter((r) => trend === "ALL" || (r.analysis.trend?.state ?? "UNKNOWN").includes(trend)), [scan.data, tickers, filter, trend]);

  const a = (r: ScannerRow) => r.analysis;
  return (
    <div className="page">
      {scan.error && <Banner kind="critical">No se han podido cargar los mercados: {scan.error}</Banner>}
      <Panel title="Activos monitorizados" flush actions={
        <div className="toolbar">
          <input className="input" placeholder="Filtrar activo…" value={filter} onChange={(e) => setFilter(e.target.value)} aria-label="Filtrar activo" style={{ width: 160 }} />
          <select className="input" value={trend} onChange={(e) => setTrend(e.target.value)} aria-label="Filtro de tendencia">
            <option value="ALL">Todas las tendencias</option><option value="UPTREND">Alcistas</option><option value="DOWNTREND">Bajistas</option><option value="RANGE">Laterales</option>
          </select>
        </div>}>
        {!scan.data ? <Skeleton rows={7} /> : (
          <DataTable rows={rows} rowKey={(r) => r.symbol} initialSort={{ key: "qv", dir: -1 }}
            empty={<Empty>Ningún activo coincide con el filtro.</Empty>}
            columns={[
              { key: "sym", header: "Activo", sort: (r) => r.symbol, render: (r) => <div><b>{r.symbol}</b>{r.blocked && <div><Badge kind="warning" title={r.blocked}>! entradas bloqueadas</Badge></div>}{r.unavailable && <div className="dim" style={{ fontSize: 11 }}>{r.unavailable}</div>}</div> },
              { key: "price", header: "Precio", num: true, sort: (r) => r.ticker?.price, render: (r) => r.ticker ? <LivePrice value={r.ticker.price} prev={prevPrices[r.symbol]} text={price(r.ticker.price)} /> : <Unavailable reason={r.unavailable} /> },
              { key: "chg", header: "24 h %", num: true, sort: (r) => r.ticker?.change_pct, render: (r) => <span className={`num ${tone(r.ticker?.change_pct)}`}>{pct(r.ticker?.change_pct)}</span> },
              { key: "rng", header: "Rango 24 h", num: true, render: (r) => r.ticker?.low_24h != null ? <span className="num dim">{price(r.ticker.low_24h)} – {price(r.ticker.high_24h)}</span> : <Unavailable /> },
              { key: "qv", header: "Volumen 24 h (USDT)", num: true, sort: (r) => r.ticker?.quote_volume, render: (r) => <span className="num">{compact(r.ticker?.quote_volume)}</span> },
              { key: "vr", header: "Vol. relativo", num: true, title: "Volumen de la última vela frente a la media de 20 velas", sort: (r) => a(r).volume_ratio, render: (r) => <span className="num">{num(a(r).volume_ratio, 2)}×</span> },
              { key: "vol", header: "Volatilidad", num: true, title: "ATR en % del precio (por vela)", sort: (r) => a(r).atr_pct, render: (r) => <span className="num">{pct(a(r).atr_pct, 2, false)}</span> },
              { key: "trend", header: "Tendencia", sort: (r) => a(r).trend?.state, render: (r) => a(r).available ? <Badge kind={TREND_KIND[a(r).trend?.state ?? ""] ?? ""} title={a(r).trend?.reason}>{TREND_ES[a(r).trend?.state ?? "UNKNOWN"] ?? a(r).trend?.state}</Badge> : <Unavailable reason={a(r).reason} /> },
              { key: "adx", header: "ADX", num: true, sort: (r) => a(r).adx, render: (r) => <span className="num">{num(a(r).adx, 1)}</span> },
              { key: "rsi", header: "RSI", num: true, sort: (r) => a(r).rsi, render: (r) => <RsiCell v={a(r).rsi} /> },
              { key: "macd", header: "Histograma MACD", num: true, sort: (r) => a(r).macd_hist, render: (r) => <span className={`num ${tone(a(r).macd_hist)}`}>{a(r).macd_hist == null ? "—" : a(r).macd_hist!.toPrecision(3)}</span> },
              { key: "bb", header: "%B", num: true, title: "Posición dentro de las bandas de Bollinger (0 = inferior, 1 = superior)", sort: (r) => a(r).bb_percent_b, render: (r) => <span className="num">{num(a(r).bb_percent_b, 2)}</span> },
              { key: "sr", header: "Soporte / resist.", num: true, render: (r) => <span className="num dim">{price(a(r).support)} / {price(a(r).resistance)}</span> },
              { key: "upd", header: "Actualizado", num: true, sort: (r) => r.ticker?.received_at, render: (r) => r.ticker ? <span className="num dim" title={`fuente ${r.ticker.source}, hora del exchange ${time(r.ticker.ts)}`}>{age((Date.now() - r.ticker.received_at) / 1000)} · {r.ticker.source}</span> : <Unavailable /> },
            ]} />
        )}
      </Panel>
      <div className="dim" style={{ fontSize: 11.5 }}>
        Los indicadores se calculan sobre velas cerradas de {scan.data?.[0]?.analysis.timeframe ?? ""} del proveedor activo. Los precios se actualizan en vivo desde el flujo del proveedor; «n/d» significa que el dato no está disponible: nunca se estima.
      </div>
    </div>
  );
}

function RsiCell({ v }: { v: number | null | undefined }) {
  if (v == null) return <Unavailable />;
  const cls = v >= 70 ? "down" : v <= 30 ? "up" : "";
  return (
    <span style={{ display: "inline-flex", alignItems: "center", gap: 6 }}>
      <span className="bar-track" style={{ width: 44 }} aria-hidden><span className="bar-fill" style={{ display: "block", width: `${v}%`, background: v >= 70 ? "var(--down)" : v <= 30 ? "var(--up)" : "var(--accent-2)" }} /></span>
      <span className={`num ${cls}`}>{num(v, 1)}</span>
    </span>
  );
}
