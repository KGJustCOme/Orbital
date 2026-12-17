// Number / time formatting (Spanish conventions: 1.234,56 and dd/mm/aaaa). Missing values render as an
// explicit em dash, never as zero. Only the DISPLAY changes: API values and stored data stay untouched.

export const NA = "—";
export const LOCALE = "es-ES";

// es-ES does not group 4-digit numbers by default (9936,49); financial tables read better as 9.936,49.
const fmt = (x: number, o: Intl.NumberFormatOptions) =>
  x.toLocaleString(LOCALE, { useGrouping: "always", ...o } as Intl.NumberFormatOptions);

/** Parse a number typed by the user: accepts "1234.5", "1234,5" and "1.234,5". null when invalid. */
export function parseNum(raw: string): number | null {
  let t = raw.trim().replace(/\s/g, "");
  if (!t) return null;
  if (t.includes(",")) t = t.replace(/\./g, "").replace(",", ".");   // Spanish: dots group, comma is decimal
  if (!/^[+-]?(\d+\.?\d*|\.\d+)(e[+-]?\d+)?$/i.test(t)) return null;
  const n = Number(t);
  return Number.isFinite(n) ? n : null;
}

export function isNum(x: unknown): x is number {
  return typeof x === "number" && Number.isFinite(x);
}

/** Price with precision that adapts to magnitude (BTC 45,123.45 vs DOGE 0.045123). */
export function price(x: number | null | undefined): string {
  if (!isNum(x)) return NA;
  const a = Math.abs(x);
  const d = a >= 1000 ? 2 : a >= 100 ? 3 : a >= 1 ? 4 : a >= 0.01 ? 5 : 7;
  return fmt(x, { minimumFractionDigits: d, maximumFractionDigits: d });
}

export function usd(x: number | null | undefined, digits = 2): string {
  if (!isNum(x)) return NA;
  return fmt(x, { minimumFractionDigits: digits, maximumFractionDigits: digits });
}

export function signedUsd(x: number | null | undefined, digits = 2): string {
  if (!isNum(x)) return NA;
  return (x > 0 ? "+" : x < 0 ? "−" : "") + usd(Math.abs(x), digits);
}

export function pct(x: number | null | undefined, digits = 2, signed = true): string {
  if (!isNum(x)) return NA;
  const s = signed ? (x > 0 ? "+" : x < 0 ? "−" : "") : x < 0 ? "−" : "";
  return `${s}${fmt(Math.abs(x), { minimumFractionDigits: digits, maximumFractionDigits: digits })} %`;
}

export function num(x: number | null | undefined, digits = 2): string {
  if (!isNum(x)) return NA;
  return fmt(x, { minimumFractionDigits: digits, maximumFractionDigits: digits });
}

export function qty(x: number | null | undefined): string {
  if (!isNum(x)) return NA;
  const a = Math.abs(x);
  return fmt(x, { maximumFractionDigits: a >= 1000 ? 2 : a >= 1 ? 4 : 8 });
}

