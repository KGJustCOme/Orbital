// Typed REST client for the ORBITAL backend.

export interface Ticker {
  symbol: string; price: number; open_24h: number | null; high_24h: number | null; low_24h: number | null;
  change_pct: number | null; volume: number | null; quote_volume: number | null; source: string; ts: number;
  received_at: number;
}

export interface ProviderStatus {
  name: string; rest_ok: boolean | null; ws_connected: boolean; last_ok: number | null; last_error: string | null;
  last_error_at: number | null; errors: number; reconnects: number;
}

export interface MarketStatus {
  mode: string; connected: boolean; active_provider?: string; providers?: Record<string, ProviderStatus>;
  symbols?: string[]; monitored?: string[]; unavailable?: Record<string, string>; fresh_symbols?: string[];
  primary_timeframe?: string; validation_rejects?: number; gaps_repaired?: number; last_candle_event?: number | null;
}

export interface EngineStatus {
  name: string; version: string; state: "stopped" | "starting" | "running" | "paused" | "stopping" | "error";
  state_reason: string | null; started_at: number | null; uptime_s: number; strategies_active: string[];
  counters: Record<string, number>; market: MarketStatus;
  risk: { trading_paused: boolean; pause_reason: string | null; blocked_symbols: number; disabled_strategies: string[];
    manual_pause?: ManualPause | null; automatic_pause?: AutomaticPause | null };
  ws_clients: number; simulation_only: boolean;
}

/** Pause set by the user: lifted only by the user (persists across restarts). */
export interface ManualPause { reason: string; at: number }
/** Pause set by a risk rule: the user acknowledges it; the rule re-arms if the condition worsens. */
export interface AutomaticPause { kind: string; reason: string; at: number; value: number | null }

/** Unique key for one order submission: reused on retry so the backend never executes it twice. */
export function newClientOrderId(): string {
  const c = globalThis.crypto as Crypto | undefined;
  const rnd = c?.randomUUID ? c.randomUUID().replace(/-/g, "") : `${Date.now().toString(36)}${Math.random().toString(36).slice(2)}`;
  return `ui-${rnd}`.slice(0, 64);
}

export interface Account {
  cash: number; initial_balance: number; equity: number; positions_value: number; unrealized_pnl: number;
  realized_pnl: number; total_pnl: number; total_return_pct: number; fees_paid: number; peak_equity: number;
  drawdown_pct: number; exposure_pct: number; open_positions: number; started_at: number; simulated: true;
  /** open positions valued at entry price because no live price arrived since (re)start */
  stale_positions?: number;
}

/** A manual SIMULATED order as stored by the backend (accepted or rejected, with the reason). */
export interface PaperOrder {
  id: number; client_order_id: string; created_at: number; symbol: string; side: "BUY" | "SELL";
  notional: number | null; position_id: number | null; ref_price: number | null; price_source: string | null;
  price_ts: number | null; status: "filled" | "rejected"; reason: string; request: Record<string, unknown>;
  duplicate?: boolean; simulated?: true; account?: Account;
  /** SELL only: whether part of the position stays open, the closed row and the open quantity now */
  partial?: boolean; closed_position_id?: number; remaining_qty?: number | null;
}

export interface ManualOrderRequest {
  client_order_id: string; symbol: string; side: "BUY" | "SELL"; notional?: number; position_id?: number;
  stop_price?: number; take_profit?: number;
  /** SELL: quantity to sell, or percent of the open quantity; neither = the whole position */
  qty?: number; percent?: number;
}

export interface Position {
  id: number; symbol: string; strategy: string; side: string; status: string; qty: number; entry_price: number;
  entry_time: number; entry_fee: number; stop_price: number | null; take_profit: number | null; risk_amount: number;
  signal_id: number | null; last_price?: number | null; market_value?: number; unrealized_pnl?: number;
  unrealized_pct?: number; exit_price?: number | null; exit_time?: number | null; exit_fee?: number | null;
  exit_reason?: string | null; realized_pnl?: number | null; return_pct?: number | null; r_multiple?: number | null;
  /** true while no live price has arrived since (re)start: valued at the entry price */
  price_stale?: boolean; last_price_at?: number | null;
  /** closed rows created by a partial sell: id of the position they were sold from */
  partial_of?: number | null;
}

export interface Condition { name: string; met: boolean; weight: number; detail: string }

export interface Signal {
  id: number; symbol: string; timeframe: string; strategy: string; ts: number; created_at?: number;
  classification: "STRONG_BUY" | "BUY" | "NEUTRAL" | "SELL" | "STRONG_SELL"; score: number; price: number;
  source: string; indicators: Record<string, unknown>; conditions: Condition[]; explanation: string;
  risk_notes: string[]; status: string; status_reason: string | null;
}

