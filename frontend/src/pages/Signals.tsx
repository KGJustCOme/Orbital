import { Fragment, useEffect, useState } from "react";
import { api, type Signal } from "../lib/api";
import { dateTime, price, strategyName } from "../lib/format";
import { useLive } from "../lib/store";
import { Banner, Empty, Panel, SignalBadge, Skeleton, StatusBadge } from "../components/ui";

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
    const r = await api.signals({ limit: 150, ...f, before_id: rows[rows.length - 1].id });
    setRows([...rows, ...r]); setMore(r.length === 150);
  };

  const strategies = status?.strategies_active ?? [];
  return (
    <div className="page">
      {error && <Banner kind="critical">{error}</Banner>}
      <Panel title={`Signals${rows ? ` · ${rows.length}${more ? "+" : ""}` : ""}`} flush actions={
        <div className="toolbar">
          <select className="input mono" value={f.symbol} onChange={(e) => setF({ ...f, symbol: e.target.value })} aria-label="Asset">
            <option value="">All assets</option>{(status?.market.symbols ?? []).map((s) => <option key={s}>{s}</option>)}</select>
          <select className="input" value={f.strategy} onChange={(e) => setF({ ...f, strategy: e.target.value })} aria-label="Strategy">
            <option value="">All strategies</option>{strategies.map((s) => <option key={s} value={s}>{strategyName(s)}</option>)}</select>
          <select className="input" value={f.classification} onChange={(e) => setF({ ...f, classification: e.target.value })} aria-label="Classification">
            {CLASSES.map((c) => <option key={c} value={c}>{c ? c.replace("_", " ") : "All classes"}</option>)}</select>
        </div>}>
        {!rows ? <Skeleton rows={8} /> : !rows.length ? <Empty>No signals match. Strategies only record actionable (non-neutral) signals.</Empty> : (
          <div className="table-wrap">
            <table className="data">
              <thead><tr><th>Time</th><th>Asset</th><th>Strategy</th><th>Signal</th><th className="num">Evidence</th><th className="num">Price</th><th>Processing</th><th>Explanation</th></tr></thead>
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
                            <div className="panel-title" style={{ marginBottom: 8 }}>Conditions</div>
                            <div className="conds">{s.conditions.map((c) => (
                              <div key={c.name} className={`cond ${c.met ? "met" : "unmet"}`}><span className="mark">{c.met ? "✓" : "○"}</span>
                                <span><b style={{ fontWeight: 500 }}>{c.name}</b> <span className="dim">×{c.weight}</span><br /><span className="dim">{c.detail}</span></span></div>))}</div>
                          </div>
                          <div>
                            <div className="panel-title" style={{ marginBottom: 8 }}>Supporting indicators</div>
                            <dl className="kv">{Object.entries(s.indicators).map(([k, v]) => <Fragment key={k}><dt>{k}</dt><dd>{typeof v === "number" ? (Math.abs(v) < 1 ? v.toPrecision(4) : v.toLocaleString("en-US", { maximumFractionDigits: 4 })) : String(v ?? "—")}</dd></Fragment>)}</dl>
                          </div>
                          <div>
                            <div className="panel-title" style={{ marginBottom: 8 }}>Risk observations</div>
                            {s.risk_notes.length ? <ul style={{ margin: 0, paddingLeft: 16 }} className="muted">{s.risk_notes.map((n) => <li key={n}>{n}</li>)}</ul> : <span className="dim">None flagged.</span>}
                            <div className="panel-title" style={{ margin: "14px 0 6px" }}>Processing</div>
                            <div className="muted">{s.status_reason ?? s.status}</div>
                            <div className="source-tag" style={{ marginTop: 10 }}>signal #{s.id} · data source {s.source} · bar close {dateTime(s.ts)}</div>
                          </div>
                        </div>
                      </td></tr>
                    )}
                  </Fragment>
                ))}
              </tbody>
            </table>
            {more && <div style={{ padding: 12, textAlign: "center" }}><button className="btn sm" onClick={loadMore}>Load older signals</button></div>}
          </div>
        )}
      </Panel>
    </div>
  );
}

function Score({ v }: { v: number }) {
  return (
    <span style={{ display: "inline-flex", gap: 6, alignItems: "center" }} title="Evidence score: weighted share of supporting conditions (not a probability)">
      <span className="bar-track" style={{ width: 40 }}><span className="bar-fill" style={{ display: "block", width: `${v}%`, background: "var(--accent)" }} /></span>
      <span className="num">{v.toFixed(0)}</span>
    </span>
  );
}
