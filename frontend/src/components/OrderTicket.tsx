import { useMemo, useRef, useState } from "react";
import { ApiError, api, newClientOrderId, type PaperOrder } from "../lib/api";
import { age, parseNum, price, qty, serverText, usd } from "../lib/format";
import { useLive } from "../lib/store";
import { Banner, Confirm } from "./ui";

/** Pure client-side checks. The backend re-validates everything and is the authority. */
export function validateOrder(input: { notional: string; stop: string; target: string }, ref: number | null) {
  const errors: Record<string, string> = {};
  const n = parseNum(input.notional) ?? Number.NaN;
  if (!Number.isFinite(n) || n <= 0) errors.notional = "Introduce un importe positivo en USDT.";
  else if (n > 1e9) errors.notional = "El importe es demasiado grande.";
  const stop = input.stop.trim() === "" ? null : (parseNum(input.stop) ?? Number.NaN);
  const target = input.target.trim() === "" ? null : (parseNum(input.target) ?? Number.NaN);
  if (stop !== null && (!Number.isFinite(stop) || stop <= 0)) errors.stop = "El stop debe ser un precio positivo.";
  else if (stop !== null && ref !== null && stop >= ref) errors.stop = "El stop debe estar por debajo del precio actual.";
  if (target !== null && (!Number.isFinite(target) || target <= 0)) errors.target = "El objetivo debe ser un precio positivo.";
  else if (target !== null && ref !== null && target <= ref) errors.target = "El objetivo debe estar por encima del precio actual.";
  return { errors, notional: n, stop, target, ok: Object.keys(errors).length === 0 };
}