export interface Analysis {
  symbol: string; available: boolean; reason?: string; price?: number; rsi?: number | null; macd?: number | null;
  macd_signal?: number | null; macd_hist?: number | null; ema_fast?: number | null; ema_mid?: number | null;
  ema_slow?: number | null; ema_trend?: number | null; atr?: number | null; atr_pct?: number | null;
  volatility?: number | null; volume_ratio?: number | null; adx?: number | null; roc?: number | null;
  bb_percent_b?: number | null; bb_bandwidth?: number | null; support?: number | null; resistance?: number | null;
  trend?: { state: string; strength: number | null; slope_pct: number | null; reason: string };
  bar_time?: number; source?: string; timeframe?: string; updated_at?: number;
}

export interface ScannerRow {
  symbol: string; ticker: Ticker | null; data_age_s: number | null; unavailable: string | null;
  analysis: Analysis; blocked: string | null;
}

export interface TradeStats {
  trades: number; wins: number; losses: number; win_rate: number | null; total_pnl: number; gross_profit: number;
  gross_loss: number; profit_factor: number | string | null; avg_return_pct: number | null; avg_win: number | null;
  avg_loss: number | null; reward_risk: number | null; expectancy: number | null; avg_r: number | null;
  max_consecutive_losses: number; current_consecutive_losses: number; fees: number;
}

export interface StrategyInfo {
  id: string; name: string; description: string; default_params: Record<string, number | boolean | string>;
  min_bars: number; enabled: boolean; trade: boolean; params: Record<string, number | boolean | string>;
  disabled_by_risk: string | null; open_positions: number; unrealized_pnl: number; stats: TradeStats;
  latest: { symbol: string; strategy: string; ts: number; classification: string; score: number; explanation: string; price: number; source: string }[];
}

export interface RiskEvent { id: number; ts: number; level: string; kind: string; message: string; action: string | null; details: Record<string, unknown> | null }

export interface LogEntry { id: number; ts: number; level: string; category: string; message: string; details: Record<string, unknown> | null }

export interface CandleResponse {
  symbol: string; timeframe: string; source: string; fetched_at: number;
  candles: { t: number; o: number; h: number; l: number; c: number; v: number; closed: boolean }[];
  indicators: Record<string, (number | null)[]>;
  levels: { supports: { price: number; touches: number }[]; resistances: { price: number; touches: number }[] };
}

export interface Snapshot { ts: number; equity: number; cash: number; positions_value: number; unrealized_pnl: number; realized_pnl: number; exposure_pct: number; drawdown_pct: number; drawdown_window_pct?: number }

export interface BacktestSegment {
  start: number; end: number; bars: number; signals: number; final_equity: number; return_pct: number;
  buy_and_hold_pct: number | null; max_drawdown_pct: number; fees_paid: number; stats: TradeStats;
  trades: Position[]; equity_curve: { t: number; equity: number; drawdown: number }[]; rejected_orders: Record<string, number>;
}

export interface Backtest {
  id: number; symbol: string; timeframe: string; strategy: string; params: Record<string, unknown>; source: string;
  bars: number; split_time: number; in_sample: BacktestSegment; out_of_sample: BacktestSegment;
  assumptions: Record<string, unknown>; disclaimer: string;
}

export interface BacktestSummary {
  id: number; created_at: number; symbol: string; timeframe: string; strategy: string; bars: number;
  in_sample: { return_pct: number; buy_and_hold_pct: number | null; max_drawdown_pct: number; trades: number; win_rate: number | null };
  out_of_sample: { return_pct: number; buy_and_hold_pct: number | null; max_drawdown_pct: number; trades: number; win_rate: number | null };
}

export class ApiError extends Error {
  constructor(public status: number, message: string, public body?: unknown) { super(message); }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let res: Response;
  try {
    res = await fetch(path, { headers: { "Content-Type": "application/json" }, ...init });
  } catch {
    throw new ApiError(0, "No se puede conectar con el backend: ¿está ORBITAL en marcha?");
  }
  if (!res.ok) {
    let msg = `HTTP ${res.status}`;
    let body: unknown;
    try {
      body = await res.json();
      const detail = (body as { detail?: unknown }).detail;
      msg = typeof detail === "string" ? detail
        : Array.isArray(detail) ? detail.map((d: { loc?: unknown[]; msg: string }) => `${(d.loc ?? []).filter((x) => x !== "body").join(".")}: ${d.msg}`).join("; ")
        : msg;
    } catch { /* non-JSON error */ }
    throw new ApiError(res.status, msg, body);
  }
  return res.json() as Promise<T>;
}

const q = (params: Record<string, string | number | undefined | null>) => {
  const s = new URLSearchParams();
  Object.entries(params).forEach(([k, v]) => { if (v !== undefined && v !== null && v !== "") s.set(k, String(v)); });
  const str = s.toString();
  return str ? `?${str}` : "";
};

