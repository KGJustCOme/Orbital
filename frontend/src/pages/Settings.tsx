import { useEffect, useState, type ReactNode } from "react";
import { api, type SettingsModel } from "../lib/api";
import { strategyName } from "../lib/format";
import { useFetch, useLive } from "../lib/store";
import { Banner, Panel, Skeleton, Toggle } from "../components/ui";

type Section = keyof Pick<SettingsModel, "market" | "simulation" | "risk" | "interface">;

export default function SettingsPage() {
  const { toast } = useLive();
  const meta = useFetch(() => api.settings(), []);
  const [s, setS] = useState<SettingsModel | null>(null);
  const [newSym, setNewSym] = useState("");
  const [saving, setSaving] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => { if (meta.data) setS(structuredClone(meta.data.settings)); }, [meta.data]);

  if (!s || !meta.data) return <div className="page">{meta.error ? <Banner kind="critical">{meta.error}</Banner> : <Skeleton rows={10} />}</div>;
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
    try { await api.saveSettings(s); toast("Settings saved"); await meta.reload(); }
    catch (e) { setErr((e as Error).message); }
    finally { setSaving(false); }
  };
  const addSymbol = () => {
    const sym = newSym.trim().toUpperCase();
    if (!/^[A-Z0-9]+\/[A-Z0-9]+$/.test(sym)) { toast("Use the BASE/QUOTE format, e.g. LINK/USDT", "error"); return; }
    if (!s.market.symbols.includes(sym)) set("market", "symbols", [...s.market.symbols, sym]);
    setNewSym("");
  };

  return (
    <div className="page">
      <div className="toolbar" style={{ position: "sticky", top: -18, zIndex: 4, background: "var(--bg-0)", padding: "8px 0" }}>
        <button className="btn primary" disabled={!dirty || saving} onClick={save}>{saving ? "Saving…" : "Save settings"}</button>
        <button className="btn ghost" disabled={!dirty} onClick={() => setS(structuredClone(meta.data!.settings))}>Discard changes</button>
        {dirty && <span className="dim">Unsaved changes. Market changes restart the data feed.</span>}
      </div>
      {err && <Banner kind="critical">{err}</Banner>}

      <Panel title="Market data">
        <div className="field" style={{ marginBottom: 14 }}>
          <label>Monitored assets</label>
          <div className="toolbar">
            {s.market.symbols.map((sym) => (
              <span key={sym} className="badge" style={{ textTransform: "none", fontFamily: "var(--font-mono)" }}>{sym}
                <button className="btn ghost sm" style={{ padding: "0 2px" }} aria-label={`Remove ${sym}`} onClick={() => set("market", "symbols", s.market.symbols.filter((x) => x !== sym))}>✕</button></span>))}
            <input className="input mono" placeholder="LINK/USDT" value={newSym} onChange={(e) => setNewSym(e.target.value)} onKeyDown={(e) => e.key === "Enter" && addSymbol()} style={{ width: 120 }} aria-label="New symbol" />
            <button className="btn sm" onClick={addSymbol}>Add</button>
          </div>
          <span className="hint">Symbols not listed on the active provider are reported as unavailable, never simulated.</span>
        </div>
        <div className="form-grid">
          <Field label="Primary timeframe" hint="Strategies evaluate each closed candle of this timeframe">
            <select className="input mono" value={s.market.primary_timeframe} onChange={(e) => set("market", "primary_timeframe", e.target.value)}>{meta.data.timeframes.map((t) => <option key={t}>{t}</option>)}</select></Field>
          <Field label="Provider priority" hint="First is primary; others are automatic failover">
            <select className="input" value={s.market.providers.join(",")} onChange={(e) => set("market", "providers", e.target.value.split(","))}>
              <option value="binance,okx">Binance → OKX</option><option value="okx,binance">OKX → Binance</option><option value="binance">Binance only</option><option value="okx">OKX only</option></select></Field>
          {n("market", "history_bars", "History bars", "Loaded at startup (100–1000)", "1")}
          {n("market", "ticker_refresh_seconds", "Ticker refresh (s)", "REST 24h statistics refresh")}
          {n("market", "rest_poll_seconds", "REST poll interval (s)", "Used when the stream is down")}
          {n("market", "stale_after_seconds", "Stale after (s)", "Older data blocks new entries")}
          {b("market", "use_websocket", "Use WebSocket stream", "Real-time feed where available")}
        </div>
      </Panel>

      <Panel title="Strategies">
        <div className="form-grid">
          {Object.entries(s.strategies).map(([id, cfg]) => (
            <div key={id} className="field" style={{ background: "var(--bg-1)", border: "1px solid var(--line)", borderRadius: 6, padding: 10 }}>
              <label>{strategyName(id)}</label>
              <div className="toolbar"><Toggle checked={cfg.enabled} label="enabled" onChange={(v) => setS({ ...s, strategies: { ...s.strategies, [id]: { ...cfg, enabled: v } } })} /><span className="dim">enabled</span>
                <Toggle checked={cfg.trade} label="paper-trade" onChange={(v) => setS({ ...s, strategies: { ...s.strategies, [id]: { ...cfg, trade: v } } })} /><span className="dim">paper-trade</span></div>
              <span className="hint">Parameters are edited on the Strategies page.</span>
            </div>))}
        </div>
      </Panel>

      <div className="grid g-2">
        <Panel title="Simulation assumptions">
          <div className="form-grid">
            {n("simulation", "initial_balance", "Initial virtual balance", "Applies on account reset")}
            {n("simulation", "fee_rate", "Fee rate per fill", "0.001 = 0.10% taker")}
            {n("simulation", "slippage_bps", "Slippage (bps)", "Adverse price move per market fill")}
            {n("simulation", "risk_per_trade_pct", "Risk per trade (%)", "Equity lost if the stop is hit")}
            {n("simulation", "stop_atr_multiple", "Stop distance (× ATR)")}
            {n("simulation", "take_profit_atr_multiple", "Target distance (× ATR)")}
            {n("simulation", "min_signal_score", "Min evidence score", "Signals below are recorded, not traded")}
            {n("simulation", "min_order_value", "Min order value (USDT)")}
          </div>
        </Panel>
        <Panel title="Risk limits">
          <div className="form-grid">
            {n("risk", "max_total_exposure_pct", "Max total exposure (%)")}
            {n("risk", "max_position_pct", "Max position size (%)")}
            {n("risk", "max_asset_exposure_pct", "Max per-asset exposure (%)")}
            {n("risk", "max_open_positions", "Max open positions", undefined, "1")}
            {n("risk", "max_drawdown_pct", "Max drawdown (%)", "Pauses simulated trading")}
            {n("risk", "max_consecutive_losses", "Max consecutive losses", "Pauses simulated trading", "1")}
            {n("risk", "max_volatility_pct", "Max volatility (ATR %)", "Blocks entries above")}
            {n("risk", "abnormal_move_pct", "Abnormal bar move (%)", "Blocks entries for the asset")}
            {n("risk", "degradation_min_trades", "Degradation min trades", undefined, "1")}
            {n("risk", "degradation_min_win_rate", "Degradation min win rate (%)")}
            {b("risk", "pause_on_limit", "Pause when a limit is hit")}
          </div>
        </Panel>
      </div>

      <Panel title="Interface & engine">
        <div className="form-grid">
          {b("interface", "price_flash", "Flash price changes")}
          {b("interface", "compact_tables", "Compact tables")}
          <Field label="Autostart ORBITAL CORE" hint="Start the engine when the backend launches"><Toggle checked={s.autostart} label="autostart" onChange={(v) => setS({ ...s, autostart: v })} /></Field>
        </div>
      </Panel>
    </div>
  );
}

function Field({ label, hint, children }: { label: string; hint?: string; children: ReactNode }) {
  return <div className="field"><label>{label}</label>{children}{hint && <span className="hint">{hint}</span>}</div>;
}