export function compact(x: number | null | undefined): string {
  if (!isNum(x)) return NA;
  return Intl.NumberFormat(LOCALE, { notation: "compact", maximumFractionDigits: 2 }).format(x);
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
  return `${pad(d.getDate())}/${pad(d.getMonth() + 1)}/${d.getFullYear()} ${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

export function age(seconds: number | null | undefined): string {
  if (!isNum(seconds)) return NA;
  if (seconds < 1) return "<1 s";
  if (seconds < 60) return `${Math.round(seconds)} s`;
  if (seconds < 3600) return `${Math.round(seconds / 60)} min`;
  return `${fmt(seconds / 3600, { maximumFractionDigits: 1 })} h`;
}

export function duration(seconds: number): string {
  const h = Math.floor(seconds / 3600), m = Math.floor((seconds % 3600) / 60), s = Math.floor(seconds % 60);
  return h ? `${h}h ${pad(m)}m` : `${m}m ${pad(s)}s`;
}

export function strategyName(id: string): string {
  return ({ ma_crossover: "Cruce de medias", rsi_momentum: "Momento RSI", macd_trend: "Tendencia MACD",
    bollinger: "Bandas de Bollinger", multi_confirmation: "Confirmación múltiple", manual: "Orden manual" } as Record<string, string>)[id]
    ?? id.replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase());
}

export function label(s: string | null | undefined): string {
  return s ? s.replace(/_/g, " ").toLowerCase() : NA;
}

// ---------------------------------------------------------------------------------------------------
// Server texts. The API, the database and the log files keep their English messages (they are part of
// the contract and of the audit trail); the INTERFACE shows them in Spanish. Unknown messages are shown
// unchanged — never guessed. The original text stays available as a tooltip where it is displayed.

const EXIT_REASONS: Record<string, string> = {
  "stop-loss": "stop-loss", "take-profit": "objetivo alcanzado", "exit signal": "señal de salida",
  "manual close": "cierre manual", "manual partial sell": "venta parcial manual", "account reset": "reinicio de cuenta",
  "manual paper order": "orden manual simulada", "entry signal": "señal de entrada",
};

export function exitReason(r: string | null | undefined): string {
  if (!r) return NA;
  return EXIT_REASONS[r] ?? serverText(r);
}

const CHECKS: Record<string, string> = {
  "Manual pause": "Pausa manual", "Automatic pause": "Pausa automática", "Strategy enabled": "Estrategia activa",
  "Symbol tradeable": "Activo operable", "Open position limit": "Límite de posiciones abiertas",
  "Volatility within limit": "Volatilidad dentro del límite", "Portfolio exposure room": "Margen de exposición de la cartera",
  "Asset concentration room": "Margen de concentración por activo",
};

type Rule = [RegExp, (...m: string[]) => string];
const RULES: Rule[] = [
  [/^opened simulated position #(\d+)$/, (_, id) => `Posición simulada #${id} abierta`],
  [/^closed simulated position #(\d+)$/, (_, id) => `Posición simulada #${id} cerrada`],
  [/^sold (\S+) (\S+) of simulated position #(\d+) \(closed part #(\d+)\); (\S+) remain open$/,
    (_, q, s, id, part, rest) => `Vendidos ${q} ${s} de la posición simulada #${id} (parte cerrada #${part}); quedan ${rest} abiertos`],
  [/^no open simulated position #(\d+)$/, (_, id) => `No hay ninguna posición simulada abierta con el número #${id}`],
  [/^position #(\d+) is (\S+), not (\S+)$/, (_, id, a, b) => `La posición #${id} es de ${a}, no de ${b}`],
  [/^quantity must be a positive number$/, () => "La cantidad debe ser un número positivo"],
  [/^quantity (\S+) exceeds the open quantity (\S+) of position #(\d+)$/,
    (_, q, o, id) => `La cantidad ${q} supera la cantidad abierta ${o} de la posición #${id}`],
  [/^sell value (\S+) is below the minimum order value (\S+) USDT$/,
    (_, v, m) => `El valor de la venta (${v}) es inferior al mínimo por orden (${m} USDT)`],
  [/^the remaining (\S+) (\S+) would be worth less than the minimum order value \((\S+) USDT\); sell 100% instead$/,
    (_, q, s, m) => `Quedarían ${q} ${s}, por debajo del mínimo por orden (${m} USDT); vende el 100 %`],
  [/^market data service is not running; start ORBITAL CORE$/, () => "El servicio de datos de mercado no está en marcha; inicia ORBITAL CORE"],
  [/^no market price available for (\S+)$/, (_, s) => `No hay precio de mercado disponible para ${s}`],
  [/^market price for (\S+) is stale \((\d+)s old, limit (\d+)s\)$/,
    (_, s, a, l) => `El precio de ${s} está desactualizado (${a} s de antigüedad, límite ${l} s)`],
  [/^invalid reference price$/, () => "Precio de referencia no válido"],
  [/^order value must be a positive number$/, () => "El importe debe ser un número positivo"],
  [/^order value (\S+) below minimum (\S+)$/, (_, v, m) => `El importe ${v} es inferior al mínimo ${m}`],
  [/^order value (\S+) exceeds the risk allowance (\S+)$/, (_, v, m) => `El importe ${v} supera lo que permite el riesgo (${m})`],
  [/^insufficient simulated cash: (.*)$/, (_, r) => `Efectivo simulado insuficiente: ${r.replace("need", "se necesitan").replace("incl. fee", "comisión incluida").replace("available", "disponible")}`],
  [/^position already open for (\S+) \/ (\S+)$/, (_, s, st) => `Ya hay una posición abierta para ${s} / ${strategyName(st)}`],
  [/^stop (\S+) must be above 0 and below the fill price (\S+)$/, (_, s, f) => `El stop ${s} debe ser mayor que 0 y menor que el precio de ejecución ${f}`],
  [/^take-profit (\S+) must be above the fill price (\S+)$/, (_, t, f) => `El objetivo ${t} debe ser mayor que el precio de ejecución ${f}`],
  [/^risk engine: (.*)$/, (_, r) => `Motor de riesgo: ${riskChecks(r)}`],
  [/^Simulated trading paused manually: (.*)$/, (_, r) => `Operativa simulada en pausa manual: ${r}`],
  [/^Simulated trading paused automatically: (.*)$/, (_, r) => `Operativa simulada en pausa automática: ${pauseReason(r)}`],
  [/^Manual pause lifted by (\S+) \(was: (.*)\)$/, (_, by, r) => `Pausa manual retirada por ${by === "user" ? "el usuario" : by} (motivo: ${r})`],
  [/^Automatic pause acknowledged by (\S+) \(was: (.*)\)$/, (_, by, r) => `Pausa automática reconocida por ${by === "user" ? "el usuario" : by} (motivo: ${pauseReason(r)})`],
  [/^Simulated drawdown (\S+)% reached limit (\S+)%$/, (_, d, l) => `La caída simulada (${d} %) ha alcanzado el límite (${l} %)`],
  [/^Simulated drawdown (\S+)% is at 70% of the limit$/, (_, d) => `La caída simulada (${d} %) está al 70 % del límite`],
  [/^(\d+) consecutive simulated losses$/, (_, n) => `${n} pérdidas simuladas consecutivas`],
  [/^Strategy (\S+) re-enabled for simulated trading$/, (_, s) => `Estrategia ${strategyName(s)} reactivada para la operativa simulada`],
  [/^Strategy (\S+) degraded: (.*)$/, (_, s, r) => `Estrategia ${strategyName(s)} degradada: ${r.replace("win rate", "tasa de acierto").replace("over", "en").replace("recent trades", "operaciones recientes").replace("expectancy", "esperanza")}`],
  [/^(\S+): new simulated entries blocked \((.*)\)$/, (_, s, r) => `${s}: nuevas entradas simuladas bloqueadas (${marketReason(r)})`],
  [/^(\S+): market conditions normal again \(was: (.*)\)$/, (_, s, r) => `${s}: condiciones de mercado normales de nuevo (antes: ${marketReason(r)})`],
  [/^Simulated trading remains paused after restart: (.*)$/, (_, r) => `La operativa simulada sigue en pausa tras el reinicio: ${pauseReason(r)}`],
  [/^Simulated account reset to (\S+) USDT \(history retained\)$/, (_, b) => `Cuenta simulada reiniciada con ${b} USDT (historial conservado)`],
  [/^ORBITAL CORE stopped safely \(state persisted\)$/, () => "ORBITAL CORE detenido de forma segura (estado guardado)"],
  [/^ORBITAL CORE resumed$/, () => "ORBITAL CORE reanudado"],
  [/^ORBITAL CORE restarting$/, () => "ORBITAL CORE reiniciándose"],
  [/^ORBITAL CORE (\S+) starting$/, (_, v) => `ORBITAL CORE ${v} iniciándose`],
  [/^ORBITAL CORE running: (\d+) assets, (\d+) strategies, timeframe (\S+), provider (\S+)$/,
    (_, a, s, tf, p) => `ORBITAL CORE en marcha: ${a} activos, ${s} estrategias, temporalidad ${tf}, proveedor ${p}`],
  [/^Manual (BUY|SELL) (\S+) rejected: (.*)$/, (_, side, s, r) => `${side === "BUY" ? "Compra" : "Venta"} manual de ${s} rechazada: ${serverText(r)}`],
  [/^Internal error \(reference (\S+)\)\. See logs\/orbital\.log\.$/, (_, id) => `Error interno (referencia ${id}). Consulta logs/orbital.log.`],
];

function pauseReason(r: string): string {
  return r.replace(/^(\d+) consecutive losses >= (\d+)$/, "$1 pérdidas consecutivas (límite $2)")
    .replace(/^max drawdown (\S+)% >= (\S+)%$/, "caída máxima $1 % (límite $2 %)");
}

function marketReason(r: string): string {
  return r.replace("stale or missing market data", "datos de mercado ausentes o desactualizados")
    .replace(/market data is (\d+)s old/, "datos de mercado con $1 s de antigüedad")
    .replace(/abnormal (\S+)% move in one bar/, "movimiento anómalo de $1 % en una vela")
    .replace(/volatility ATR (\S+)% above (\S+)%/, "volatilidad ATR $1 % por encima de $2 %");
}

function riskChecks(r: string): string {
  return r.split("; ").map((part) => {
    const i = part.indexOf(": ");
    if (i < 0) return part;
    const name = part.slice(0, i);
    const detail = part.slice(i + 2)
      .replace(/^paused manually: /, "en pausa manual: ").replace(/^paused automatically: (.*)$/, (_, x) => `en pausa automática: ${pauseReason(x)}`)
      .replace(/^(\S+)% used of (\S+)%$/, "$1 % usado de $2 %");
    return `${CHECKS[name] ?? name}: ${detail}`;
  }).join("; ");
}

/** Spanish rendering of a known server message; unknown messages are returned unchanged. */
export function serverText(msg: string | null | undefined): string {
  if (!msg) return NA;
  for (const [re, f] of RULES) {
    const m = msg.match(re);
    if (m) return f(...m);
  }
  return msg;
}
