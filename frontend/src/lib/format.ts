// Number / time formatting. Missing values render as an explicit em dash, never as zero.

export const NA = "—";

export function isNum(x: unknown): x is number {
  return typeof x === "number" && Number.isFinite(x);
}

/** Price with precision that adapts to magnitude (BTC 45,123.45 vs DOGE 0.045123). */
export function price(x: number | null | undefined): string {
  if (!isNum(x)) return NA;
  const a = Math.abs(x);
  const d = a >= 1000 ? 2 : a >= 100 ? 3 : a >= 1 ? 4 : a >= 0.01 ? 5 : 7;
  return x.toLocaleString("en-US", { minimumFractionDigits: d, maximumFractionDigits: d });
}

export function usd(x: number | null | undefined, digits = 2): string {
  if (!isNum(x)) return NA;
  return x.toLocaleString("en-US", { minimumFractionDigits: digits, maximumFractionDigits: digits });
}

export function signedUsd(x: number | null | undefined, digits = 2): string {
  if (!isNum(x)) return NA;
  return (x > 0 ? "+" : x < 0 ? "−" : "") + usd(Math.abs(x), digits);
}

export function pct(x: number | null | undefined, digits = 2, signed = true): string {
  if (!isNum(x)) return NA;
  const s = signed ? (x > 0 ? "+" : x < 0 ? "−" : "") : x < 0 ? "−" : "";
  return `${s}${Math.abs(x).toFixed(digits)}%`;
}

export function num(x: number | null | undefined, digits = 2): string {
  if (!isNum(x)) return NA;
  return x.toLocaleString("en-US", { minimumFractionDigits: digits, maximumFractionDigits: digits });
}

export function qty(x: number | null | undefined): string {
  if (!isNum(x)) return NA;
  const a = Math.abs(x);
  return x.toLocaleString("en-US", { maximumFractionDigits: a >= 1000 ? 2 : a >= 1 ? 4 : 8 });
}

export function compact(x: number | null | undefined): string {
  if (!isNum(x)) return NA;
  return Intl.NumberFormat("en-US", { notation: "compact", maximumFractionDigits: 2 }).format(x);
}

export function tone(x: number | null | undefined): string {
  if (!isNum(x) || x === 0) return "";
  return x > 0 ? "up" : "down";
}

const pad = (n: number) => String(n).padStart(2, "0");

export function time(ms: number | null | undefined): string {
  if (!isNum(ms)) return NA;
  const d = new Date(ms);
  return `${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`;
}

export function dateTime(ms: number | null | undefined): string {
  if (!isNum(ms)) return NA;
  const d = new Date(ms);
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

export function age(seconds: number | null | undefined): string {
  if (!isNum(seconds)) return NA;
  if (seconds < 1) return "<1s";
  if (seconds < 60) return `${Math.round(seconds)}s`;
  if (seconds < 3600) return `${Math.round(seconds / 60)}m`;
  return `${(seconds / 3600).toFixed(1)}h`;
}

export function duration(seconds: number): string {
  const h = Math.floor(seconds / 3600), m = Math.floor((seconds % 3600) / 60), s = Math.floor(seconds % 60);
  return h ? `${h}h ${pad(m)}m` : `${m}m ${pad(s)}s`;
}

export function strategyName(id: string): string {
  return ({ ma_crossover: "MA Crossover", rsi_momentum: "RSI Momentum", macd_trend: "MACD Trend",
    bollinger: "Bollinger Bands", multi_confirmation: "Multi-Confirmation" } as Record<string, string>)[id]
    ?? id.replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase());
}

export function label(s: string | null | undefined): string {
  return s ? s.replace(/_/g, " ").toLowerCase() : NA;
}
