import { useEffect, useState, type ReactNode } from "react";
import { api, type SettingsModel } from "../lib/api";
import { serverText, strategyName } from "../lib/format";
import { useFetch, useLive } from "../lib/store";
import { Banner, LoadState, Panel, Toggle } from "../components/ui";

type Section = keyof Pick<SettingsModel, "market" | "simulation" | "risk" | "interface">;

export default function SettingsPage() {
  const { toast } = useLive();
  const meta = useFetch(() => api.settings(), []);
  const [s, setS] = useState<SettingsModel | null>(null);
  const [newSym, setNewSym] = useState("");
  const [saving, setSaving] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => { if (meta.data) setS(structuredClone(meta.data.settings)); }, [meta.data]);

  if (!s || !meta.data) return <div className="page"><LoadState error={meta.error} rows={10} onRetry={meta.reload} /></div>;
  const dirty = JSON.stringify(s) !== JSON.stringify(meta.data.settings);
  const set = <K extends Section>(sec: K, key: keyof SettingsModel[K], v: unknown) => setS({ ...s, [sec]: { ...s[sec], [key]: v } });
  const n = (sec: Section, key: string, lbl: string, hint?: string, step = "any") => (
    <Field label={lbl} hint={hint}>
      <input className="input mono" type="number" step={step} value={String((s[sec] as unknown as Record<string, number>)[key])}
        onChange={(e) => set(sec, key as never, e.target.value === "" ? "" : Number(e.target.value))} />
    </Field>
  );
  const b = (sec: Section, key: string, lbl: string, hint?: string) => (
    <Field label={lbl} hint={hint}><Toggle checked={Boolean((s[sec] as unknown as Record<string, boolean>)[key])} label={lbl} onChange={(v) => set(sec, key as never, v)} /></Field>
  );

  const save = async () => {
    setSaving(true); setErr(null);
    try { await api.saveSettings(s); toast("Ajustes guardados"); await meta.reload(); }
    catch (e) { setErr(serverText((e as Error).message)); }
    finally { setSaving(false); }
  };
  const addSymbol = () => {
    const sym = newSym.trim().toUpperCase();
    if (!/^[A-Z0-9]+\/[A-Z0-9]+$/.test(sym)) { toast("Usa el formato BASE/COTIZACIÓN, por ejemplo LINK/USDT", "error"); return; }
    if (!s.market.symbols.includes(sym)) set("market", "symbols", [...s.market.symbols, sym]);
    setNewSym("");
  };

  return (
    <div className="page">
      <div className="toolbar" style={{ position: "sticky", top: -18, zIndex: 4, background: "var(--bg-0)", padding: "8px 0" }}>
        <button className="btn primary" disabled={!dirty || saving} onClick={save}>{saving ? "Guardando…" : "Guardar ajustes"}</button>
        <button className="btn ghost" disabled={!dirty} onClick={() => setS(structuredClone(meta.data!.settings))}>Descartar cambios</button>
        {dirty && <span className="dim">Cambios sin guardar. Los cambios de mercado reinician el flujo de datos.</span>}
      </div>
      {err && <Banner kind="critical">No se han guardado los ajustes: {err}</Banner>}

      <Panel title="Datos de mercado">
        <div className="field" style={{ marginBottom: 14 }}>
          <label>Activos monitorizados</label>
          <div className="toolbar">
            {s.market.symbols.map((sym) => (
              <span key={sym} className="badge" style={{ textTransform: "none", fontFamily: "var(--font-mono)" }}>{sym}
                <button className="btn ghost sm" style={{ padding: "0 2px" }} aria-label={`Quitar ${sym}`} onClick={() => set("market", "symbols", s.market.symbols.filter((x) => x !== sym))}>✕</button></span>))}
            <input className="input mono" placeholder="LINK/USDT" value={newSym} onChange={(e) => setNewSym(e.target.value)} onKeyDown={(e) => e.key === "Enter" && addSymbol()} style={{ width: 120 }} aria-label="Nuevo activo" />
            <button className="btn sm" onClick={addSymbol}>Añadir</button>
          </div>
          <span className="hint">Los activos que no cotizan en el proveedor activo se muestran como no disponibles: nunca se simulan.</span>
        </div>
        <div className="form-grid">
          <Field label="Temporalidad principal" hint="Las estrategias evalúan cada vela cerrada de esta temporalidad">
            <select className="input mono" value={s.market.primary_timeframe} onChange={(e) => set("market", "primary_timeframe", e.target.value)}>{meta.data.timeframes.map((t) => <option key={t}>{t}</option>)}</select></Field>
          <Field label="Prioridad de proveedores" hint="El primero es el principal; los demás son respaldo automático">
            <select className="input" value={s.market.providers.join(",")} onChange={(e) => set("market", "providers", e.target.value.split(","))}>
              <option value="binance,okx">Binance → OKX</option><option value="okx,binance">OKX → Binance</option><option value="binance">Solo Binance</option><option value="okx">Solo OKX</option></select></Field>
          {n("market", "history_bars", "Velas de historial", "Se cargan al arrancar (100–1000)", "1")}
          {n("market", "ticker_refresh_seconds", "Refresco de cotizaciones (s)", "Actualización REST de las estadísticas de 24 h")}
          {n("market", "rest_poll_seconds", "Intervalo de sondeo REST (s)", "Se usa cuando el flujo en vivo cae")}
          {n("market", "stale_after_seconds", "Desactualizado tras (s)", "Datos más antiguos bloquean entradas nuevas y órdenes manuales")}
          {b("market", "use_websocket", "Usar flujo WebSocket", "Datos en tiempo real cuando estén disponibles")}
        </div>
      </Panel>

      <Panel title="Estrategias">
        <div className="form-grid">
          {Object.entries(s.strategies).map(([id, cfg]) => (
            <div key={id} className="field" style={{ background: "var(--bg-1)", border: "1px solid var(--line)", borderRadius: 6, padding: 10 }}>
              <label>{strategyName(id)}</label>
              <div className="toolbar"><Toggle checked={cfg.enabled} label={`${strategyName(id)}: activa`} onChange={(v) => setS({ ...s, strategies: { ...s.strategies, [id]: { ...cfg, enabled: v } } })} /><span className="dim">activa</span>
                <Toggle checked={cfg.trade} label={`${strategyName(id)}: operar en simulado`} onChange={(v) => setS({ ...s, strategies: { ...s.strategies, [id]: { ...cfg, trade: v } } })} /><span className="dim">operar en simulado</span></div>
              <span className="hint">Los parámetros se editan en la página Estrategias.</span>
            </div>))}
        </div>
      </Panel>

      <div className="grid g-2">
        <Panel title="Supuestos de la simulación">
          <div className="form-grid">
            {n("simulation", "initial_balance", "Saldo virtual inicial", "Se aplica al reiniciar la cuenta")}
            {n("simulation", "fee_rate", "Comisión por ejecución", "0.001 = 0,10 % (taker)")}
            {n("simulation", "slippage_bps", "Deslizamiento (pb)", "Movimiento de precio en contra por ejecución a mercado")}
            {n("simulation", "risk_per_trade_pct", "Riesgo por operación (%)", "Valor que se pierde si salta el stop")}
            {n("simulation", "stop_atr_multiple", "Distancia del stop (× ATR)")}
            {n("simulation", "take_profit_atr_multiple", "Distancia del objetivo (× ATR)")}
            {n("simulation", "min_signal_score", "Evidencia mínima", "Las señales por debajo se registran pero no se operan")}
            {n("simulation", "min_order_value", "Importe mínimo por orden (USDT)")}
          </div>
        </Panel>
        <Panel title="Límites de riesgo">
          <div className="form-grid">
            {n("risk", "max_total_exposure_pct", "Exposición total máxima (%)")}
            {n("risk", "max_position_pct", "Tamaño máximo por posición (%)")}
            {n("risk", "max_asset_exposure_pct", "Exposición máxima por activo (%)")}
            {n("risk", "max_open_positions", "Posiciones abiertas máximas", undefined, "1")}
            {n("risk", "max_drawdown_pct", "Caída máxima (%)", "Pausa automáticamente la operativa simulada")}
            {n("risk", "max_consecutive_losses", "Pérdidas consecutivas máximas", "Pausa automáticamente la operativa simulada", "1")}
            {n("risk", "max_volatility_pct", "Volatilidad máxima (ATR %)", "Por encima se bloquean entradas")}
            {n("risk", "abnormal_move_pct", "Movimiento anómalo por vela (%)", "Bloquea entradas en ese activo")}
            {n("risk", "degradation_min_trades", "Operaciones mínimas para degradación", undefined, "1")}
            {n("risk", "degradation_min_win_rate", "Tasa de acierto mínima (%)", "Por debajo, la estrategia se desactiva")}
            {b("risk", "pause_on_limit", "Pausar al alcanzar un límite")}
          </div>
        </Panel>
      </div>

      <Panel title="Interfaz y motor">
        <div className="form-grid">
          {b("interface", "price_flash", "Resaltar cambios de precio")}
          {b("interface", "compact_tables", "Tablas compactas")}
          <Field label="Arrancar ORBITAL CORE automáticamente" hint="Inicia el motor al arrancar el backend"><Toggle checked={s.autostart} label="Arranque automático" onChange={(v) => setS({ ...s, autostart: v })} /></Field>
        </div>
      </Panel>
    </div>
  );
}

function Field({ label, hint, children }: { label: string; hint?: string; children: ReactNode }) {
  return <div className="field"><label>{label}</label>{children}{hint && <span className="hint">{hint}</span>}</div>;
}
