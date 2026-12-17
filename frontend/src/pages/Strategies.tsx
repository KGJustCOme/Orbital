import { useEffect, useState } from "react";
import TimeSeriesChart from "../charts/TimeSeriesChart";
import { api, type Backtest, type BacktestSegment, type StrategyInfo, type TradeStats } from "../lib/api";
import { dateTime, num, pct, serverText, signedUsd, strategyName, time, tone, usd } from "../lib/format";
import { useFetch, useLive } from "../lib/store";
import { Badge, Banner, DataTable, Empty, Icon, LoadState, Panel, SignalBadge, Toggle } from "../components/ui";

const pf = (s: TradeStats) => (typeof s.profit_factor === "number" ? num(s.profit_factor, 2) : s.profit_factor === "inf" ? "∞" : "—");

/** Spanish descriptions of the built-in strategies (the backend's English text is kept as a tooltip). */
const DESCRIPTIONS: Record<string, string> = {
  ma_crossover: "La EMA rápida cruza la EMA lenta. Se confirma con el filtro de tendencia de largo plazo, la fuerza de tendencia ADX, el histograma MACD y el volumen relativo.",
  rsi_momentum: "El cruce del RSI por su línea media indica un cambio de impulso; sale cuando el RSI pierde la línea media o retrocede desde sobrecompra. Se confirma con la tasa de cambio y la tendencia media.",
  macd_trend: "La línea MACD cruza su línea de señal, matizado por la línea cero, el filtro de tendencia EMA 200, la expansión del histograma y el ADX.",
  bollinger: "Reversión a la media: compra cuando el precio vuelve a cerrar dentro de la banda inferior con un RSI débil; vende cuando vuelve a cerrar dentro desde encima de la banda superior. Evita tendencias opuestas fuertes.",
  multi_confirmation: "Votación ponderada entre tendencia (alineación de EMAs, ADX/DI), impulso (RSI, MACD, ROC), posición en las bandas de Bollinger y volumen. Solo da señal cuando un lado domina con claridad.",
};
const PARAMS: Record<string, string> = {
  fast: "periodo rápido", slow: "periodo lento", trend: "periodo de tendencia", adx_min: "ADX mínimo", adx_max: "ADX máximo",
  volume_min: "volumen relativo mínimo", period: "periodo", midline: "línea media", overbought: "sobrecompra", oversold: "sobreventa",
  signal: "periodo de señal", mult: "multiplicador de bandas", rsi_buy_max: "RSI máximo para comprar", rsi_sell_min: "RSI mínimo para vender",
  threshold: "umbral", min_margin: "margen mínimo",
};