export const api = {
  status: () => request<EngineStatus>("/api/status"),
  engine: (action: "start" | "stop" | "pause" | "resume" | "restart") => request<EngineStatus>(`/api/engine/${action}`, { method: "POST" }),
  scanner: () => request<ScannerRow[]>("/api/market/scanner"),
  candles: (symbol: string, timeframe: string, limit = 300) => request<CandleResponse>(`/api/market/candles${q({ symbol, timeframe, limit })}`),
  strategies: () => request<StrategyInfo[]>("/api/strategies"),
  updateStrategy: (id: string, body: Partial<{ enabled: boolean; trade: boolean; params: Record<string, number | boolean | string> }>) =>
    request<StrategyInfo[]>(`/api/strategies/${id}`, { method: "PUT", body: JSON.stringify(body) }),
  reenableStrategy: (id: string) => request(`/api/strategies/${id}/enable-trading`, { method: "POST" }),
  signals: (p: { limit?: number; symbol?: string; strategy?: string; classification?: string; before_id?: number } = {}) =>
    request<Signal[]>(`/api/signals${q(p)}`),
  account: () => request<Account>("/api/paper/account"),
  positions: () => request<Position[]>("/api/paper/positions"),
  closed: (limit = 500) => request<{ positions: Position[]; total?: number; stats: TradeStats }>(`/api/paper/closed${q({ limit })}`),
  trades: (limit = 500, before_id?: number) => request<{ id: number; position_id: number; symbol: string; strategy: string; side: string; qty: number; ref_price: number; fill_price: number; value: number; fee: number; slippage_cost: number; ts: number; reason: string }[]>(`/api/paper/trades${q({ limit, before_id })}`),
  orders: (limit = 100) => request<PaperOrder[]>(`/api/paper/orders${q({ limit })}`),
  placeOrder: (body: ManualOrderRequest) => request<PaperOrder>("/api/paper/orders", { method: "POST", body: JSON.stringify(body) }),
  reset: (initial_balance?: number) => request<Account>("/api/paper/reset", { method: "POST", body: JSON.stringify({ confirm: true, initial_balance }) }),
  risk: () => request<{
    trading_paused: boolean; pause_reason: string | null; paused_at: number | null; blocked_symbols: Record<string, string>;
    manual_pause: ManualPause | null; automatic_pause: AutomaticPause | null; acknowledgements: Record<string, number>;
    disabled_strategies: Record<string, string>; active_warnings: RiskEvent[]; limits: Record<string, number | boolean>;
    metrics: { equity: number; exposure_pct: number; drawdown_pct: number; peak_equity: number; open_positions: number;
      exposure_by_asset: Record<string, { value: number; pct: number }>; consecutive_losses: number;
      volatility: Record<string, { atr_pct: number | null; volatility: number | null }> };
    events: RiskEvent[];
  }>("/api/risk"),
  pauseTrading: (reason: string) => request("/api/risk/pause", { method: "POST", body: JSON.stringify({ reason }) }),
  /** "manual" lifts the user's pause; "automatic" acknowledges the rule-based pause. Never both at once. */
  resumeTrading: (scope: "manual" | "automatic" = "manual") => request<{ changed: boolean }>("/api/risk/resume", { method: "POST", body: JSON.stringify({ scope }) }),
  portfolio: (hours = 168) => request<{ snapshots: Snapshot[]; initial_balance: number }>(`/api/analytics/portfolio${q({ hours })}`),
  strategyCurves: () => request<{ curves: Record<string, { t: number; pnl: number }[]> }>("/api/analytics/strategies"),
  logs: (p: { limit?: number; level?: string; category?: string; before_id?: number } = {}) => request<LogEntry[]>(`/api/logs${q(p)}`),
  settings: () => request<{ settings: SettingsModel; timeframes: string[]; providers: string[]; strategies: Record<string, { id: string; name: string; default_params: Record<string, unknown> }> }>("/api/settings"),
  saveSettings: (s: SettingsModel) => request<{ settings: SettingsModel }>("/api/settings", { method: "PUT", body: JSON.stringify(s) }),
  backtests: () => request<BacktestSummary[]>("/api/backtests"),
  backtest: (id: number) => request<Backtest>(`/api/backtests/${id}`),
  runBacktest: (body: { symbol: string; timeframe: string; strategy: string; bars: number; oos_fraction: number }) =>
    request<Backtest>("/api/backtests", { method: "POST", body: JSON.stringify(body) }),
};

export interface SettingsModel {
  market: { symbols: string[]; primary_timeframe: string; analysis_timeframes: string[]; providers: string[]; history_bars: number;
    ticker_refresh_seconds: number; rest_poll_seconds: number; use_websocket: boolean; stale_after_seconds: number };
  strategies: Record<string, { enabled: boolean; trade: boolean; params: Record<string, number | boolean | string> }>;
  simulation: { initial_balance: number; fee_rate: number; slippage_bps: number; risk_per_trade_pct: number; stop_atr_multiple: number;
    take_profit_atr_multiple: number; min_signal_score: number; min_order_value: number };
  risk: { max_total_exposure_pct: number; max_position_pct: number; max_asset_exposure_pct: number; max_open_positions: number;
    max_drawdown_pct: number; max_consecutive_losses: number; max_volatility_pct: number; abnormal_move_pct: number;
    degradation_min_trades: number; degradation_min_win_rate: number; pause_on_limit: boolean };
  interface: { compact_tables: boolean; price_flash: boolean; default_chart_timeframe: string };
  autostart: boolean;
}
