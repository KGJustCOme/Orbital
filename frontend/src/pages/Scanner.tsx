import { useMemo, useState } from "react";
import { api, type ScannerRow } from "../lib/api";
import { age, compact, label, num, pct, price, time, tone } from "../lib/format";
import { useFetch, useLive } from "../lib/store";
import { Badge, Banner, DataTable, Empty, LivePrice, Panel, Skeleton, Unavailable } from "../components/ui";

const TREND_KIND: Record<string, string> = { UPTREND: "buy", WEAK_UPTREND: "buy", DOWNTREND: "sell", WEAK_DOWNTREND: "sell", RANGE: "", UNKNOWN: "" };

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
      {scan.error && <Banner kind="critical">{scan.error}</Banner>}
      <Panel title="Monitored assets" flush actions={
        <div className="toolbar">
          <input className="input" placeholder="Filter symbol…" value={filter} onChange={(e) => setFilter(e.target.value)} aria-label="Filter symbol" style={{ width: 160 }} />
          <select className="input" value={trend} onChange={(e) => setTrend(e.target.value)} aria-label="Trend filter">
            <option value="ALL">All trends</option><option value="UPTREND">Uptrends</option><option value="DOWNTREND">Downtrends</option><option value="RANGE">Range</option>
          </select>
        </div>}>
        {!scan.data ? <Skeleton rows={7} /> : (
          <DataTable rows={rows} rowKey={(r) => r.symbol} initialSort={{ key: "qv", dir: -1 }}
            empty={<Empty>No assets match the filter.</Empty>}
            columns={[
              { key: "sym", header: "Asset", sort: (r) => r.symbol, render: (r) => <div><b>{r.symbol}</b>{r.blocked && <div><Badge kind="warning" title={r.blocked}>! entries blocked</Badge></div>}{r.unavailable && <div className="dim" style={{ fontSize: 11 }}>{r.unavailable}</div>}</div> },
              { key: "price", header: "Price", num: true, sort: (r) => r.ticker?.price, render: (r) => r.ticker ? <LivePrice value={r.ticker.price} prev={prevPrices[r.symbol]} text={price(r.ticker.price)} /> : <Unavailable reason={r.unavailable} /> },
              { key: "chg", header: "24h %", num: true, sort: (r) => r.ticker?.change_pct, render: (r) => <span className={`num ${tone(r.ticker?.change_pct)}`}>{pct(r.ticker?.change_pct)}</span> },
              { key: "rng", header: "24h range", num: true, render: (r) => r.ticker?.low_24h != null ? <span className="num dim">{price(r.ticker.low_24h)} – {price(r.ticker.high_24h)}</span> : <Unavailable /> },
              { key: "qv", header: "24h vol (USDT)", num: true, sort: (r) => r.ticker?.quote_volume, render: (r) => <span className="num">{compact(r.ticker?.quote_volume)}</span> },
              { key: "vr", header: "Rel. vol", num: true, title: "Last bar volume vs 20-bar average", sort: (r) => a(r).volume_ratio, render: (r) => <span className="num">{num(a(r).volume_ratio, 2)}×</span> },
              { key: "vol", header: "Volatility", num: true, title: "ATR as % of price (per bar)", sort: (r) => a(r).atr_pct, render: (r) => <span className="num">{pct(a(r).atr_pct, 2, false)}</span> },
              { key: "trend", header: "Trend", sort: (r) => a(r).trend?.state, render: (r) => a(r).available ? <Badge kind={TREND_KIND[a(r).trend?.state ?? ""] ?? ""} title={a(r).trend?.reason}>{label(a(r).trend?.state)}</Badge> : <Unavailable reason={a(r).reason} /> },
              { key: "adx", header: "ADX", num: true, sort: (r) => a(r).adx, render: (r) => <span className="num">{num(a(r).adx, 1)}</span> },
              { key: "rsi", header: "RSI", num: true, sort: (r) => a(r).rsi, render: (r) => <RsiCell v={a(r).rsi} /> },
              { key: "macd", header: "MACD hist", num: true, sort: (r) => a(r).macd_hist, render: (r) => <span className={`num ${tone(a(r).macd_hist)}`}>{a(r).macd_hist == null ? "—" : a(r).macd_hist!.toPrecision(3)}</span> },
              { key: "bb", header: "%B", num: true, title: "Position within Bollinger Bands (0 = lower, 1 = upper)", sort: (r) => a(r).bb_percent_b, render: (r) => <span className="num">{num(a(r).bb_percent_b, 2)}</span> },
              { key: "sr", header: "Support / Resist.", num: true, render: (r) => <span className="num dim">{price(a(r).support)} / {price(a(r).resistance)}</span> },
              { key: "upd", header: "Updated", num: true, sort: (r) => r.ticker?.received_at, render: (r) => r.ticker ? <span className="num dim" title={`source ${r.ticker.source}, exchange time ${time(r.ticker.ts)}`}>{age((Date.now() - r.ticker.received_at) / 1000)} · {r.ticker.source}</span> : <Unavailable /> },
            ]} />
        )}
      </Panel>
      <div className="dim" style={{ fontSize: 11.5 }}>
        Indicators are computed on closed {scan.data?.[0]?.analysis.timeframe ?? ""} candles from the active provider. Prices update live from the provider's stream; “n/a” means the value is unavailable, never estimated.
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
      <span className={`num ${cls}`}>{v.toFixed(1)}</span>
    </span>
  );
}
