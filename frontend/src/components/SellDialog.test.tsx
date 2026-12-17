import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { ApiError, api, type PaperOrder, type Position } from "../lib/api";
import SellDialog, { validateSell } from "./SellDialog";

const toast = vi.fn();
let live: Record<string, unknown>;
vi.mock("../lib/store", () => ({ useLive: () => live }));

const pos = {
  id: 7, symbol: "BTC/USDT", strategy: "manual", side: "LONG", status: "open", qty: 2, entry_price: 100, entry_time: 1,
  entry_fee: 0.2, stop_price: null, take_profit: null, risk_amount: 200, signal_id: null, last_price: 110,
} as unknown as Position;

const filled = (extra: Partial<PaperOrder> = {}) => ({
  id: 1, client_order_id: "x", created_at: 1, symbol: "BTC/USDT", side: "SELL", notional: null, position_id: 7,
  ref_price: 110, price_source: "binance", price_ts: 1, status: "filled",
  reason: "sold 0.5 BTC/USDT of simulated position #7 (closed part #9); 1.5 remain open", request: {}, partial: true, ...extra,
}) as unknown as PaperOrder;

beforeEach(() => {
  toast.mockReset();
  live = { tickers: { "BTC/USDT": { symbol: "BTC/USDT", price: 110, received_at: Date.now() } }, toast };
});
afterEach(() => { cleanup(); vi.restoreAllMocks(); });

describe("validateSell", () => {
  it("computes partial and full quantities", () => {
    expect(validateSell("percent", "25", 2)).toMatchObject({ ok: true, qty: 0.5, full: false, percent: 25 });
    expect(validateSell("percent", "100", 2)).toMatchObject({ ok: true, qty: 2, full: true });
    expect(validateSell("qty", "1,5", 2)).toMatchObject({ ok: true, qty: 1.5, full: false });   // decimal comma
    expect(validateSell("qty", "2", 2)).toMatchObject({ ok: true, full: true });
  });
  it.each([["percent", "0"], ["percent", "-5"], ["percent", "101"], ["percent", "abc"], ["qty", "0"], ["qty", "2.5"], ["qty", ""]] as const)(
    "rejects %s %s", (mode, raw) => {
      const v = validateSell(mode, raw, 2);
      expect(v.ok).toBe(false);
      expect(v.error).toBeTruthy();
    });
});

describe("SellDialog", () => {
  it("sends a 25 % partial sell once and reports the result in Spanish", async () => {
    const spy = vi.spyOn(api, "placeOrder").mockResolvedValue(filled());
    const done = vi.fn(), close = vi.fn();
    render(<SellDialog position={pos} onClose={close} onDone={done} />);
    fireEvent.click(screen.getByText("25 %"));
    expect(screen.getByText(/Cierre parcial · quedarán 1,5 BTC/)).toBeTruthy();
    const confirm = screen.getByText("Vender parcialmente");
    await act(async () => { fireEvent.click(confirm); fireEvent.click(confirm); });   // double click
    expect(spy).toHaveBeenCalledTimes(1);
    expect(spy.mock.calls[0][0]).toMatchObject({ side: "SELL", position_id: 7, percent: 25 });
    expect(toast).toHaveBeenCalledWith(expect.stringContaining("parte cerrada #9"));
    expect(done).toHaveBeenCalled();
    expect(close).toHaveBeenCalled();
  });

  it("sends a full close without qty/percent", async () => {
    const spy = vi.spyOn(api, "placeOrder").mockResolvedValue(filled({ partial: false, reason: "closed simulated position #7" }));
    render(<SellDialog position={pos} onClose={vi.fn()} />);
    expect(screen.getByText("Cierre total de la posición")).toBeTruthy();
    await act(async () => { fireEvent.click(screen.getByText("Vender todo")); });
    const body = spy.mock.calls[0][0];
    expect(body.percent).toBeUndefined();
    expect(body.qty).toBeUndefined();
    expect(toast).toHaveBeenCalledWith("Posición simulada #7 cerrada");
  });

  it("reuses the same order id after a network error", async () => {
    const spy = vi.spyOn(api, "placeOrder")
      .mockRejectedValueOnce(new ApiError(0, "No se puede conectar con el backend: ¿está ORBITAL en marcha?"))
      .mockResolvedValueOnce(filled());
    render(<SellDialog position={pos} onClose={vi.fn()} />);
    fireEvent.click(screen.getByText("50 %"));
    await act(async () => { fireEvent.click(screen.getByText("Vender parcialmente")); });
    expect(screen.getByRole("alert").textContent).toMatch(/reintentar con seguridad/);
    await act(async () => { fireEvent.click(screen.getByText("Reintentar")); });
    expect(spy).toHaveBeenCalledTimes(2);
    expect(spy.mock.calls[1][0].client_order_id).toBe(spy.mock.calls[0][0].client_order_id);
  });

  it("blocks invalid input and shows a translated rejection", async () => {
    const spy = vi.spyOn(api, "placeOrder").mockRejectedValueOnce(new ApiError(409, "quantity 5 exceeds the open quantity 2 of position #7"));
    render(<SellDialog position={pos} onClose={vi.fn()} />);
    fireEvent.change(screen.getByLabelText("Porcentaje (%)"), { target: { value: "150" } });
    expect(screen.getByText("El porcentaje no puede superar el 100 %.")).toBeTruthy();
    await act(async () => { fireEvent.click(screen.getByText("Vender parcialmente")); });
    expect(spy).not.toHaveBeenCalled();
    fireEvent.change(screen.getByLabelText("Porcentaje (%)"), { target: { value: "50" } });
    await act(async () => { fireEvent.click(screen.getByText("Vender parcialmente")); });
    expect(screen.getByRole("alert").textContent).toBe("Venta rechazada: La cantidad 5 supera la cantidad abierta 2 de la posición #7");
  });
});
