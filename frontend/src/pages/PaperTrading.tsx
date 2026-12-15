import { useMemo, useState } from "react";
import TimeSeriesChart from "../charts/TimeSeriesChart";
import { api } from "../lib/api";
import { dateTime, num, pct, price, qty, signedUsd, strategyName, tone, usd } from "../lib/format";
import { useFetch, useLive } from "../lib/store";
import { Badge, Banner, Confirm, DataTable, Empty, Panel, Skeleton, Stat } from "../components/ui";

export default function PaperTrading() {
  const { account, version, toast } = useLive();
  const positions = useFetch(() => api.positions(), [version.position, version.account], 5_000);
  const closed = useFetch(() => api.closed(1000), [version.position]);
  const trades = useFetch(() => api.trades(500), [version.position]);
  const hist = useFetch(() => api.portfolio(24 * 30), [version.portfolio]);
  const [tab, setTab] = useState<"open" | "closed" | "fills">("open");
  const [reset, setReset] = useState(false);
  const [balance, setBalance] = useState("10000");
  const st = closed.data?.stats;
  const equity = useMemo(() => [{ id: "eq", name: "Simulated equity", points: (hist.data?.snapshots ?? []).map((s) => ({ t: s.ts, v: s.equity })) }], [hist.data]);

  const doReset = async () => {
    setReset(false);
    try { await api.reset(Number(balance) || undefined); toast("Simulated account reset"); positions.reload(); closed.reload(); trades.reload(); hist.reload(); }
    catch (e) { toast((e as Error).message, "error"); }
  };

  return (
    <div className="page">
      <Banner kind="info">All balances, positions and fills on this page are <b>simulated</b> with virtual funds. No exchange account is connected and no real order is ever sent.</Banner>
      <div className="grid g-4">
        <Stat label="Virtual balance (cash)" value={account ? usd(account.cash) : "—"} sub={account ? `started with ${usd(account.initial_balance)} USDT` : ""} />
        <Stat label="Portfolio valuation" value={account ? usd(account.equity) : "—"} sub={account ? `positions ${usd(account.positions_value)} · exposure ${pct(account.exposure_pct, 1, false)}` : ""} />
        <Stat label="Simulated P&L" value={account ? signedUsd(account.total_pnl) : "—"} tone={tone(account?.total_pnl)}
          sub={account ? <>realized <span className={tone(account.realized_pnl)}>{signedUsd(account.realized_pnl)}</span> · unrealized <span className={tone(account.unrealized_pnl)}>{signedUsd(account.unrealized_pnl)}</span></> : ""} />
        <Stat label="Fees paid (simulated)" value={account ? usd(account.fees_paid) : "—"} sub={account ? `drawdown ${pct(account.drawdown_pct, 2, false)} from peak ${usd(account.peak_equity)}` : ""} />
      </div>

      <div className="grid g-main">
        <Panel title="Portfolio history" flush>
          <TimeSeriesChart series={equity} kind="baseline" baseline={hist.data?.initial_balance ?? 0} height={280} format={(v) => usd(v)}
            emptyText="Portfolio snapshots are recorded every minute while ORBITAL CORE runs." />
        </Panel>
        <Panel title="Performance statistics">
          {!st ? <Skeleton /> : (
            <dl className="kv">
              <dt>Closed trades</dt><dd>{st.trades}</dd>
              <dt>Wins / losses</dt><dd>{st.wins} / {st.losses}</dd>
              <dt>Win rate</dt><dd>{pct(st.win_rate, 1, false)}</dd>
              <dt>Average return / trade</dt><dd className={tone(st.avg_return_pct)}>{pct(st.avg_return_pct)}</dd>
              <dt>Average win / loss</dt><dd>{usd(st.avg_win)} / {usd(st.avg_loss)}</dd>
              <dt>Reward / risk (avg win ÷ avg loss)</dt><dd>{num(st.reward_risk, 2)}</dd>
              <dt>Average R multiple</dt><dd className={tone(st.avg_r)}>{num(st.avg_r, 2)}</dd>
              <dt>Profit factor</dt><dd>{typeof st.profit_factor === "number" ? st.profit_factor.toFixed(2) : st.profit_factor === "inf" ? "∞" : "—"}</dd>
              <dt>Expectancy / trade</dt><dd className={tone(st.expectancy)}>{signedUsd(st.expectancy)}</dd>
              <dt>Max consecutive losses</dt><dd>{st.max_consecutive_losses}</dd>
              <dt>Max drawdown (current account)</dt><dd>{pct(account?.drawdown_pct, 2, false)}</dd>
            </dl>
          )}
          <div className="toolbar" style={{ marginTop: 16 }}>
            <button className="btn danger sm" onClick={() => setReset(true)}>Reset simulated account…</button>
          </div>
        </Panel>
      </div>

      <section className="panel">
        <div className="tabs" role="tablist">
          {([["open", `Open positions${positions.data ? ` · ${positions.data.length}` : ""}`], ["closed", `Closed positions${st ? ` · ${st.trades}` : ""}`], ["fills", "Simulated fills"]] as const).map(([k, l]) => (
            <button key={k} role="tab" aria-selected={tab === k} className={tab === k ? "on" : ""} onClick={() => setTab(k)}>{l}</button>))}
        </div>
        {tab === "open" && (!positions.data ? <Skeleton /> : (
          <DataTable rows={positions.data} rowKey={(p) => p.id} empty={<Empty>No open simulated positions.</Empty>}
            columns={[
              { key: "id", header: "#", render: (p) => <span className="num dim">{p.id}</span> },
              { key: "s", header: "Asset", sort: (p) => p.symbol, render: (p) => <b>{p.symbol}</b> },
              { key: "st", header: "Strategy", sort: (p) => p.strategy, render: (p) => strategyName(p.strategy) },
              { key: "t", header: "Opened", sort: (p) => p.entry_time, render: (p) => <span className="num dim">{dateTime(p.entry_time)}</span> },
              { key: "q", header: "Qty", num: true, render: (p) => <span className="num">{qty(p.qty)}</span> },
              { key: "e", header: "Entry", num: true, render: (p) => <span className="num">{price(p.entry_price)}</span> },
              { key: "l", header: "Last", num: true, render: (p) => <span className="num">{price(p.last_price)}</span> },
              { key: "sl", header: "Stop", num: true, render: (p) => <span className="num down">{price(p.stop_price)}</span> },
              { key: "tp", header: "Target", num: true, render: (p) => <span className="num up">{price(p.take_profit)}</span> },
              { key: "v", header: "Value", num: true, sort: (p) => p.market_value, render: (p) => <span className="num">{usd(p.market_value)}</span> },
              { key: "u", header: "Unrealized", num: true, sort: (p) => p.unrealized_pnl, render: (p) => <span className={`num ${tone(p.unrealized_pnl)}`}>{signedUsd(p.unrealized_pnl)} ({pct(p.unrealized_pct)})</span> },
              { key: "r", header: "Risk", num: true, title: "Loss if the stop is hit (excluding exit fee)", render: (p) => <span className="num dim">{usd(p.risk_amount)}</span> },
            ]} />))}
        {tab === "closed" && (!closed.data ? <Skeleton /> : (
          <DataTable rows={closed.data.positions} rowKey={(p) => p.id} maxHeight={520} initialSort={{ key: "x", dir: -1 }} empty={<Empty>No closed simulated positions yet.</Empty>}
            columns={[
              { key: "id", header: "#", render: (p) => <span className="num dim">{p.id}</span> },
              { key: "s", header: "Asset", sort: (p) => p.symbol, render: (p) => <b>{p.symbol}</b> },
              { key: "st", header: "Strategy", sort: (p) => p.strategy, render: (p) => strategyName(p.strategy) },
              { key: "o", header: "Opened", sort: (p) => p.entry_time, render: (p) => <span className="num dim">{dateTime(p.entry_time)}</span> },
              { key: "x", header: "Closed", sort: (p) => p.exit_time, render: (p) => <span className="num dim">{dateTime(p.exit_time)}</span> },
              { key: "e", header: "Entry → exit", num: true, render: (p) => <span className="num">{price(p.entry_price)} → {price(p.exit_price)}</span> },
              { key: "why", header: "Exit reason", render: (p) => <Badge kind={p.exit_reason === "take-profit" ? "good" : p.exit_reason === "stop-loss" ? "critical" : ""}>{p.exit_reason}</Badge> },
              { key: "f", header: "Fees", num: true, render: (p) => <span className="num dim">{usd((p.entry_fee ?? 0) + (p.exit_fee ?? 0))}</span> },
              { key: "pnl", header: "P&L", num: true, sort: (p) => p.realized_pnl, render: (p) => <span className={`num ${tone(p.realized_pnl)}`}>{signedUsd(p.realized_pnl)}</span> },
              { key: "ret", header: "Return", num: true, sort: (p) => p.return_pct, render: (p) => <span className={`num ${tone(p.return_pct)}`}>{pct(p.return_pct)}</span> },
              { key: "rm", header: "R", num: true, sort: (p) => p.r_multiple, render: (p) => <span className={`num ${tone(p.r_multiple)}`}>{num(p.r_multiple, 2)}</span> },
            ]} />))}
        {tab === "fills" && (!trades.data ? <Skeleton /> : (
          <DataTable rows={trades.data} rowKey={(t) => t.id} maxHeight={520} empty={<Empty>No simulated fills yet.</Empty>}
            columns={[
              { key: "t", header: "Time", render: (t) => <span className="num dim">{dateTime(t.ts)}</span> },
              { key: "side", header: "Side", render: (t) => <Badge kind={t.side === "BUY" ? "buy" : "sell"}>SIM {t.side}</Badge> },
              { key: "s", header: "Asset", render: (t) => <b>{t.symbol}</b> },
              { key: "st", header: "Strategy", render: (t) => strategyName(t.strategy) },
              { key: "q", header: "Qty", num: true, render: (t) => <span className="num">{qty(t.qty)}</span> },
              { key: "ref", header: "Reference", num: true, title: "Market price used as reference", render: (t) => <span className="num dim">{price(t.ref_price)}</span> },
              { key: "fill", header: "Fill", num: true, render: (t) => <span className="num">{price(t.fill_price)}</span> },
              { key: "v", header: "Notional", num: true, render: (t) => <span className="num">{usd(t.value)}</span> },
              { key: "fee", header: "Fee", num: true, render: (t) => <span className="num dim">{usd(t.fee, 4)}</span> },
              { key: "sl", header: "Slippage cost", num: true, render: (t) => <span className="num dim">{usd(t.slippage_cost, 4)}</span> },
              { key: "r", header: "Reason", render: (t) => <span className="muted">{t.reason}</span> },
            ]} />))}
      </section>

      {reset && (
        <Confirm title="Reset simulated account?" danger confirmLabel="Reset account" onClose={() => setReset(false)} onConfirm={doReset}
          body="Open simulated positions are closed at their last price and a fresh virtual balance is created. History stays in the database.">
          <div className="field"><label htmlFor="bal">New virtual balance (USDT)</label>
            <input id="bal" className="input mono" type="number" min={1} value={balance} onChange={(e) => setBalance(e.target.value)} /></div>
        </Confirm>
      )}
    </div>
  );
}
