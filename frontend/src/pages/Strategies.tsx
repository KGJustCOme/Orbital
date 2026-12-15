import { useEffect, useState } from "react";
import TimeSeriesChart from "../charts/TimeSeriesChart";
import { api, type Backtest, type BacktestSegment, type StrategyInfo, type TradeStats } from "../lib/api";
import { dateTime, num, pct, signedUsd, strategyName, time, tone, usd } from "../lib/format";
import { useFetch, useLive } from "../lib/store";
import { Badge, Banner, DataTable, Empty, Icon, Panel, SignalBadge, Skeleton, Toggle } from "../components/ui";

const pf = (s: TradeStats) => (typeof s.profit_factor === "number" ? s.profit_factor.toFixed(2) : s.profit_factor === "inf" ? "∞" : "—");

export default function Strategies() {
  const { version, toast, status } = useLive();
  const list = useFetch(() => api.strategies(), [version.signal, version.position], 20_000);
  const [sel, setSel] = useState<string | null>(null);
  const cur = list.data?.find((s) => s.id === sel) ?? list.data?.[0];

  const update = async (id: string, body: Parameters<typeof api.updateStrategy>[1]) => {
    try { list.setData(await api.updateStrategy(id, body)); toast(`${strategyName(id)} updated`); }
    catch (e) { toast((e as Error).message, "error"); }
  };

  if (!list.data) return <div className="page">{list.error ? <Banner kind="critical">{list.error}</Banner> : <Skeleton rows={8} />}</div>;
  return (
    <div className="page">
      <Panel title="Strategy comparison · live simulated results" flush>
        <DataTable rows={list.data} rowKey={(s) => s.id} selected={cur?.id} onRowClick={(s) => setSel(s.id)}
          columns={[
            { key: "n", header: "Strategy", sort: (s) => s.name, render: (s) => <b>{s.name}</b> },
            { key: "st", header: "Status", render: (s) => <span className="toolbar">{s.enabled ? <Badge kind="good">✓ enabled</Badge> : <Badge>off</Badge>}
              {s.enabled && !s.trade && <Badge kind="info">observe only</Badge>}{s.disabled_by_risk && <Badge kind="warning" title={s.disabled_by_risk}>! risk-disabled</Badge>}</span> },
            { key: "t", header: "Trades", num: true, sort: (s) => s.stats.trades, render: (s) => <span className="num">{s.stats.trades}</span> },
            { key: "w", header: "Win rate", num: true, sort: (s) => s.stats.win_rate, render: (s) => <span className="num">{pct(s.stats.win_rate, 1, false)}</span> },
            { key: "p", header: "Realized P&L", num: true, sort: (s) => s.stats.total_pnl, render: (s) => <span className={`num ${tone(s.stats.total_pnl)}`}>{signedUsd(s.stats.total_pnl)}</span> },
            { key: "u", header: "Unrealized", num: true, sort: (s) => s.unrealized_pnl, render: (s) => <span className={`num ${tone(s.unrealized_pnl)}`}>{signedUsd(s.unrealized_pnl)}</span> },
            { key: "pf", header: "Profit factor", num: true, render: (s) => <span className="num">{pf(s.stats)}</span> },
            { key: "r", header: "Avg R", num: true, sort: (s) => s.stats.avg_r, render: (s) => <span className="num">{num(s.stats.avg_r, 2)}</span> },
            { key: "o", header: "Open", num: true, sort: (s) => s.open_positions, render: (s) => <span className="num">{s.open_positions}</span> },
          ]} />
      </Panel>

      {cur && <StrategyDetail key={cur.id} s={cur} update={update} reenable={async () => { await api.reenableStrategy(cur.id); list.reload(); }} timeframe={status?.market.primary_timeframe} />}
      <BacktestLab strategies={list.data} symbols={status?.market.symbols ?? ["BTC/USDT"]} />
    </div>
  );
}

