import { Fragment, useState } from "react";
import { api } from "../lib/api";
import { dateTime, label, num, pct, strategyName, usd } from "../lib/format";
import { useFetch, useLive } from "../lib/store";
import { Badge, Banner, Confirm, DataTable, Empty, LevelBadge, Panel, Skeleton, Stat } from "../components/ui";

export default function Risk() {
  const { version, toast } = useLive();
  const r = useFetch(() => api.risk(), [version.risk, version.account], 10_000);
  const [pausing, setPausing] = useState(false);
  const [reason, setReason] = useState("manual pause from interface");

  if (!r.data) return <div className="page">{r.error ? <Banner kind="critical">{r.error}</Banner> : <Skeleton rows={8} />}</div>;
  const d = r.data, m = d.metrics, L = d.limits as Record<string, number>;
  const gauge = (value: number, limit: number) => {
    const ratio = Math.min(1, value / limit);
    const color = ratio >= 1 ? "var(--critical)" : ratio >= 0.7 ? "var(--warning)" : "var(--accent-2)";
    return <div className="bar-track" style={{ marginTop: 8 }} role="meter" aria-valuenow={value} aria-valuemax={limit}><div className="bar-fill" style={{ width: `${ratio * 100}%`, background: color }} /></div>;
  };
  const act = async (fn: () => Promise<unknown>, msg: string) => { try { await fn(); toast(msg); r.reload(); } catch (e) { toast((e as Error).message, "error"); } };

  return (
    <div className="page">
      {d.trading_paused
        ? <Banner kind="critical"><b>Simulated trading is paused.</b> Reason: {d.pause_reason} (since {dateTime(d.paused_at)}). Protective stops stay active; no new entries are opened.
            <button className="btn sm primary" style={{ marginLeft: 10 }} onClick={() => act(api.resumeTrading, "Simulated trading resumed")}>Resume simulated trading</button></Banner>
        : <Banner kind="info">Risk engine active. New simulated entries pass {Object.keys(L).length ? "exposure, concentration, volatility, data-quality and position-count checks" : "all checks"}. Limits are configurable in Settings.</Banner>}

      <div className="grid g-4">
        <Stat label="Portfolio exposure" value={pct(m.exposure_pct, 1, false)} sub={<>limit {L.max_total_exposure_pct}% {gauge(m.exposure_pct, L.max_total_exposure_pct)}</>} />
        <Stat label="Drawdown from peak" value={pct(m.drawdown_pct, 2, false)} sub={<>pause at {L.max_drawdown_pct}% · peak {usd(m.peak_equity)} {gauge(m.drawdown_pct, L.max_drawdown_pct)}</>} />
        <Stat label="Consecutive losses" value={String(m.consecutive_losses)} sub={<>pause at {L.max_consecutive_losses} {gauge(m.consecutive_losses, L.max_consecutive_losses)}</>} />
        <Stat label="Open positions" value={String(m.open_positions)} sub={<>max {L.max_open_positions} {gauge(m.open_positions, L.max_open_positions)}</>} />
      </div>

      <div className="grid g-3">
        <Panel title="Exposure by asset" flush>
          <DataTable compact rows={Object.entries(m.exposure_by_asset).map(([s, v]) => ({ s, ...v }))} rowKey={(x) => x.s}
            empty={<Empty>No simulated exposure.</Empty>}
            columns={[
              { key: "s", header: "Asset", render: (x) => <b>{x.s}</b> },
              { key: "v", header: "Value", num: true, sort: (x) => x.value, render: (x) => <span className="num">{usd(x.value)}</span> },
              { key: "p", header: "% equity", num: true, sort: (x) => x.pct, render: (x) => <span className={`num ${x.pct > L.max_asset_exposure_pct ? "down" : ""}`}>{pct(x.pct, 1, false)}</span> },
              { key: "g", header: `vs ${L.max_asset_exposure_pct}% cap`, render: (x) => <div style={{ width: 90 }}>{gauge(x.pct, L.max_asset_exposure_pct)}</div> },
            ]} />
        </Panel>
        <Panel title="Volatility (ATR % of price)" flush>
          <DataTable compact rows={Object.entries(m.volatility).map(([s, v]) => ({ s, ...v }))} rowKey={(x) => x.s} initialSort={{ key: "a", dir: -1 }}
            columns={[
              { key: "s", header: "Asset", render: (x) => <b>{x.s}</b> },
              { key: "a", header: "ATR %", num: true, sort: (x) => x.atr_pct, render: (x) => <span className="num">{pct(x.atr_pct, 3, false)}</span> },
              { key: "v", header: "σ returns", num: true, title: "Std. dev. of log returns per bar, 20 bars", sort: (x) => x.volatility, render: (x) => <span className="num">{pct(x.volatility, 3, false)}</span> },
              { key: "g", header: `vs ${L.max_volatility_pct}% block`, render: (x) => <div style={{ width: 80 }}>{gauge(x.atr_pct ?? 0, L.max_volatility_pct)}</div> },
            ]} />
        </Panel>
        <Panel title="Active restrictions">
          {!Object.keys(d.blocked_symbols).length && !Object.keys(d.disabled_strategies).length && !d.active_warnings.length && <Empty icon="✓">No active restrictions or warnings.</Empty>}
          {Object.entries(d.blocked_symbols).map(([s, why]) => <div key={s} style={{ marginBottom: 8 }}><Badge kind="warning">! entries blocked</Badge> <b>{s}</b><div className="dim">{why}</div></div>)}
          {Object.entries(d.disabled_strategies).map(([s, why]) => (
            <div key={s} style={{ marginBottom: 8 }}><Badge kind="warning">! strategy disabled</Badge> <b>{strategyName(s)}</b>
              <button className="btn sm" style={{ marginLeft: 8 }} onClick={() => act(() => api.reenableStrategy(s), `${strategyName(s)} re-enabled`)}>Re-enable</button>
              <div className="dim">{why}</div></div>))}
          {d.active_warnings.map((w) => <div key={w.kind} style={{ marginBottom: 8 }}><LevelBadge level={w.level} /> <span className="muted">{w.message}</span></div>)}
          {!d.trading_paused && <button className="btn danger sm" style={{ marginTop: 8 }} onClick={() => setPausing(true)}>Pause simulated trading…</button>}
        </Panel>
      </div>

      <div className="grid g-2">
        <Panel title="Configured limits">
          <dl className="kv">
            {Object.entries(L).map(([k, v]) => <Fragment key={k}><dt>{label(k)}</dt><dd>{typeof v === "boolean" ? (v ? "yes" : "no") : num(v as number, Number.isInteger(v) ? 0 : 1)}</dd></Fragment>)}
          </dl>
        </Panel>
        <Panel title="Risk events & pause history" flush>
          <DataTable compact rows={d.events} rowKey={(e) => e.id} maxHeight={420} empty={<Empty>No risk events recorded.</Empty>}
            columns={[
              { key: "t", header: "Time", render: (e) => <span className="num dim">{dateTime(e.ts)}</span> },
              { key: "l", header: "Level", render: (e) => <LevelBadge level={e.level} /> },
              { key: "k", header: "Kind", render: (e) => <span className="mono dim">{e.kind}</span> },
              { key: "m", header: "Message", render: (e) => <span className="muted" style={{ whiteSpace: "normal" }}>{e.message}</span> },
              { key: "a", header: "Action", render: (e) => e.action ? <Badge kind={e.action.includes("pause") ? "critical" : ""}>{e.action.replace(/_/g, " ")}</Badge> : null },
            ]} />
        </Panel>
      </div>

      {pausing && (
        <Confirm title="Pause simulated trading?" confirmLabel="Pause" danger onClose={() => setPausing(false)}
          onConfirm={() => { setPausing(false); act(() => api.pauseTrading(reason), "Simulated trading paused"); }}
          body="No new simulated positions will be opened. Protective stops and exit signals continue to be processed. The reason is recorded in the risk event log.">
          <div className="field"><label htmlFor="why">Reason</label><input id="why" className="input" value={reason} onChange={(e) => setReason(e.target.value)} /></div>
        </Confirm>
      )}
    </div>
  );
}
