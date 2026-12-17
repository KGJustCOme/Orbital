import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import PriceChart, { type ChartMarker } from "../charts/PriceChart";
import { api } from "../lib/api";
import { age, pct, price, serverText, signedUsd, strategyName, time, tone, usd, qty } from "../lib/format";
import { useFetch, useLive } from "../lib/store";
import { Badge, Banner, DataTable, Dot, Empty, LevelBadge, LivePrice, LoadState, Panel, Seg, SignalBadge, Skeleton, Stat, StatusBadge, Unavailable } from "../components/ui";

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
      {conn !== "open" && <Banner kind="critical">Se ha perdido la conexión con el backend. Los valores en vivo no se actualizan; reconectando automáticamente…</Banner>}
      {status?.risk.trading_paused && <Banner kind="critical"><b>Operativa simulada en pausa:</b> {status.risk.manual_pause ? `pausa manual (${status.risk.manual_pause.reason})` : ""}{status.risk.manual_pause && status.risk.automatic_pause ? " · " : ""}{status.risk.automatic_pause ? "pausa automática del motor de riesgo" : ""}. <Link to="/risk">Revisar en Riesgo →</Link></Banner>}
      {st === "error" && <Banner kind="critical">ORBITAL CORE no ha podido arrancar: {status?.state_reason}. Reintentando automáticamente.</Banner>}

      <div className="grid g-4">
        <Stat label={<><Dot state={st === "running" ? "ok" : st === "paused" || st === "starting" ? "warn" : "bad"} live={st === "running"} />ORBITAL CORE</>}
          value={({ running: "EN MARCHA", paused: "EN PAUSA", starting: "INICIANDO", stopping: "DETENIENDO", stopped: "DETENIDO", error: "ERROR" } as Record<string, string>)[st ?? ""] ?? "—"} sub={status ? `${status.strategies_active.length} estrategias · ${status.counters.candles ?? 0} velas procesadas` : "—"} />
        <Stat label={<><Dot state={!m?.connected ? "bad" : m.mode === "websocket" ? "ok" : "warn"} />Datos de mercado</>}
          value={m?.connected ? (m.mode === "websocket" ? "EN VIVO" : "SONDEO") : "SIN CONEXIÓN"}
          sub={m?.connected ? `${m.active_provider} · ${m.fresh_symbols?.length ?? 0}/${m.monitored?.length ?? 0} al día · ${m.primary_timeframe}` : "ningún proveedor accesible"} />
        <Stat label="Valor simulado de la cartera (USDT)" value={account ? usd(account.equity) : "—"}
          sub={account ? <>efectivo {usd(account.cash)} · saldo inicial {usd(account.initial_balance, 0)}{account.stale_positions ? <> · <span className="badge warning" title="Algunas posiciones abiertas aún no tienen precio en vivo y se valoran al precio de entrada">provisional</span></> : null}</> : "—"} />
        <Stat label="Beneficio/pérdida simulado" value={account ? signedUsd(account.total_pnl) : "—"} tone={tone(account?.total_pnl)}
          sub={account ? <span>{pct(account.total_return_pct)} · realizado {signedUsd(account.realized_pnl)} · no realizado <span className={tone(account.unrealized_pnl)}>{signedUsd(account.unrealized_pnl)}</span></span> : "—"} />
      </div>

      <div className="grid g-main">
        <Panel title={<>{symbol} <span className="dim" style={{ letterSpacing: 0 }}>· {tf}</span></>} flush
          actions={<div className="toolbar">
            <select className="input mono" value={symbol} onChange={(e) => setSymbol(e.target.value)} aria-label="Activo">
              {symbols.map((s) => <option key={s}>{s}</option>)}
            </select>
            <Seg options={TFS} value={tf} onChange={setTf} label="Temporalidad" />
          </div>}>
          {chart.error ? <Empty>{chart.error}</Empty> : chart.data ? (
            <>
              <PriceChart data={chart.data} height={470} markers={markers} />
              <div className="chart-legend" style={{ paddingBottom: 10 }}>
                <span><i style={{ background: "#338ced" }} />EMA 9</span><span><i style={{ background: "#e76624" }} />EMA 21</span>
                <span><i style={{ background: "#9887ef" }} />EMA 200</span><span className="dim">Paneles: precio · RSI(14) · MACD(12,26,9)</span>
                <span className="source-tag" style={{ marginLeft: "auto" }}>fuente {chart.data.source} · descargado {time(chart.data.fetched_at)}</span>
              </div>
            </>
          ) : <Skeleton rows={8} />}
        </Panel>

        <Panel title="Resumen de mercado" flush actions={<Link to="/scanner" className="btn sm ghost">Mercados →</Link>}>
          <DataTable compact rows={symbols.map((s) => ({ s, t: tickers[s] }))} rowKey={(r) => r.s} selected={symbol}
            onRowClick={(r) => setSymbol(r.s)}
            columns={[
              { key: "s", header: "Activo", render: (r) => <b>{r.s.replace("/USDT", "")}<span className="dim">/USDT</span></b>, sort: (r) => r.s },
              { key: "p", header: "Precio", num: true, render: (r) => r.t ? <LivePrice value={r.t.price} prev={prevPrices[r.s]} text={price(r.t.price)} /> : <Unavailable />, sort: (r) => r.t?.price },
              { key: "c", header: "24h", num: true, render: (r) => <span className={`num ${tone(r.t?.change_pct)}`}>{pct(r.t?.change_pct)}</span>, sort: (r) => r.t?.change_pct },
              { key: "a", header: "Antigüedad", num: true, title: "Tiempo desde la última actualización del proveedor", render: (r) => <span className="num dim">{r.t ? age((Date.now() - r.t.received_at) / 1000) : "—"}</span> },
            ]} />
        </Panel>
      </div>

      <div className="grid g-3">
        <Panel title="Señales recientes" flush actions={<Link to="/signals" className="btn sm ghost">Todas →</Link>}>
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
          ) : <Empty>Todavía no hay señales accionables. Las estrategias evalúan cada vela cerrada de {m?.primary_timeframe ?? ""}.</Empty>}
        </Panel>

        <Panel title={`Posiciones simuladas abiertas${positions.data ? ` · ${positions.data.length}` : ""}`} flush actions={<Link to="/paper" className="btn sm ghost">Cartera →</Link>}>
          {positions.data ? (
            <DataTable compact rows={positions.data} rowKey={(p) => p.id} maxHeight={330}
              empty={<Empty>No hay posiciones simuladas abiertas.</Empty>}
              columns={[
                { key: "s", header: "Activo", render: (p) => <><b>{p.symbol}</b><div className="dim" style={{ fontSize: 11 }}>{strategyName(p.strategy)}</div></> },
                { key: "q", header: "Cantidad", num: true, render: (p) => <span className="num">{qty(p.qty)}</span> },
                { key: "pnl", header: "No realizado", num: true, sort: (p) => p.unrealized_pnl, render: (p) => <span className={`num ${tone(p.unrealized_pnl)}`}>{signedUsd(p.unrealized_pnl)}<div style={{ fontSize: 11 }}>{pct(p.unrealized_pct)}</div></span> },
              ]} />
          ) : <LoadState error={positions.error} onRetry={positions.reload} />}
        </Panel>

        <Panel title="Actividad" flush actions={<Link to="/activity" className="btn sm ghost">Registro →</Link>}>
          {logs.length ? (
            <div className="feed" style={{ maxHeight: 330, overflowY: "auto" }}>
              {logs.slice(0, 18).map((l) => (
                <div className="feed-item" key={l.id}>
                  <span className="feed-time">{time(l.ts)}</span>
                  <div><LevelBadge level={l.level} /> <Badge>{l.category}</Badge> <span className="muted" title={l.message}>{serverText(l.message)}</span></div>
                </div>
              ))}
            </div>
          ) : <Empty>Todavía no hay actividad registrada.</Empty>}
        </Panel>
      </div>
    </div>
  );
}
