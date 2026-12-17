import { useMemo, useRef, useState } from "react";
import { ApiError, api, newClientOrderId, type PaperOrder, type Position } from "../lib/api";
import { parseNum, price, qty as fmtQty, serverText, signedUsd, strategyName, tone, usd } from "../lib/format";
import { useLive } from "../lib/store";
import { Confirm } from "./ui";

export type SellMode = "percent" | "qty";

/** Relative tolerance under which a quantity counts as the whole position (same rule as the backend). */
const FULL_RTOL = 1e-9;

/** Pure client-side checks for a (partial) sell. The backend re-validates and is the authority. */
export function validateSell(mode: SellMode, raw: string, available: number) {
  const v = parseNum(raw);
  let error: string | null = null;
  let q: number | null = null;
  if (v === null || v <= 0) error = mode === "percent" ? "Introduce un porcentaje mayor que 0." : "Introduce una cantidad mayor que 0.";
  else if (mode === "percent" && v > 100) error = "El porcentaje no puede superar el 100 %.";
  else {
    q = mode === "percent" ? (available * v) / 100 : v;
    if (q > available * (1 + FULL_RTOL)) { error = `No puedes vender más de lo disponible (${fmtQty(available)}).`; q = null; }
  }
  const full = q !== null && q >= available * (1 - FULL_RTOL);
  return { ok: error === null, error, qty: q, full, percent: mode === "percent" ? v : null };
}

/** Sell all or part of an open SIMULATED position. Nothing is ever sent to an exchange. */
export default function SellDialog({ position, onClose, onDone }: {
  position: Position; onClose: () => void; onDone?: (o: PaperOrder) => void;
}) {
  const { tickers, toast } = useLive();
  const [mode, setMode] = useState<SellMode>("percent");
  const [value, setValue] = useState("100");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const pendingId = useRef<string | null>(null);   // reused for retries after a network error
  const inFlight = useRef(false);                  // synchronous double-submit guard (state updates are async)
  const ref = tickers[position.symbol]?.price ?? position.last_price ?? null;
  const base = position.symbol.split("/")[0];
  const v = useMemo(() => validateSell(mode, value, position.qty), [mode, value, position.qty]);
  const estValue = v.qty !== null && ref ? v.qty * ref : null;
  const estPnl = v.qty !== null && ref ? v.qty * ref - (v.qty / position.qty) * ((position.qty * position.entry_price) + position.entry_fee) : null;

  const pick = (p: number) => { setMode("percent"); setValue(String(p)); setError(null); pendingId.current = null; };

  const submit = async () => {
    if (inFlight.current || busy || !v.ok || v.qty === null) return;
    inFlight.current = true;
    pendingId.current ??= newClientOrderId();
    setBusy(true);
    setError(null);
    try {
      const body = v.full ? {} : mode === "percent" ? { percent: v.percent! } : { qty: v.qty };
      const o = await api.placeOrder({ client_order_id: pendingId.current, symbol: position.symbol, side: "SELL",
        position_id: position.id, ...body });
      pendingId.current = null;
      toast(`${o.duplicate ? "Ya ejecutada: " : ""}${serverText(o.reason)}`);
      onDone?.(o);
      onClose();
    } catch (e) {
      const err = e as ApiError;
      if (err.status === 0) setError(`${err.message} Puedes reintentar con seguridad: se reutiliza el mismo identificador de orden.`);
      else { pendingId.current = null; setError(`Venta rechazada: ${serverText(err.message)}`); }
    } finally {
      inFlight.current = false;
      setBusy(false);
    }
  };

  return (
    <Confirm title={`Vender posición simulada #${position.id}`} danger
      confirmLabel={busy ? "Enviando…" : error && pendingId.current ? "Reintentar" : v.full ? "Vender todo" : "Vender parcialmente"}
      onClose={() => { if (!busy) onClose(); }} onConfirm={submit}
      body={<>Venta simulada de {position.symbol} ({strategyName(position.strategy)}) al último precio en vivo, con deslizamiento y comisión simulados. Solo fondos virtuales.</>}>
      <div className="toolbar" role="group" aria-label="Porcentaje rápido" style={{ marginBottom: 10 }}>
        {[25, 50, 75, 100].map((p) => (
          <button key={p} type="button" className={`btn sm ${mode === "percent" && parseNum(value) === p ? "primary" : "ghost"}`}
            aria-pressed={mode === "percent" && parseNum(value) === p} onClick={() => pick(p)}>{p} %</button>))}
      </div>
      <div className="ticket-row">
        <div className="field">
          <label htmlFor="sd-mode">Vender por</label>
          <select id="sd-mode" className="input" value={mode} onChange={(e) => { setMode(e.target.value as SellMode); setValue(e.target.value === "percent" ? "100" : String(position.qty)); pendingId.current = null; }}>
            <option value="percent">Porcentaje</option>
            <option value="qty">Cantidad ({base})</option>
          </select>
        </div>
        <div className="field">
          <label htmlFor="sd-value">{mode === "percent" ? "Porcentaje (%)" : `Cantidad (${base})`}</label>
          <input id="sd-value" className="input mono" inputMode="decimal" value={value}
            onChange={(e) => { setValue(e.target.value); pendingId.current = null; }}
            aria-invalid={!v.ok} aria-describedby="sd-err" />
          {v.error && <small id="sd-err" className="field-error">{v.error}</small>}
        </div>
      </div>
      <dl className="kv">
        <dt>Disponible</dt><dd className="mono">{fmtQty(position.qty)} {base}</dd>
        <dt>A vender</dt><dd className="mono">{v.qty !== null ? `${fmtQty(v.qty)} ${base}` : "—"}</dd>
        <dt>Valor estimado</dt><dd className="mono">{estValue !== null ? `≈ ${usd(estValue)} USDT` : "—"}</dd>
        <dt>Resultado estimado</dt><dd className={`mono ${tone(estPnl)}`}>{estPnl !== null ? `≈ ${signedUsd(estPnl)} USDT (antes de la comisión de salida)` : "—"}</dd>
        <dt>Tipo de cierre</dt><dd>{!v.ok ? "—" : v.full ? "Cierre total de la posición" : `Cierre parcial · quedarán ${fmtQty(position.qty - (v.qty ?? 0))} ${base}`}</dd>
        <dt>Precio de referencia</dt><dd className="mono">{price(ref)}{position.price_stale ? " (aún sin precio en vivo)" : ""}</dd>
      </dl>
      {error && <div role="alert" className="ticket-result down">{error}</div>}
    </Confirm>
  );
}