function StrategyDetail({ s, update, reenable, timeframe }: { s: StrategyInfo; update: (id: string, b: Parameters<typeof api.updateStrategy>[1]) => void; reenable: () => void; timeframe?: string }) {
  const [params, setParams] = useState(s.params);
  useEffect(() => setParams(s.params), [s.params]);
  const dirty = JSON.stringify(params) !== JSON.stringify(s.params);
  return (
    <div className="grid g-main">
      <Panel title={s.name} actions={<div className="toolbar">
        <span className="dim" style={{ fontSize: 11 }}>Enabled</span><Toggle checked={s.enabled} label="Enabled" onChange={(v) => update(s.id, { enabled: v })} />
        <span className="dim" style={{ fontSize: 11, marginLeft: 8 }}>Paper-trade signals</span><Toggle checked={s.trade} label="Paper-trade signals" disabled={!s.enabled} onChange={(v) => update(s.id, { trade: v })} />
      </div>}>
        <p className="muted" style={{ marginTop: 0 }}>{s.description}</p>
        {s.disabled_by_risk && <Banner kind="warning">{s.disabled_by_risk} <button className="btn sm" style={{ marginLeft: 8 }} onClick={reenable}>Re-enable trading</button></Banner>}
        <div className="panel-title" style={{ margin: "14px 0 10px" }}>Parameters</div>
        <div className="form-grid">
          {Object.entries(params).map(([k, v]) => (
            <div className="field" key={k}>
              <label htmlFor={`p-${k}`}>{k.replace(/_/g, " ")}</label>
              {typeof v === "boolean" ? <Toggle checked={v} label={k} onChange={(x) => setParams({ ...params, [k]: x })} />
                : <input id={`p-${k}`} className="input mono" type="number" step="any" value={String(v)} onChange={(e) => setParams({ ...params, [k]: e.target.value === "" ? "" : Number(e.target.value) })} />}
              <span className="hint">default {String(s.default_params[k])}</span>
            </div>
          ))}
        </div>
        <div className="toolbar" style={{ marginTop: 14 }}>
          <button className="btn primary" disabled={!dirty} onClick={() => update(s.id, { params })}>Save parameters</button>
          <button className="btn ghost" disabled={!dirty} onClick={() => setParams(s.params)}>Revert</button>
          <button className="btn ghost" onClick={() => setParams(s.default_params)}>Defaults</button>
        </div>
        <p className="dim" style={{ fontSize: 11.5, marginBottom: 0 }}>
          The evidence score is the weighted share of the strategy's conditions that support a signal. It is not a probability of profit and is not statistically calibrated.
        </p>
      </Panel>
      <Panel title={`Latest evaluations · ${timeframe ?? ""}`} flush>
        <DataTable compact rows={s.latest} rowKey={(e) => e.symbol}
          empty={<Empty>No evaluations yet: they appear after the next closed candle.</Empty>}
          columns={[
            { key: "s", header: "Asset", sort: (e) => e.symbol, render: (e) => <b>{e.symbol}</b> },
            { key: "c", header: "Signal", render: (e) => <SignalBadge c={e.classification} /> },
            { key: "x", header: "Explanation", render: (e) => <span className="muted" title={e.explanation} style={{ display: "inline-block", maxWidth: 170, overflow: "hidden", textOverflow: "ellipsis", verticalAlign: "bottom" }}>{e.explanation}</span> },
            { key: "t", header: "Bar", num: true, render: (e) => <span className="num dim">{time(e.ts)}</span> },
          ]} />
      </Panel>
    </div>
  );
}

function BacktestLab({ strategies, symbols }: { strategies: StrategyInfo[]; symbols: string[] }) {
  const { toast } = useLive();
  const history = useFetch(() => api.backtests(), []);
  const [form, setForm] = useState({ symbol: symbols[0] ?? "BTC/USDT", timeframe: "1h", strategy: strategies[0]?.id ?? "ma_crossover", bars: 2000, oos_fraction: 0.3 });
  const [running, setRunning] = useState(false);
  const [result, setResult] = useState<Backtest | null>(null);

  const run = async () => {
    setRunning(true);
    try { const r = await api.runBacktest(form); setResult(r); history.reload(); }
    catch (e) { toast((e as Error).message, "error"); }
    finally { setRunning(false); }
  };
  const open = async (id: number) => { try { setResult(await api.backtest(id)); } catch (e) { toast((e as Error).message, "error"); } };

  return (
    <Panel title="Historical evaluation · walk-forward with out-of-sample split">
      <div className="toolbar" style={{ alignItems: "flex-end", gap: 12 }}>
        <div className="field"><label>Strategy</label>
          <select className="input" value={form.strategy} onChange={(e) => setForm({ ...form, strategy: e.target.value })}>{strategies.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}</select></div>
        <div className="field"><label>Asset</label>
          <select className="input mono" value={form.symbol} onChange={(e) => setForm({ ...form, symbol: e.target.value })}>{symbols.map((s) => <option key={s}>{s}</option>)}</select></div>
        <div className="field"><label>Timeframe</label>
          <select className="input mono" value={form.timeframe} onChange={(e) => setForm({ ...form, timeframe: e.target.value })}>{["5m", "15m", "1h", "4h", "1d"].map((t) => <option key={t}>{t}</option>)}</select></div>
        <div className="field"><label>Bars</label><input className="input mono" type="number" min={400} max={5000} step={100} value={form.bars} onChange={(e) => setForm({ ...form, bars: Number(e.target.value) })} style={{ width: 100 }} /></div>
        <div className="field"><label>Out-of-sample</label>
          <select className="input mono" value={form.oos_fraction} onChange={(e) => setForm({ ...form, oos_fraction: Number(e.target.value) })}>{[0.2, 0.3, 0.4, 0.5].map((f) => <option key={f} value={f}>{f * 100}%</option>)}</select></div>
        <button className="btn primary" onClick={run} disabled={running}>{running ? "Running…" : <>{Icon.play}Run backtest</>}</button>
      </div>
      <p className="dim" style={{ fontSize: 11.5 }}>Downloads real historical candles, then simulates bar by bar: signals at bar close, fills at the next bar's open with fees and slippage; stops checked before targets. In-sample and out-of-sample periods are simulated independently. Past simulated results do not predict future returns.</p>

      {result && <BacktestResult r={result} />}

      <div className="panel-title" style={{ margin: "16px 0 8px" }}>Previous runs</div>
      <DataTable compact rows={history.data ?? []} rowKey={(b) => b.id} onRowClick={(b) => open(b.id)} selected={result?.id} maxHeight={260}
        empty={<Empty>No backtests yet.</Empty>}
        columns={[
          { key: "id", header: "#", num: true, render: (b) => <span className="num dim">{b.id}</span> },
          { key: "d", header: "Run at", render: (b) => <span className="num dim">{dateTime(b.created_at)}</span> },
          { key: "s", header: "Strategy", render: (b) => strategyName(b.strategy) },
          { key: "a", header: "Asset / TF", render: (b) => <span className="mono">{b.symbol} · {b.timeframe}</span> },
          { key: "is", header: "In-sample", num: true, sort: (b) => b.in_sample.return_pct, render: (b) => <span className={`num ${tone(b.in_sample.return_pct)}`}>{pct(b.in_sample.return_pct)}</span> },
          { key: "oos", header: "Out-of-sample", num: true, sort: (b) => b.out_of_sample.return_pct, render: (b) => <span className={`num ${tone(b.out_of_sample.return_pct)}`}>{pct(b.out_of_sample.return_pct)}</span> },
          { key: "bh", header: "OOS buy & hold", num: true, render: (b) => <span className={`num ${tone(b.out_of_sample.buy_and_hold_pct)}`}>{pct(b.out_of_sample.buy_and_hold_pct)}</span> },
          { key: "t", header: "Trades IS/OOS", num: true, render: (b) => <span className="num">{b.in_sample.trades} / {b.out_of_sample.trades}</span> },
        ]} />
    </Panel>
  );
}

