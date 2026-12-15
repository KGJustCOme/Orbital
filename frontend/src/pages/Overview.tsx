import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import PriceChart, { type ChartMarker } from "../charts/PriceChart";
import { api } from "../lib/api";
import { age, pct, price, signedUsd, strategyName, time, tone, usd, qty } from "../lib/format";
import { useFetch, useLive } from "../lib/store";
import { Badge, Banner, DataTable, Dot, Empty, LevelBadge, LivePrice, Panel, Seg, SignalBadge, Skeleton, Stat, StatusBadge, Unavailable } from "../components/ui";

const TFS = ["1m", "5m", "15m", "1h", "4h", "1d"] as const;

export default function Overview() {
  const { status, account, tickers, prevPrices, signals, logs, conn, version } = useLive();
  const symbols = status?.market.symbols ?? Object.keys(tickers);
  const [symbol, setSymbol] = useState<string>("BTC/USDT");
  const [tf, setTf] = useState<(typeof TFS)[number]>("5m");
  const chart = useFetch(() => api.candles(symbol, tf, 400), [symbol, tf, status?.state], 30_000);
  const positions = useFetch(() => api.positions(), [version.position, version.account], 10_000);
  const markers: ChartMarker[] = useMemo(() => signals.filter((s) => s.symbol === symbol && s.timeframe === tf && s.status === "executed")
    .map((s) => ({ t: s.ts - 1, side: s.classification.includes("BUY") ? "buy" : "sell", text: strategyName(s.strategy) })), [signals, symbol, tf]);

  const m = status?.market;
  const st = status?.state;
  return (
    <div className="page">
      {conn !== "open" && <Banner kind="critical">Backend connection lost. Live values are not being updated; reconnecting automatically…</Banner>}
      {status?.risk.trading_paused && <Banner kind="critical"><b>Simulated trading paused by the risk engine:</b> {status.risk.pause_reason}. <Link to="/risk">Review in Risk Engine →</Link></Banner>}
      {st === "error" && <Banner kind="critical">ORBITAL CORE failed to start: {status?.state_reason}. Retrying automatically.</Banner>}

      <div className="grid g-4">
        <Stat label={<><Dot state={st === "running" ? "ok" : st === "paused" || st === "starting" ? "warn" : "bad"} live={st === "running"} />ORBITAL CORE</>}
          value={(st ?? "—").toUpperCase()} sub={status ? `${status.strategies_active.length} strategies · ${status.counters.candles ?? 0} bars processed` : "—"} />
        <Stat label={<><Dot state={!m?.connected ? "bad" : m.mode === "websocket" ? "ok" : "warn"} />Market data</>}
          value={m?.connected ? (m.mode === "websocket" ? "LIVE" : "POLLING") : "OFFLINE"}
          sub={m?.connected ? `${m.active_provider} · ${m.fresh_symbols?.length ?? 0}/${m.monitored?.length ?? 0} fresh · ${m.primary_timeframe}` : "no provider reachable"} />
        <Stat label="Simulated equity (USDT)" value={account ? usd(account.equity) : "—"}
          sub={account ? <>cash {usd(account.cash)} · balance start {usd(account.initial_balance, 0)}</> : "—"} />
        <Stat label="Simulated P&L" value={account ? signedUsd(account.total_pnl) : "—"} tone={tone(account?.total_pnl)}
          sub={account ? <span>{pct(account.total_return_pct)} · realized {signedUsd(account.realized_pnl)} · unrealized <span className={tone(account.unrealized_pnl)}>{signedUsd(account.unrealized_pnl)}</span></span> : "—"} />
      </div>

      <div className="grid g-main">
        <Panel title={<>{symbol} <span className="dim" style={{ letterSpacing: 0 }}>· {tf}</span></>} flush
          actions={<div className="toolbar">
            <select className="input mono" value={symbol} onChange={(e) => setSymbol(e.target.value)} aria-label="Symbol">
              {symbols.map((s) => <option key={s}>{s}</option>)}
            </select>
            <Seg options={TFS} value={tf} onChange={setTf} label="Timeframe" />
          </div>}>
          {chart.error ? <Empty>{chart.error}</Empty> : chart.data ? (
            <>
              <PriceChart data={chart.data} height={470} markers={markers} />
              <div className="chart-legend" style={{ paddingBottom: 10 }}>
                <span><i style={{ background: "#338ced" }} />EMA 9</span><span><i style={{ background: "#e76624" }} />EMA 21</span>
                <span><i style={{ background: "#9887ef" }} />EMA 200</span><span className="dim">Panes: price · RSI(14) · MACD(12,26,9)</span>
                <span className="source-tag" style={{ marginLeft: "auto" }}>source {chart.data.source} · fetched {time(chart.data.fetched_at)}</span>
              </div>
            </>
          ) : <Skeleton rows={8} />}
        </Panel>

        <Panel title="Market overview" flush actions={<Link to="/scanner" className="btn sm ghost">Scanner →</Link>}>
          <DataTable compact rows={symbols.map((s) => ({ s, t: tickers[s] }))} rowKey={(r) => r.s} selected={symbol}
            onRowClick={(r) => setSymbol(r.s)}
            columns={[
              { key: "s", header: "Asset", render: (r) => <b>{r.s.replace("/USDT", "")}<span className="dim">/USDT</span></b>, sort: (r) => r.s },
              { key: "p", header: "Price", num: true, render: (r) => r.t ? <LivePrice value={r.t.price} prev={prevPrices[r.s]} text={price(r.t.price)} /> : <Unavailable />, sort: (r) => r.t?.price },
              { key: "c", header: "24h", num: true, render: (r) => <span className={`num ${tone(r.t?.change_pct)}`}>{pct(r.t?.change_pct)}</span>, sort: (r) => r.t?.change_pct },
              { key: "a", header: "Age", num: true, title: "Time since last update from the provider", render: (r) => <span className="num dim">{r.t ? age((Date.now() - r.t.received_at) / 1000) : "—"}</span> },
            ]} />
        </Panel>
      </div>

      <div className="grid g-3">
        <Panel title="Recent signals" flush actions={<Link to="/signals" className="btn sm ghost">All →</Link>}>
          {signals.length ? (
            <div className="feed" style={{ maxHeight: 330, overflowY: "auto" }}>
              {signals.slice(0, 14).map((s) => (
                <div className="feed-item" key={s.id}>
                  <span className="feed-time">{time(s.created_at ?? s.ts)}</span>
                  <div style={{ display: "flex", flexDirection: "column", gap: 3 }}>
                    <div style={{ display: "flex", gap: 6, alignItems: "center", flexWrap: "wrap" }}>
                      <SignalBadge c={s.classification} /><b>{s.symbol}</b><span className="dim">{strategyName(s.strategy)}</span>
                      <span className="mono dim" style={{ marginLeft: "auto" }}>{s.score.toFixed(0)}</span>
                    </div>
                    <div className="dim" style={{ display: "flex", gap: 6, alignItems: "center" }}><StatusBadge s={s.status} /><span style={{ overflow: "hidden", textOverflow: "ellipsis" }}>{s.explanation}</span></div>
                  </div>
                </div>
              ))}
            </div>
          ) : <Empty>No actionable signals yet. Strategies evaluate every closed {m?.primary_timeframe ?? ""} candle.</Empty>}
        </Panel>

        <Panel title={`Open simulated positions${positions.data ? ` · ${positions.data.length}` : ""}`} flush actions={<Link to="/paper" className="btn sm ghost">Paper →</Link>}>
          {positions.data ? (
            <DataTable compact rows={positions.data} rowKey={(p) => p.id} maxHeight={330}
              empty={<Empty>No open simulated positions.</Empty>}
              columns={[
                { key: "s", header: "Asset", render: (p) => <><b>{p.symbol}</b><div className="dim" style={{ fontSize: 11 }}>{strategyName(p.strategy)}</div></> },
                { key: "q", header: "Qty", num: true, render: (p) => <span className="num">{qty(p.qty)}</span> },
                { key: "pnl", header: "Unreal. P&L", num: true, sort: (p) => p.unrealized_pnl, render: (p) => <span className={`num ${tone(p.unrealized_pnl)}`}>{signedUsd(p.unrealized_pnl)}<div style={{ fontSize: 11 }}>{pct(p.unrealized_pct)}</div></span> },
              ]} />
          ) : <Skeleton />}
        </Panel>

        <Panel title="Activity" flush actions={<Link to="/activity" className="btn sm ghost">Log →</Link>}>
          {logs.length ? (
            <div className="feed" style={{ maxHeight: 330, overflowY: "auto" }}>
              {logs.slice(0, 18).map((l) => (
                <div className="feed-item" key={l.id}>
                  <span className="feed-time">{time(l.ts)}</span>
                  <div><LevelBadge level={l.level} /> <Badge>{l.category}</Badge> <span className="muted">{l.message}</span></div>
                </div>
              ))}
            </div>
          ) : <Empty>No activity recorded yet.</Empty>}
        </Panel>
      </div>
    </div>
  );
}
