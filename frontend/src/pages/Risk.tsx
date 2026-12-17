import { Fragment, useState } from "react";
import { api } from "../lib/api";
import { dateTime, num, pct, serverText, strategyName, usd } from "../lib/format";
import { useFetch, useLive } from "../lib/store";
import { Badge, Banner, Confirm, DataTable, Empty, LevelBadge, LoadState, Panel, Stat } from "../components/ui";

/** Spanish names of the configured risk limits (keys are the API's; unknown keys are shown as is). */
export const LIMIT_LABELS: Record<string, string> = {
  max_total_exposure_pct: "Exposición total máxima (%)",
  max_position_pct: "Tamaño máximo por posición (% del valor)",
  max_asset_exposure_pct: "Exposición máxima por activo (%)",
  max_open_positions: "Posiciones abiertas máximas",
  max_drawdown_pct: "Caída máxima antes de pausar (%)",
  max_consecutive_losses: "Pérdidas consecutivas antes de pausar",
  max_volatility_pct: "Volatilidad máxima ATR (%)",
  abnormal_move_pct: "Movimiento anómalo en una vela (%)",
  degradation_min_trades: "Operaciones mínimas para evaluar degradación",
  degradation_min_win_rate: "Tasa de acierto mínima de una estrategia (%)",
  pause_on_limit: "Pausar al alcanzar un límite",
};

const ACTIONS: Record<string, string> = {
  pause_trading: "pausa", resume_trading: "reanudación", block_symbol: "bloqueo de activo", unblock_symbol: "desbloqueo de activo",
  disable_strategy_trading: "estrategia desactivada", enable_strategy: "estrategia reactivada",
};