function BacktestResult({ r }: { r: Backtest }) {
  const seg = (s: BacktestSegment, name: string) => (
    <div className="panel" style={{ background: "var(--bg-1)" }}>
      <div className="panel-head"><span className="panel-title">{name}</span><div className="spacer" /><span className="source-tag">{dateTime(s.start)} → {dateTime(s.end)} · {s.bars} bars</span></div>
      <div className="panel-body">
        <dl className="kv">
          <dt>Return</dt><dd className={tone(s.return_pct)}>{pct(s.return_pct)}</dd>
          <dt>Buy &amp; hold</dt><dd className={tone(s.buy_and_hold_pct)}>{pct(s.buy_and_hold_pct)}</dd>
          <dt>Max drawdown</dt><dd>{pct(s.max_drawdown_pct, 2, false)}</dd>
          <dt>Trades · win rate</dt><dd>{s.stats.trades} · {pct(s.stats.win_rate, 1, false)}</dd>
          <dt>Profit factor</dt><dd>{pf(s.stats)}</dd>
          <dt>Avg return / trade</dt><dd className={tone(s.stats.avg_return_pct)}>{pct(s.stats.avg_return_pct)}</dd>
          <dt>Reward / risk</dt><dd>{num(s.stats.reward_risk, 2)}</dd>
          <dt>Fees paid</dt><dd>{usd(s.fees_paid)}</dd>
          <dt>Final equity</dt><dd>{usd(s.final_equity)}</dd>
        </dl>
      </div>
    </div>
  );
  const curves = [
    { id: "is", name: "In-sample equity", points: r.in_sample.equity_curve.map((p) => ({ t: p.t, v: p.equity })) },
    { id: "oos", name: "Out-of-sample equity", points: r.out_of_sample.equity_curve.map((p) => ({ t: p.t, v: p.equity })) },
  ];
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 12, marginTop: 8 }}>
      <div className="toolbar"><b>#{r.id} {strategyName(r.strategy)}</b><span className="mono dim">{r.symbol} · {r.timeframe} · {r.bars} bars · source {r.source}</span></div>
      <div className="grid g-2">{seg(r.in_sample, "In-sample")}{seg(r.out_of_sample, "Out-of-sample")}</div>
      <TimeSeriesChart series={curves} height={240} format={(v) => usd(v)} />
      <div className="dim" style={{ fontSize: 11 }}>Assumptions: fee {(Number(r.assumptions.fee_rate) * 100).toFixed(2)}% per fill, slippage {String(r.assumptions.slippage_bps)} bps, risk {String(r.assumptions.risk_per_trade_pct)}% per trade, stop {String(r.assumptions.stop_atr_multiple)}×ATR, target {String(r.assumptions.take_profit_atr_multiple)}×ATR. {r.disclaimer}</div>
    </div>
  );
}