/** Manual SIMULATED order entry. Nothing is ever sent to an exchange. */
export default function OrderTicket({ onDone }: { onDone?: (o: PaperOrder) => void }) {
  const { status, tickers, toast } = useLive();
  const symbols = status?.market.symbols ?? [];
  const [symbol, setSymbol] = useState<string>("");
  const sym = symbol || symbols[0] || "";
  const [notional, setNotional] = useState("100");
  const [stop, setStop] = useState("");
  const [target, setTarget] = useState("");
  const [touched, setTouched] = useState(false);
  const [confirm, setConfirm] = useState(false);
  const [busy, setBusy] = useState(false);
  const inFlight = useRef(false);   // synchronous double-submit guard (state updates are async)
  const [result, setResult] = useState<{ ok: boolean; text: string } | null>(null);
  const pendingId = useRef<string | null>(null);   // same id for retries of the same submission

  const t = sym ? tickers[sym] : undefined;
  const ref = t?.price ?? null;
  const ageS = t ? (Date.now() - t.received_at) / 1000 : null;
  const running = status?.state === "running" || status?.state === "paused";
  const v = useMemo(() => validateOrder({ notional, stop, target }, ref), [notional, stop, target, ref]);
  const blocked = !running ? "ORBITAL CORE no está en marcha: inícialo para recibir precios en vivo." : !ref ? `Todavía no hay precio en vivo para ${sym || "este activo"}.` : null;

  const open = () => {
    setTouched(true);
    setResult(null);
    if (!v.ok || blocked) return;
    pendingId.current = newClientOrderId();
    setConfirm(true);
  };

  const submit = async () => {
    if (inFlight.current || busy || !pendingId.current) return;
    inFlight.current = true;
    setBusy(true);
    try {
      const o = await api.placeOrder({
        client_order_id: pendingId.current, symbol: sym, side: "BUY", notional: v.notional,
        ...(v.stop !== null ? { stop_price: v.stop } : {}), ...(v.target !== null ? { take_profit: v.target } : {}),
      });
      pendingId.current = null;
      setConfirm(false);
      const text = `${o.duplicate ? "Ya ejecutada: " : ""}compra simulada de ${sym} ejecutada — posición #${o.position_id} con referencia ${price(o.ref_price)} (${o.price_source}).`;
      setResult({ ok: true, text });
      toast(text);
      onDone?.(o);
    } catch (e) {
      const err = e as ApiError;
      if (err.status === 0) {
        // network problem: keep the same client_order_id so "Retry" can never execute twice
        setResult({ ok: false, text: `${err.message} Puedes reintentar con seguridad: se reutiliza el mismo identificador de orden.` });
      } else {
        pendingId.current = null;
        setConfirm(false);
        setResult({ ok: false, text: `Orden rechazada: ${serverText(err.message)}` });
        toast(`Orden simulada rechazada: ${serverText(err.message)}`, "error");
      }
    } finally {
      inFlight.current = false;
      setBusy(false);
    }
  };

  const estQty = ref && v.ok ? v.notional / ref : null;
  return (
    <>
    <form className="order-ticket" onSubmit={(e) => { e.preventDefault(); open(); }} noValidate aria-label="Orden manual simulada">
      <div className="ticket-row">
        <div className="field">
          <label htmlFor="ot-sym">Activo</label>
          <select id="ot-sym" className="input mono" value={sym} onChange={(e) => setSymbol(e.target.value)}>
            {symbols.map((s) => <option key={s}>{s}</option>)}
          </select>
        </div>
        <div className="field">
          <label htmlFor="ot-notional">Importe (USDT)</label>
          <input id="ot-notional" className="input mono" inputMode="decimal" value={notional} onChange={(e) => setNotional(e.target.value)}
            aria-invalid={touched && !!v.errors.notional} aria-describedby="ot-notional-err" />
          {touched && v.errors.notional && <small id="ot-notional-err" className="field-error">{v.errors.notional}</small>}
        </div>
      </div>
      <div className="ticket-row">
        <div className="field">
          <label htmlFor="ot-stop">Stop (opcional)</label>
          <input id="ot-stop" className="input mono" inputMode="decimal" value={stop} onChange={(e) => setStop(e.target.value)} placeholder="—"
            aria-invalid={touched && !!v.errors.stop} aria-describedby="ot-stop-err" />
          {touched && v.errors.stop && <small id="ot-stop-err" className="field-error">{v.errors.stop}</small>}
        </div>
        <div className="field">
          <label htmlFor="ot-target">Objetivo (opcional)</label>
          <input id="ot-target" className="input mono" inputMode="decimal" value={target} onChange={(e) => setTarget(e.target.value)} placeholder="—"
            aria-invalid={touched && !!v.errors.target} aria-describedby="ot-target-err" />
          {touched && v.errors.target && <small id="ot-target-err" className="field-error">{v.errors.target}</small>}
        </div>
      </div>
      <div className="dim ticket-info">
        {ref ? <>Precio en vivo <b className="mono">{price(ref)}</b> · {t?.source} · actualizado hace {age(ageS)}{estQty ? <> · ≈ {qty(estQty)} {sym.split("/")[0]}</> : null}</> : "Esperando un precio en vivo…"}
      </div>
      {blocked && <Banner kind="warning">{blocked}</Banner>}
      {result && <div role={result.ok ? "status" : "alert"} className={`ticket-result ${result.ok ? "up" : "down"}`}>{result.text}</div>}
      <div className="toolbar">
        <button type="submit" className="btn primary" disabled={busy || !!blocked}>Revisar compra simulada…</button>
        <span className="dim" style={{ fontSize: 11.5 }}>Ejecución = precio en vivo + deslizamiento y comisión simulados. Se aplican los límites del motor de riesgo.</span>
      </div>
    </form>
    {/* The dialog lives OUTSIDE the form: its buttons must never trigger a new submission (new order id). */}
      {confirm && (
        <Confirm title="¿Enviar compra simulada?" confirmLabel={busy ? "Enviando…" : result && !result.ok ? "Reintentar" : "Enviar orden simulada"}
          onClose={() => { if (!busy) { setConfirm(false); pendingId.current = null; } }} onConfirm={submit}
          body={<>Solo fondos virtuales: no se envía ninguna orden real. La ejecución usa el último precio en vivo cuando el backend recibe la orden.</>}>
          <dl className="kv">
            <dt>Activo</dt><dd>{sym}</dd>
            <dt>Importe</dt><dd className="mono">{usd(v.notional)} USDT + comisión</dd>
            <dt>Precio de referencia ahora</dt><dd className="mono">{price(ref)}</dd>
            <dt>Stop / objetivo</dt><dd className="mono">{v.stop !== null ? price(v.stop) : "ninguno"} / {v.target !== null ? price(v.target) : "ninguno"}</dd>
          </dl>
          {result && !result.ok && <div role="alert" className="ticket-result down">{result.text}</div>}
        </Confirm>
      )}
    </>
  );
}