export default function Risk() {
  const { version, toast } = useLive();
  const r = useFetch(() => api.risk(), [version.risk, version.account], 10_000);
  const [pausing, setPausing] = useState(false);
  const [busy, setBusy] = useState(false);
  const [reason, setReason] = useState("pausa manual desde la interfaz");

  if (!r.data) return <div className="page"><LoadState error={r.error} rows={8} onRetry={r.reload} /></div>;
  const d = r.data, m = d.metrics, L = d.limits as Record<string, number>;
  const gauge = (value: number, limit: number) => {
    const ratio = Math.min(1, value / limit);
    const color = ratio >= 1 ? "var(--critical)" : ratio >= 0.7 ? "var(--warning)" : "var(--accent-2)";
    return <div className="bar-track" style={{ marginTop: 8 }} role="meter" aria-valuenow={value} aria-valuemax={limit}><div className="bar-fill" style={{ width: `${ratio * 100}%`, background: color }} /></div>;
  };
  const act = async (fn: () => Promise<unknown>, msg: string) => {
    if (busy) return;                     // no double submission
    setBusy(true);
    try {
      const res = await fn() as { changed?: boolean } | undefined;
      toast(res && res.changed === false ? "Sin cambios: el estado ya era ese." : msg);
      r.reload();
    } catch (e) { toast(`No se ha aplicado: ${serverText((e as Error).message)}`, "error"); r.reload(); }
    finally { setBusy(false); }
  };
  const manual = d.manual_pause, auto = d.automatic_pause;

  return (
    <div className="page">
      {manual && (
        <Banner kind="critical"><b>Pausa manual activa.</b> Motivo: {manual.reason} (desde {dateTime(manual.at)}). Se mantiene tras reiniciar ORBITAL y solo se retira con este botón.
          <button className="btn sm primary" style={{ marginLeft: 10 }} disabled={busy} onClick={() => act(() => api.resumeTrading("manual"), "Pausa manual retirada")}>Quitar pausa manual</button>
          {auto && <div className="dim" style={{ marginTop: 6 }}>Quitarla no levanta la pausa automática de abajo.</div>}</Banner>)}
      {auto && (
        <Banner kind="critical"><b>Pausa automática del motor de riesgo.</b> {serverText(`Simulated trading paused automatically: ${auto.reason}`).replace(/^Operativa simulada en pausa automática: /, "Motivo: ")} (desde {dateTime(auto.at)}).
          Al reconocerla se reanudan las entradas; la regla volverá a pausar si la situación empeora (otra pérdida o más caída).
          <button className="btn sm primary" style={{ marginLeft: 10 }} disabled={busy} onClick={() => act(() => api.resumeTrading("automatic"), "Pausa automática reconocida")}>Reconocer y reanudar</button>
          {manual && <div className="dim" style={{ marginTop: 6 }}>Reconocerla no retira la pausa manual.</div>}</Banner>)}
      {!manual && !auto && <Banner kind="info">Motor de riesgo activo. Las nuevas entradas simuladas pasan controles de exposición, concentración, volatilidad, calidad de datos y número de posiciones. Los límites se configuran en Ajustes.</Banner>}
      {(manual || auto) && <div className="dim" style={{ marginTop: -6 }}>Mientras haya una pausa no se abren posiciones nuevas; los stops de protección, los objetivos y las ventas manuales siguen funcionando.</div>}

      <div className="grid g-4">
        <Stat label="Exposición de la cartera" value={pct(m.exposure_pct, 1, false)} sub={<>límite {num(L.max_total_exposure_pct, 0)} % {gauge(m.exposure_pct, L.max_total_exposure_pct)}</>} />
        <Stat label="Caída desde el máximo" value={pct(m.drawdown_pct, 2, false)} sub={<>pausa al {num(L.max_drawdown_pct, 1)} % · máximo {usd(m.peak_equity)} {gauge(m.drawdown_pct, L.max_drawdown_pct)}</>} />
        <Stat label="Pérdidas consecutivas" value={String(m.consecutive_losses)} sub={<>pausa con {L.max_consecutive_losses} {gauge(m.consecutive_losses, L.max_consecutive_losses)}</>} />
        <Stat label="Posiciones abiertas" value={String(m.open_positions)} sub={<>máximo {L.max_open_positions} {gauge(m.open_positions, L.max_open_positions)}</>} />
      </div>

      <div className="grid g-3">
        <Panel title="Exposición por activo" flush>
          <DataTable compact rows={Object.entries(m.exposure_by_asset).map(([s, v]) => ({ s, ...v }))} rowKey={(x) => x.s}
            empty={<Empty>Sin exposición simulada.</Empty>}
            columns={[
              { key: "s", header: "Activo", render: (x) => <b>{x.s}</b> },
              { key: "v", header: "Valor", num: true, sort: (x) => x.value, render: (x) => <span className="num">{usd(x.value)}</span> },
              { key: "p", header: "% del valor", num: true, sort: (x) => x.pct, render: (x) => <span className={`num ${x.pct > L.max_asset_exposure_pct ? "down" : ""}`}>{pct(x.pct, 1, false)}</span> },
              { key: "g", header: `frente al tope de ${num(L.max_asset_exposure_pct, 0)} %`, render: (x) => <div style={{ width: 90 }}>{gauge(x.pct, L.max_asset_exposure_pct)}</div> },
            ]} />
        </Panel>
        <Panel title="Volatilidad (ATR en % del precio)" flush>
          <DataTable compact rows={Object.entries(m.volatility).map(([s, v]) => ({ s, ...v }))} rowKey={(x) => x.s} initialSort={{ key: "a", dir: -1 }}
            empty={<Empty>Sin datos de volatilidad todavía.</Empty>}
            columns={[
              { key: "s", header: "Activo", render: (x) => <b>{x.s}</b> },
              { key: "a", header: "ATR %", num: true, sort: (x) => x.atr_pct, render: (x) => <span className="num">{pct(x.atr_pct, 3, false)}</span> },
              { key: "v", header: "σ rendimientos", num: true, title: "Desviación típica de los rendimientos logarítmicos por vela (20 velas)", sort: (x) => x.volatility, render: (x) => <span className="num">{pct(x.volatility, 3, false)}</span> },
              { key: "g", header: `frente al bloqueo de ${num(L.max_volatility_pct, 1)} %`, render: (x) => <div style={{ width: 80 }}>{gauge(x.atr_pct ?? 0, L.max_volatility_pct)}</div> },
            ]} />
        </Panel>
        <Panel title="Restricciones activas">
          {!Object.keys(d.blocked_symbols).length && !Object.keys(d.disabled_strategies).length && !d.active_warnings.length && <Empty icon="✓">No hay restricciones ni avisos activos.</Empty>}
          {Object.entries(d.blocked_symbols).map(([s, why]) => <div key={s} style={{ marginBottom: 8 }}><Badge kind="warning">! entradas bloqueadas</Badge> <b>{s}</b><div className="dim" title={why}>{serverText(`${s}: new simulated entries blocked (${why})`).replace(/^\S+: nuevas entradas simuladas bloqueadas /, "")}</div></div>)}
          {Object.entries(d.disabled_strategies).map(([s, why]) => (
            <div key={s} style={{ marginBottom: 8 }}><Badge kind="warning">! estrategia desactivada</Badge> <b>{strategyName(s)}</b>
              <button className="btn sm" style={{ marginLeft: 8 }} disabled={busy} onClick={() => act(() => api.reenableStrategy(s), `${strategyName(s)} reactivada`)}>Reactivar</button>
              <div className="dim" title={why}>{serverText(why)}</div></div>))}
          {d.active_warnings.map((w) => <div key={w.kind} style={{ marginBottom: 8 }}><LevelBadge level={w.level} /> <span className="muted" title={w.message}>{serverText(w.message)}</span></div>)}
          {!manual && <button className="btn danger sm" style={{ marginTop: 8 }} disabled={busy} onClick={() => setPausing(true)}>Pausar la operativa simulada…</button>}
        </Panel>
      </div>

      <div className="grid g-2">
        <Panel title="Límites configurados">
          <dl className="kv">
            {Object.entries(L).map(([k, v]) => <Fragment key={k}><dt title={k}>{LIMIT_LABELS[k] ?? k}</dt><dd>{typeof v === "boolean" ? (v ? "sí" : "no") : num(v as number, Number.isInteger(v) ? 0 : 1)}</dd></Fragment>)}
          </dl>
        </Panel>
        <Panel title="Eventos de riesgo e historial de pausas" flush>
          <DataTable compact rows={d.events} rowKey={(e) => e.id} maxHeight={420} empty={<Empty>No hay eventos de riesgo registrados.</Empty>}
            columns={[
              { key: "t", header: "Hora", render: (e) => <span className="num dim">{dateTime(e.ts)}</span> },
              { key: "l", header: "Nivel", render: (e) => <LevelBadge level={e.level} /> },
              { key: "k", header: "Tipo", render: (e) => <span className="mono dim">{e.kind}{e.details?.layer ? ` · ${e.details.layer === "manual" ? "manual" : "automática"}` : ""}</span> },
              { key: "m", header: "Mensaje", render: (e) => <span className="muted" style={{ whiteSpace: "normal" }} title={e.message}>{serverText(e.message)}</span> },
              { key: "a", header: "Acción", render: (e) => e.action ? <Badge kind={e.action.includes("pause") ? "critical" : ""}>{ACTIONS[e.action] ?? e.action.replace(/_/g, " ")}</Badge> : null },
            ]} />
        </Panel>
      </div>

      {pausing && (
        <Confirm title="¿Pausar la operativa simulada?" confirmLabel="Pausar" danger onClose={() => setPausing(false)}
          onConfirm={() => { if (!reason.trim()) return; setPausing(false); act(() => api.pauseTrading(reason.trim()), "Operativa simulada en pausa manual"); }}
          body="No se abrirán posiciones simuladas nuevas. Los stops de protección y las señales de salida se siguen procesando. La pausa se guarda: sigue activa tras reiniciar ORBITAL hasta que la quites. El motivo queda en el historial de riesgo.">
          <div className="field"><label htmlFor="why">Motivo</label><input id="why" className="input" value={reason} maxLength={300} onChange={(e) => setReason(e.target.value)} aria-invalid={!reason.trim()} />
            {!reason.trim() && <small className="field-error">Indica un motivo.</small>}</div>
        </Confirm>
      )}
    </div>
  );
}
