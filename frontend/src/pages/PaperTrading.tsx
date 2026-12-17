import { useMemo, useState } from "react";
import TimeSeriesChart from "../charts/TimeSeriesChart";
import OrderTicket from "../components/OrderTicket";
import SellDialog from "../components/SellDialog";
import { api, type Position } from "../lib/api";
import { dateTime, exitReason, num, parseNum, pct, price, qty, serverText, signedUsd, strategyName, tone, usd } from "../lib/format";
import { useFetch, useLive } from "../lib/store";
import { Badge, Banner, Confirm, DataTable, Empty, LoadState, Panel, Stat } from "../components/ui";

export default function PaperTrading() {
  const { account, version, toast } = useLive();
  const positions = useFetch(() => api.positions(), [version.position, version.account], 5_000);
  const closed = useFetch(() => api.closed(1000), [version.position]);
  const trades = useFetch(() => api.trades(500), [version.position]);
  const orders = useFetch(() => api.orders(200), [version.position]);
  const hist = useFetch(() => api.portfolio(24 * 30), [version.portfolio]);
  const [tab, setTab] = useState<"open" | "closed" | "fills" | "orders">("open");
  const [reset, setReset] = useState(false);
  const [balance, setBalance] = useState("10000");
  const [selling, setSelling] = useState<Position | null>(null);
  // older fills loaded on demand (the endpoint pages with before_id; the first page refreshes live)
  const [olderFills, setOlderFills] = useState<NonNullable<typeof trades.data>>([]);
  const [moreFills, setMoreFills] = useState(true);
  const [loadingFills, setLoadingFills] = useState(false);
  const fills = useMemo(() => {
    const first = trades.data ?? [];
    const seen = new Set(first.map((t) => t.id));
    return [...first, ...olderFills.filter((t) => !seen.has(t.id))];
  }, [trades.data, olderFills]);
  const loadOlderFills = async () => {
    if (loadingFills || !fills.length) return;
    setLoadingFills(true);
    try {
      const r = await api.trades(500, Math.min(...fills.map((t) => t.id)));
      setOlderFills((o) => [...o, ...r]);
      setMoreFills(r.length === 500);
    } catch (e) { toast(`No se han podido cargar ejecuciones anteriores: ${serverText((e as Error).message)}`, "error"); }
    finally { setLoadingFills(false); }
  };
  const reloadAll = () => { positions.reload(); closed.reload(); trades.reload(); orders.reload(); hist.reload(); };

  const balanceNum = parseNum(balance);
  const balanceOk = balanceNum !== null && balanceNum > 0 && balanceNum <= 1e9;

  const st = closed.data?.stats;
  const equity = useMemo(() => [{ id: "eq", name: "Valor simulado", points: (hist.data?.snapshots ?? []).map((s) => ({ t: s.ts, v: s.equity })) }], [hist.data]);

  const doReset = async () => {
    if (!balanceOk || balanceNum === null) { toast("Introduce un saldo virtual positivo (máximo 1.000.000.000 USDT).", "error"); return; }
    setReset(false);
    try { await api.reset(balanceNum); toast("Cuenta simulada reiniciada"); setOlderFills([]); setMoreFills(true); reloadAll(); }
    catch (e) { toast(serverText((e as Error).message), "error"); }
  };

  return (
    <div className="page">
      <Banner kind="info">Todos los saldos, posiciones y ejecuciones de esta página son <b>simulados</b> con fondos virtuales. No hay ninguna cuenta de exchange conectada y nunca se envía una orden real.</Banner>
      {!!account?.stale_positions && <Banner kind="warning">{account.stale_positions === 1 ? "1 posición abierta se valora" : `${account.stale_positions} posiciones abiertas se valoran`} al precio de entrada porque aún no ha llegado ningún precio en vivo desde que se inició ORBITAL. El beneficio/pérdida no realizado y el valor de la cartera son provisionales hasta recibir datos de mercado.</Banner>}
      <div className="grid g-4">
        <Stat label="Efectivo disponible" value={account ? usd(account.cash) : "—"} sub={account ? `saldo inicial ${usd(account.initial_balance)} USDT` : ""} />
        <Stat label="Valor de la cartera" value={account ? usd(account.equity) : "—"} sub={account ? `posiciones ${usd(account.positions_value)} · exposición ${pct(account.exposure_pct, 1, false)}` : ""} />
        <Stat label="Beneficio/pérdida simulado" value={account ? signedUsd(account.total_pnl) : "—"} tone={tone(account?.total_pnl)}
          sub={account ? <>realizado <span className={tone(account.realized_pnl)}>{signedUsd(account.realized_pnl)}</span> · no realizado <span className={tone(account.unrealized_pnl)}>{signedUsd(account.unrealized_pnl)}</span></> : ""} />
        <Stat label="Comisiones pagadas (simuladas)" value={account ? usd(account.fees_paid) : "—"} sub={account ? `caída ${pct(account.drawdown_pct, 2, false)} desde el máximo ${usd(account.peak_equity)}` : ""} />
      </div>

      <div className="grid g-main">
        <Panel title="Historial de la cartera" flush>
          <TimeSeriesChart series={equity} kind="baseline" baseline={hist.data?.initial_balance ?? 0} height={280} format={(v) => usd(v)} gapMs={5 * 60_000}
            emptyText="Las instantáneas de la cartera se guardan cada minuto mientras ORBITAL CORE está en marcha." />
        </Panel>
        <Panel title="Estadísticas de rendimiento">
          {!st ? <LoadState error={closed.error} onRetry={closed.reload} /> : (
            <dl className="kv">
              <dt>Operaciones cerradas</dt><dd>{st.trades}</dd>
              <dt>Ganadoras / perdedoras</dt><dd>{st.wins} / {st.losses}</dd>
              <dt title="Posiciones cerradas con beneficio ÷ posiciones cerradas (las abiertas no cuentan; cada venta parcial cuenta como una operación cerrada)">Tasa de acierto (cerradas)</dt><dd>{pct(st.win_rate, 1, false)}</dd>
              <dt>Rentabilidad media / operación</dt><dd className={tone(st.avg_return_pct)}>{pct(st.avg_return_pct)}</dd>
              <dt>Ganancia / pérdida media</dt><dd>{usd(st.avg_win)} / {usd(st.avg_loss)}</dd>
              <dt>Beneficio / riesgo (ganancia media ÷ pérdida media)</dt><dd>{num(st.reward_risk, 2)}</dd>
              <dt>Múltiplo R medio</dt><dd className={tone(st.avg_r)}>{num(st.avg_r, 2)}</dd>
              <dt>Factor de beneficio</dt><dd>{typeof st.profit_factor === "number" ? num(st.profit_factor, 2) : st.profit_factor === "inf" ? "∞" : "—"}</dd>
              <dt>Esperanza / operación</dt><dd className={tone(st.expectancy)}>{signedUsd(st.expectancy)}</dd>
              <dt>Máx. pérdidas consecutivas</dt><dd>{st.max_consecutive_losses}</dd>
              <dt>Caída máxima (cuenta actual)</dt><dd>{pct(account?.drawdown_pct, 2, false)}</dd>
            </dl>
          )}
          <div className="toolbar" style={{ marginTop: 16 }}>
            <button className="btn danger sm" onClick={() => setReset(true)}>Reiniciar cuenta simulada…</button>
          </div>
        </Panel>
      </div>

      <Panel title="Orden manual simulada">
        <OrderTicket onDone={reloadAll} />
      </Panel>

      <section className="panel">
        <div className="tabs" role="tablist">
          {([["open", `Posiciones abiertas${positions.data ? ` · ${positions.data.length}` : ""}`], ["closed", `Posiciones cerradas${closed.data ? ` · ${closed.data.total ?? st?.trades}` : ""}`], ["fills", "Ejecuciones simuladas"], ["orders", `Órdenes manuales${orders.data ? ` · ${orders.data.length}` : ""}`]] as const).map(([k, l]) => (
            <button key={k} role="tab" aria-selected={tab === k} className={tab === k ? "on" : ""} onClick={() => setTab(k)}>{l}</button>))}
        </div>
        {tab === "open" && (!positions.data ? <LoadState error={positions.error} onRetry={positions.reload} /> : (
          <DataTable rows={positions.data} rowKey={(p) => p.id} empty={<Empty>No hay posiciones simuladas abiertas.</Empty>}
            columns={[
              { key: "id", header: "#", render: (p) => <span className="num dim">{p.id}</span> },
              { key: "s", header: "Activo", sort: (p) => p.symbol, render: (p) => <b>{p.symbol}</b> },
              { key: "st", header: "Estrategia", sort: (p) => p.strategy, render: (p) => strategyName(p.strategy) },
              { key: "t", header: "Apertura", sort: (p) => p.entry_time, render: (p) => <span className="num dim">{dateTime(p.entry_time)}</span> },
              { key: "q", header: "Cantidad", num: true, render: (p) => <span className="num">{qty(p.qty)}</span> },
              { key: "e", header: "Entrada", num: true, render: (p) => <span className="num">{price(p.entry_price)}</span> },
              { key: "l", header: "Último", num: true, render: (p) => p.price_stale
                ? <span className="num dim" title="Sin precio en vivo desde el arranque: valorada al precio de entrada">{price(p.last_price)} <Badge kind="warning">sin precio en vivo</Badge></span>
                : <span className="num">{price(p.last_price)}</span> },
              { key: "sl", header: "Stop", num: true, render: (p) => <span className="num down">{price(p.stop_price)}</span> },
              { key: "tp", header: "Objetivo", num: true, render: (p) => <span className="num up">{price(p.take_profit)}</span> },
              { key: "v", header: "Valor", num: true, sort: (p) => p.market_value, render: (p) => <span className="num">{usd(p.market_value)}</span> },
              { key: "u", header: "No realizado", num: true, sort: (p) => p.unrealized_pnl, render: (p) => <span className={`num ${tone(p.unrealized_pnl)}`}>{signedUsd(p.unrealized_pnl)} ({pct(p.unrealized_pct)})</span> },
              { key: "r", header: "Riesgo", num: true, title: "Pérdida si salta el stop (sin la comisión de salida); el valor completo si no hay stop", render: (p) => <span className="num dim">{usd(p.risk_amount)}</span> },
              { key: "act", header: "", render: (p) => <button className="btn sm ghost" onClick={() => setSelling(p)} aria-label={`Vender posición simulada ${p.id}`}>Vender…</button> },
            ]} />))}
        {tab === "closed" && (!closed.data ? <LoadState error={closed.error} onRetry={closed.reload} /> : (
          <DataTable rows={closed.data.positions} rowKey={(p) => p.id} maxHeight={520} initialSort={{ key: "x", dir: -1 }} empty={<Empty>Todavía no hay posiciones simuladas cerradas.</Empty>}
            columns={[
              { key: "id", header: "#", render: (p) => <span className="num dim">{p.id}{p.partial_of ? <span title={`Venta parcial de la posición #${p.partial_of}`}> ← #{p.partial_of}</span> : null}</span> },
              { key: "s", header: "Activo", sort: (p) => p.symbol, render: (p) => <b>{p.symbol}</b> },
              { key: "st", header: "Estrategia", sort: (p) => p.strategy, render: (p) => strategyName(p.strategy) },
              { key: "o", header: "Apertura", sort: (p) => p.entry_time, render: (p) => <span className="num dim">{dateTime(p.entry_time)}</span> },
              { key: "x", header: "Cierre", sort: (p) => p.exit_time, render: (p) => <span className="num dim">{dateTime(p.exit_time)}</span> },
              { key: "q", header: "Cantidad", num: true, render: (p) => <span className="num">{qty(p.qty)}</span> },
              { key: "e", header: "Entrada → salida", num: true, render: (p) => <span className="num">{price(p.entry_price)} → {price(p.exit_price)}</span> },
              { key: "why", header: "Motivo de salida", render: (p) => <Badge kind={p.exit_reason === "take-profit" ? "good" : p.exit_reason === "stop-loss" ? "critical" : ""}>{exitReason(p.exit_reason)}</Badge> },
              { key: "f", header: "Comisiones", num: true, render: (p) => <span className="num dim">{usd((p.entry_fee ?? 0) + (p.exit_fee ?? 0))}</span> },
              { key: "pnl", header: "Resultado", num: true, sort: (p) => p.realized_pnl, render: (p) => <span className={`num ${tone(p.realized_pnl)}`}>{signedUsd(p.realized_pnl)}</span> },
              { key: "ret", header: "Rentabilidad", num: true, sort: (p) => p.return_pct, render: (p) => <span className={`num ${tone(p.return_pct)}`}>{pct(p.return_pct)}</span> },
              { key: "rm", header: "R", num: true, sort: (p) => p.r_multiple, render: (p) => <span className={`num ${tone(p.r_multiple)}`}>{num(p.r_multiple, 2)}</span> },
            ]} />))}
        {tab === "fills" && (!trades.data ? <LoadState error={trades.error} onRetry={trades.reload} /> : (<>
          <DataTable rows={fills} rowKey={(t) => t.id} maxHeight={520} empty={<Empty>Todavía no hay ejecuciones simuladas.</Empty>}
            columns={[
              { key: "t", header: "Hora", render: (t) => <span className="num dim">{dateTime(t.ts)}</span> },
              { key: "side", header: "Lado", render: (t) => <Badge kind={t.side === "BUY" ? "buy" : "sell"}>{t.side === "BUY" ? "Compra sim." : "Venta sim."}</Badge> },
              { key: "s", header: "Activo", render: (t) => <b>{t.symbol}</b> },
              { key: "st", header: "Estrategia", render: (t) => strategyName(t.strategy) },
              { key: "q", header: "Cantidad", num: true, render: (t) => <span className="num">{qty(t.qty)}</span> },
              { key: "ref", header: "Referencia", num: true, title: "Precio de mercado usado como referencia", render: (t) => <span className="num dim">{price(t.ref_price)}</span> },
              { key: "fill", header: "Ejecución", num: true, render: (t) => <span className="num">{price(t.fill_price)}</span> },
              { key: "v", header: "Importe", num: true, render: (t) => <span className="num">{usd(t.value)}</span> },
              { key: "fee", header: "Comisión", num: true, render: (t) => <span className="num dim">{usd(t.fee, 4)}</span> },
              { key: "sl", header: "Coste de deslizamiento", num: true, render: (t) => <span className="num dim">{usd(t.slippage_cost, 4)}</span> },
              { key: "r", header: "Motivo", render: (t) => <span className="muted">{exitReason(t.reason)}</span> },
            ]} />
          {trades.data.length >= 500 && moreFills && (
            <div style={{ padding: 12, textAlign: "center" }}>
              <button className="btn sm" onClick={loadOlderFills} disabled={loadingFills}>{loadingFills ? "Cargando…" : `Cargar ejecuciones anteriores (${fills.length} mostradas)`}</button>
            </div>)}
        </>))}
        {tab === "orders" && (!orders.data ? <LoadState error={orders.error} onRetry={orders.reload} /> : (
          <DataTable rows={orders.data} rowKey={(o) => o.id} maxHeight={520} empty={<Empty>Todavía no hay órdenes manuales simuladas.</Empty>}
            columns={[
              { key: "t", header: "Hora", sort: (o) => o.created_at, render: (o) => <span className="num dim">{dateTime(o.created_at)}</span> },
              { key: "side", header: "Lado", render: (o) => <Badge kind={o.side === "BUY" ? "buy" : "sell"}>{o.side === "BUY" ? "Compra sim." : "Venta sim."}</Badge> },
              { key: "s", header: "Activo", sort: (o) => o.symbol, render: (o) => <b>{o.symbol}</b> },
              { key: "n", header: "Importe / venta", num: true, render: (o) => <span className="num">{sellSize(o)}</span> },
              { key: "p", header: "Precio ref.", num: true, render: (o) => <span className="num dim">{price(o.ref_price)}</span> },
              { key: "pos", header: "Posición", render: (o) => <span className="num dim">{o.position_id ? `#${o.position_id}` : "—"}</span> },
              { key: "st", header: "Resultado", sort: (o) => o.status, render: (o) => <Badge kind={o.status === "filled" ? "good" : "critical"}>{o.status === "filled" ? "ejecutada" : "rechazada"}</Badge> },
              { key: "why", header: "Motivo", render: (o) => <span className="muted" title={o.reason}>{serverText(o.reason)}</span> },
            ]} />))}
      </section>

      {selling && <SellDialog position={selling} onClose={() => setSelling(null)} onDone={reloadAll} />}

      {reset && (
        <Confirm title="¿Reiniciar la cuenta simulada?" danger confirmLabel="Reiniciar cuenta" onClose={() => setReset(false)} onConfirm={doReset}
          body="Las posiciones simuladas abiertas se cierran a su último precio y se crea un saldo virtual nuevo. El historial se conserva en la base de datos. Una pausa manual de riesgo se mantiene.">
          <div className="field"><label htmlFor="bal">Nuevo saldo virtual (USDT)</label>
            <input id="bal" className="input mono" inputMode="decimal" value={balance} onChange={(e) => setBalance(e.target.value)} aria-invalid={!balanceOk} />
            {!balanceOk && <small className="field-error">Introduce un importe positivo.</small>}</div>
        </Confirm>
      )}
    </div>
  );
}

function sellSize(o: { side: string; notional: number | null; request: Record<string, unknown> }): string {
  if (o.notional != null) return usd(o.notional);
  if (typeof o.request?.percent === "number") return pct(o.request.percent, 2, false);
  if (typeof o.request?.qty === "number") return qty(o.request.qty);
  return o.side === "SELL" ? "todo" : "—";
}