export default function Strategies() {
  const { version, toast, status } = useLive();
  const list = useFetch(() => api.strategies(), [version.signal, version.position], 20_000);
  const [sel, setSel] = useState<string | null>(null);
  const cur = list.data?.find((s) => s.id === sel) ?? list.data?.[0];

  const update = async (id: string, body: Parameters<typeof api.updateStrategy>[1]) => {
    try { list.setData(await api.updateStrategy(id, body)); toast(`${strategyName(id)} actualizada`); }
    catch (e) { toast(serverText((e as Error).message), "error"); }
  };

  if (!list.data) return <div className="page"><LoadState error={list.error} rows={8} onRetry={list.reload} /></div>;
  return (
    <div className="page">
      <Panel title="Comparativa de estrategias · resultados simulados en vivo" flush>
        <DataTable rows={list.data} rowKey={(s) => s.id} selected={cur?.id} onRowClick={(s) => setSel(s.id)}
          columns={[
            { key: "n", header: "Estrategia", sort: (s) => strategyName(s.id), render: (s) => <b>{strategyName(s.id)}</b> },
            { key: "st", header: "Estado", render: (s) => <span className="toolbar">{s.enabled ? <Badge kind="good">✓ activa</Badge> : <Badge>apagada</Badge>}
              {s.enabled && !s.trade && <Badge kind="info">solo observa</Badge>}{s.disabled_by_risk && <Badge kind="warning" title={s.disabled_by_risk}>! desactivada por riesgo</Badge>}</span> },
            { key: "t", header: "Operaciones", num: true, sort: (s) => s.stats.trades, render: (s) => <span className="num">{s.stats.trades}</span> },
            { key: "w", header: "Tasa de acierto", num: true, sort: (s) => s.stats.win_rate, render: (s) => <span className="num">{pct(s.stats.win_rate, 1, false)}</span> },
            { key: "p", header: "Resultado realizado", num: true, sort: (s) => s.stats.total_pnl, render: (s) => <span className={`num ${tone(s.stats.total_pnl)}`}>{signedUsd(s.stats.total_pnl)}</span> },
            { key: "u", header: "No realizado", num: true, sort: (s) => s.unrealized_pnl, render: (s) => <span className={`num ${tone(s.unrealized_pnl)}`}>{signedUsd(s.unrealized_pnl)}</span> },
            { key: "pf", header: "Factor de beneficio", num: true, render: (s) => <span className="num">{pf(s.stats)}</span> },
            { key: "r", header: "R medio", num: true, sort: (s) => s.stats.avg_r, render: (s) => <span className="num">{num(s.stats.avg_r, 2)}</span> },
            { key: "o", header: "Abiertas", num: true, sort: (s) => s.open_positions, render: (s) => <span className="num">{s.open_positions}</span> },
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
      <Panel title={strategyName(s.id)} actions={<div className="toolbar">
        <span className="dim" style={{ fontSize: 11 }}>Activa</span><Toggle checked={s.enabled} label="Activa" onChange={(v) => update(s.id, { enabled: v })} />
        <span className="dim" style={{ fontSize: 11, marginLeft: 8 }}>Operar sus señales (simulado)</span><Toggle checked={s.trade} label="Operar sus señales (simulado)" disabled={!s.enabled} onChange={(v) => update(s.id, { trade: v })} />
      </div>}>
        <p className="muted" style={{ marginTop: 0 }} title={s.description}>{DESCRIPTIONS[s.id] ?? s.description}</p>
        {s.disabled_by_risk && <Banner kind="warning">{serverText(s.disabled_by_risk)} <button className="btn sm" style={{ marginLeft: 8 }} onClick={reenable}>Reactivar la operativa</button></Banner>}
        <div className="panel-title" style={{ margin: "14px 0 10px" }}>Parámetros</div>
        <div className="form-grid">
          {Object.entries(params).map(([k, v]) => (
            <div className="field" key={k}>
              <label htmlFor={`p-${k}`} title={k}>{PARAMS[k] ?? k.replace(/_/g, " ")}</label>
              {typeof v === "boolean" ? <Toggle checked={v} label={k} onChange={(x) => setParams({ ...params, [k]: x })} />
                : <input id={`p-${k}`} className="input mono" type="number" step="any" value={String(v)} onChange={(e) => setParams({ ...params, [k]: e.target.value === "" ? "" : Number(e.target.value) })} />}
              <span className="hint">por defecto {String(s.default_params[k])}</span>
            </div>
          ))}
        </div>
        <div className="toolbar" style={{ marginTop: 14 }}>
          <button className="btn primary" disabled={!dirty} onClick={() => update(s.id, { params })}>Guardar parámetros</button>
          <button className="btn ghost" disabled={!dirty} onClick={() => setParams(s.params)}>Deshacer</button>
          <button className="btn ghost" onClick={() => setParams(s.default_params)}>Valores por defecto</button>
        </div>
        <p className="dim" style={{ fontSize: 11.5, marginBottom: 0 }}>
          La puntuación de evidencia es la proporción ponderada de condiciones de la estrategia que apoyan una señal. No es una probabilidad de beneficio ni está calibrada estadísticamente.
        </p>
      </Panel>
      <Panel title={`Últimas evaluaciones · ${timeframe ?? ""}`} flush>
        <DataTable compact rows={s.latest} rowKey={(e) => e.symbol}
          empty={<Empty>Todavía no hay evaluaciones: aparecen tras la próxima vela cerrada.</Empty>}
          columns={[
            { key: "s", header: "Activo", sort: (e) => e.symbol, render: (e) => <b>{e.symbol}</b> },
            { key: "c", header: "Señal", render: (e) => <SignalBadge c={e.classification} /> },
            { key: "x", header: "Explicación", title: "Texto generado por la estrategia (en inglés)", render: (e) => <span className="muted" title={e.explanation} style={{ display: "inline-block", maxWidth: 170, overflow: "hidden", textOverflow: "ellipsis", verticalAlign: "bottom" }}>{e.explanation}</span> },
            { key: "t", header: "Vela", num: true, render: (e) => <span className="num dim">{time(e.ts)}</span> },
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
    catch (e) { toast(serverText((e as Error).message), "error"); }
    finally { setRunning(false); }
  };
  const open = async (id: number) => { try { setResult(await api.backtest(id)); } catch (e) { toast(serverText((e as Error).message), "error"); } };

  return (
    <Panel title="Evaluación histórica · walk-forward con tramo fuera de muestra">
      <div className="toolbar" style={{ alignItems: "flex-end", gap: 12 }}>
        <div className="field"><label>Estrategia</label>
          <select className="input" value={form.strategy} onChange={(e) => setForm({ ...form, strategy: e.target.value })}>{strategies.map((s) => <option key={s.id} value={s.id}>{strategyName(s.id)}</option>)}</select></div>
        <div className="field"><label>Activo</label>
          <select className="input mono" value={form.symbol} onChange={(e) => setForm({ ...form, symbol: e.target.value })}>{symbols.map((s) => <option key={s}>{s}</option>)}</select></div>
        <div className="field"><label>Temporalidad</label>
          <select className="input mono" value={form.timeframe} onChange={(e) => setForm({ ...form, timeframe: e.target.value })}>{["5m", "15m", "1h", "4h", "1d"].map((t) => <option key={t}>{t}</option>)}</select></div>
        <div className="field"><label>Velas</label><input className="input mono" type="number" min={400} max={5000} step={100} value={form.bars} onChange={(e) => setForm({ ...form, bars: Number(e.target.value) })} style={{ width: 100 }} /></div>
        <div className="field"><label>Fuera de muestra</label>
          <select className="input mono" value={form.oos_fraction} onChange={(e) => setForm({ ...form, oos_fraction: Number(e.target.value) })}>{[0.2, 0.3, 0.4, 0.5].map((f) => <option key={f} value={f}>{f * 100}%</option>)}</select></div>
        <button className="btn primary" onClick={run} disabled={running}>{running ? "Ejecutando…" : <>{Icon.play}Ejecutar backtest</>}</button>
      </div>
      <p className="dim" style={{ fontSize: 11.5 }}>Descarga velas históricas reales y simula vela a vela: señales al cierre de la vela, ejecuciones en la apertura de la siguiente con comisiones y deslizamiento; los stops se comprueban antes que los objetivos. Los tramos dentro y fuera de muestra se simulan por separado. Los resultados simulados pasados no predicen rentabilidades futuras.</p>

      {result && <BacktestResult r={result} />}

      <div className="panel-title" style={{ margin: "16px 0 8px" }}>Ejecuciones anteriores</div>
      <DataTable compact rows={history.data ?? []} rowKey={(b) => b.id} onRowClick={(b) => open(b.id)} selected={result?.id} maxHeight={260}
        empty={<Empty>Todavía no hay backtests.</Empty>}
        columns={[
          { key: "id", header: "#", num: true, render: (b) => <span className="num dim">{b.id}</span> },
          { key: "d", header: "Fecha", render: (b) => <span className="num dim">{dateTime(b.created_at)}</span> },
          { key: "s", header: "Estrategia", render: (b) => strategyName(b.strategy) },
          { key: "a", header: "Activo / temp.", render: (b) => <span className="mono">{b.symbol} · {b.timeframe}</span> },
          { key: "is", header: "Dentro de muestra", num: true, sort: (b) => b.in_sample.return_pct, render: (b) => <span className={`num ${tone(b.in_sample.return_pct)}`}>{pct(b.in_sample.return_pct)}</span> },
          { key: "oos", header: "Fuera de muestra", num: true, sort: (b) => b.out_of_sample.return_pct, render: (b) => <span className={`num ${tone(b.out_of_sample.return_pct)}`}>{pct(b.out_of_sample.return_pct)}</span> },
          { key: "bh", header: "Comprar y mantener (fuera)", num: true, render: (b) => <span className={`num ${tone(b.out_of_sample.buy_and_hold_pct)}`}>{pct(b.out_of_sample.buy_and_hold_pct)}</span> },
          { key: "t", header: "Operaciones dentro/fuera", num: true, render: (b) => <span className="num">{b.in_sample.trades} / {b.out_of_sample.trades}</span> },
        ]} />
    </Panel>
  );
}

function BacktestResult({ r }: { r: Backtest }) {
  const seg = (s: BacktestSegment, name: string) => (
    <div className="panel" style={{ background: "var(--bg-1)" }}>
      <div className="panel-head"><span className="panel-title">{name}</span><div className="spacer" /><span className="source-tag">{dateTime(s.start)} → {dateTime(s.end)} · {s.bars} velas</span></div>
      <div className="panel-body">
        <dl className="kv">
          <dt>Rentabilidad</dt><dd className={tone(s.return_pct)}>{pct(s.return_pct)}</dd>
          <dt>Comprar y mantener</dt><dd className={tone(s.buy_and_hold_pct)}>{pct(s.buy_and_hold_pct)}</dd>
          <dt>Caída máxima</dt><dd>{pct(s.max_drawdown_pct, 2, false)}</dd>
          <dt>Operaciones · tasa de acierto</dt><dd>{s.stats.trades} · {pct(s.stats.win_rate, 1, false)}</dd>
          <dt>Factor de beneficio</dt><dd>{pf(s.stats)}</dd>
          <dt>Rentabilidad media / operación</dt><dd className={tone(s.stats.avg_return_pct)}>{pct(s.stats.avg_return_pct)}</dd>
          <dt>Beneficio / riesgo</dt><dd>{num(s.stats.reward_risk, 2)}</dd>
          <dt>Comisiones pagadas</dt><dd>{usd(s.fees_paid)}</dd>
          <dt>Valor final</dt><dd>{usd(s.final_equity)}</dd>
        </dl>
      </div>
    </div>
  );
  const curves = [
    { id: "is", name: "Valor dentro de muestra", points: r.in_sample.equity_curve.map((p) => ({ t: p.t, v: p.equity })) },
    { id: "oos", name: "Valor fuera de muestra", points: r.out_of_sample.equity_curve.map((p) => ({ t: p.t, v: p.equity })) },
  ];
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 12, marginTop: 8 }}>
      <div className="toolbar"><b>#{r.id} {strategyName(r.strategy)}</b><span className="mono dim">{r.symbol} · {r.timeframe} · {r.bars} velas · fuente {r.source}</span></div>
      <div className="grid g-2">{seg(r.in_sample, "Dentro de muestra")}{seg(r.out_of_sample, "Fuera de muestra")}</div>
      <TimeSeriesChart series={curves} height={240} format={(v) => usd(v)} />
      <div className="dim" style={{ fontSize: 11 }}>Supuestos: comisión {num(Number(r.assumptions.fee_rate) * 100, 2)} % por ejecución, deslizamiento {String(r.assumptions.slippage_bps)} pb, riesgo {String(r.assumptions.risk_per_trade_pct)} % por operación, stop {String(r.assumptions.stop_atr_multiple)}×ATR, objetivo {String(r.assumptions.take_profit_atr_multiple)}×ATR. Simulación histórica: los resultados simulados pasados no predicen rentabilidades futuras.</div>
    </div>
  );
}
