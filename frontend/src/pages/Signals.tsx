import { Fragment, useEffect, useState } from "react";
import { api, type Signal } from "../lib/api";
import { dateTime, num, price, serverText, strategyName } from "../lib/format";
import { useLive } from "../lib/store";
import { Banner, Empty, LoadState, Panel, SIGNAL_ES, SignalBadge, StatusBadge } from "../components/ui";

const CLASSES = ["", "STRONG_BUY", "BUY", "SELL", "STRONG_SELL"];

export default function Signals() {
  const { status, version } = useLive();
  const [f, setF] = useState({ symbol: "", strategy: "", classification: "" });
  const [rows, setRows] = useState<Signal[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [open, setOpen] = useState<number | null>(null);
  const [more, setMore] = useState(true);

  useEffect(() => {
    api.signals({ limit: 150, ...f }).then((r) => { setRows(r); setMore(r.length === 150); setError(null); }).catch((e) => setError(e.message));
  }, [f, version.signal]);

  const loadMore = async () => {
    if (!rows?.length) return;
    try {
      const r = await api.signals({ limit: 150, ...f, before_id: rows[rows.length - 1].id });
      setRows([...rows, ...r]); setMore(r.length === 150); setError(null);
    } catch (e) {
      setError(`No se han podido cargar más señales: ${(e as Error).message}`);
    }
  };

  const strategies = status?.strategies_active ?? [];
  return (
    <div className="page">
      {error && <Banner kind="critical">{error}</Banner>}
      <Panel title={`Señales${rows ? ` · ${rows.length}${more ? "+" : ""}` : ""}`} flush actions={
        <div className="toolbar">
          <select className="input mono" value={f.symbol} onChange={(e) => setF({ ...f, symbol: e.target.value })} aria-label="Activo">
            <option value="">Todos los activos</option>{(status?.market.symbols ?? []).map((s) => <option key={s}>{s}</option>)}</select>
          <select className="input" value={f.strategy} onChange={(e) => setF({ ...f, strategy: e.target.value })} aria-label="Estrategia">
            <option value="">Todas las estrategias</option>{strategies.map((s) => <option key={s} value={s}>{strategyName(s)}</option>)}</select>
          <select className="input" value={f.classification} onChange={(e) => setF({ ...f, classification: e.target.value })} aria-label="Clasificación">
            {CLASSES.map((c) => <option key={c} value={c}>{c ? SIGNAL_ES[c] ?? c : "Todas las clases"}</option>)}</select>
        </div>}>
        {!rows ? <LoadState error={error} rows={8} /> : !rows.length ? <Empty>Ninguna señal coincide. Las estrategias solo registran señales accionables (no neutrales).</Empty> : (
          <div className="table-wrap">
            <table className="data">
              <thead><tr><th>Hora</th><th>Activo</th><th>Estrategia</th><th>Señal</th><th className="num">Evidencia</th><th className="num">Precio</th><th>Procesado</th><th title="Texto generado por la estrategia (en inglés)">Explicación</th></tr></thead>
              <tbody>
                {rows.map((s) => (
                  <Fragment key={s.id}>
                    <tr className={`clickable ${open === s.id ? "selected" : ""}`} onClick={() => setOpen(open === s.id ? null : s.id)} aria-expanded={open === s.id}>
                      <td className="num dim">{dateTime(s.ts)}</td>
                      <td><b>{s.symbol}</b> <span className="dim mono">{s.timeframe}</span></td>
                      <td>{strategyName(s.strategy)}</td>
                      <td><SignalBadge c={s.classification} /></td>
                      <td className="num"><Score v={s.score} /></td>
                      <td className="num">{price(s.price)}</td>
                      <td><StatusBadge s={s.status} /></td>
                      <td className="muted" style={{ maxWidth: 380, overflow: "hidden", textOverflow: "ellipsis" }}>{s.explanation}</td>
                    </tr>
                    {open === s.id && (
                      <tr><td colSpan={8} style={{ background: "var(--bg-1)", whiteSpace: "normal", padding: 16 }}>
                        <div className="grid g-3">
                          <div>
                            <div className="panel-title" style={{ marginBottom: 8 }}>Condiciones</div>
                            <div className="conds">{s.conditions.map((c) => (
                              <div key={c.name} className={`cond ${c.met ? "met" : "unmet"}`}><span className="mark">{c.met ? "✓" : "○"}</span>
                                <span><b style={{ fontWeight: 500 }}>{c.name}</b> <span className="dim">×{c.weight}</span><br /><span className="dim">{c.detail}</span></span></div>))}</div>
                          </div>
                          <div>
                            <div className="panel-title" style={{ marginBottom: 8 }}>Indicadores de apoyo</div>
                            <dl className="kv">{Object.entries(s.indicators).map(([k, v]) => <Fragment key={k}><dt>{k}</dt><dd>{typeof v === "number" ? (Math.abs(v) < 1 ? v.toPrecision(4) : num(v, 4)) : String(v ?? "—")}</dd></Fragment>)}</dl>
                          </div>
                          <div>
                            <div className="panel-title" style={{ marginBottom: 8 }}>Observaciones de riesgo</div>
                            {s.risk_notes.length ? <ul style={{ margin: 0, paddingLeft: 16 }} className="muted">{s.risk_notes.map((n) => <li key={n}>{n}</li>)}</ul> : <span className="dim">Ninguna.</span>}
                            <div className="panel-title" style={{ margin: "14px 0 6px" }}>Procesado</div>
                            <div className="muted" title={s.status_reason ?? s.status}>{serverText(s.status_reason ?? s.status)}</div>
                            <div className="source-tag" style={{ marginTop: 10 }}>señal #{s.id} · fuente de datos {s.source} · cierre de vela {dateTime(s.ts)}</div>
                          </div>
                        </div>
                      </td></tr>
                    )}
                  </Fragment>
                ))}
              </tbody>
            </table>
            {more && <div style={{ padding: 12, textAlign: "center" }}><button className="btn sm" onClick={loadMore}>Cargar señales anteriores</button></div>}
          </div>
        )}
      </Panel>
    </div>
  );
}

function Score({ v }: { v: number }) {
  return (
    <span style={{ display: "inline-flex", gap: 6, alignItems: "center" }} title="Puntuación de evidencia: proporción ponderada de condiciones a favor (no es una probabilidad)">
      <span className="bar-track" style={{ width: 40 }}><span className="bar-fill" style={{ display: "block", width: `${v}%`, background: "var(--accent)" }} /></span>
      <span className="num">{v.toFixed(0)}</span>
    </span>
  );
}
