import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { ApiError, api, type PaperOrder } from "../lib/api";
import OrderTicket, { validateOrder } from "./OrderTicket";
import { LoadState } from "./ui";

const toast = vi.fn();
let live: Record<string, unknown>;
vi.mock("../lib/store", () => ({ useLive: () => live }));

function ticker(symbol: string, price: number) {
  return { symbol, price, open_24h: null, high_24h: null, low_24h: null, change_pct: null, volume: null, quote_volume: null,
    source: "binance", ts: Date.now(), received_at: Date.now() };
}

beforeEach(() => {
  toast.mockReset();
  live = {
    status: { state: "running", market: { symbols: ["BTC/USDT", "ETH/USDT"] } },
    tickers: { "BTC/USDT": ticker("BTC/USDT", 100) },
    toast,
  };
});
afterEach(() => { cleanup(); vi.restoreAllMocks(); });

describe("validateOrder", () => {
  it("accepts a plain amount and optional empty stop/target", () => {
    const v = validateOrder({ notional: "250.5", stop: "", target: " " }, 100);
    expect(v.ok).toBe(true);
    expect(v.notional).toBe(250.5);
    expect(v.stop).toBeNull();
    expect(v.target).toBeNull();
  });
  it.each([["", "notional"], ["0", "notional"], ["-3", "notional"], ["abc", "notional"], ["Infinity", "notional"], ["1e10", "notional"]])(
    "rejects amount %s", (notional, field) => {
      expect(validateOrder({ notional, stop: "", target: "" }, 100).errors[field]).toBeTruthy();
    });
  it("requires stop below and target above the live price", () => {
    const v = validateOrder({ notional: "10", stop: "101", target: "99" }, 100);
    expect(v.errors.stop).toMatch(/por debajo/);
    expect(v.errors.target).toMatch(/por encima/);
    expect(validateOrder({ notional: "10", stop: "90", target: "110" }, 100).ok).toBe(true);
  });
});

describe("OrderTicket", () => {
  const filled: PaperOrder = { id: 1, client_order_id: "x", created_at: 1, symbol: "BTC/USDT", side: "BUY", notional: 100,
    position_id: 7, ref_price: 100, price_source: "binance", price_ts: 1, status: "filled", reason: "opened", request: {} };

  it("shows field errors and never calls the API for invalid input", async () => {
    const spy = vi.spyOn(api, "placeOrder");
    render(<OrderTicket />);
    fireEvent.change(screen.getByLabelText("Importe (USDT)"), { target: { value: "-1" } });
    fireEvent.click(screen.getByText("Revisar compra simulada…"));
    expect(screen.getByText("Introduce un importe positivo en USDT.")).toBeTruthy();
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(spy).not.toHaveBeenCalled();
  });

  it("is disabled with an honest message when the engine is stopped", () => {
    live.status = { state: "stopped", market: { symbols: ["BTC/USDT"] } };
    render(<OrderTicket />);
    expect((screen.getByText("Revisar compra simulada…") as HTMLButtonElement).disabled).toBe(true);
    expect(screen.getByText(/no está en marcha/)).toBeTruthy();
  });

  it("sends one order on double click and reports the real API result", async () => {
    let resolve!: (o: PaperOrder) => void;
    const spy = vi.spyOn(api, "placeOrder").mockImplementation(() => new Promise((r) => { resolve = r; }));
    const done = vi.fn();
    render(<OrderTicket onDone={done} />);
    fireEvent.click(screen.getByText("Revisar compra simulada…"));
    const confirm = screen.getByText("Enviar orden simulada");
    fireEvent.click(confirm);
    fireEvent.click(confirm);
    expect(spy).toHaveBeenCalledTimes(1);
    const body = spy.mock.calls[0][0];
    expect(body).toMatchObject({ symbol: "BTC/USDT", side: "BUY", notional: 100 });
    expect(body.client_order_id).toMatch(/^ui-[A-Za-z0-9]+$/);
    await act(async () => { resolve(filled); });
    expect(done).toHaveBeenCalledWith(filled);
    expect(screen.getByRole("status").textContent).toContain("posición #7");
  });

  it("sends one order when both clicks land in the same React batch", async () => {
    const spy = vi.spyOn(api, "placeOrder").mockResolvedValue(filled);
    render(<OrderTicket />);
    fireEvent.click(screen.getByText("Revisar compra simulada…"));
    const confirm = screen.getByText("Enviar orden simulada");
    await act(async () => { fireEvent.click(confirm); fireEvent.click(confirm); });   // state not yet re-rendered
    expect(spy).toHaveBeenCalledTimes(1);
  });

  it("reuses the same client_order_id when retrying after a network error", async () => {
    const spy = vi.spyOn(api, "placeOrder")
      .mockRejectedValueOnce(new ApiError(0, "No se puede conectar con el backend: ¿está ORBITAL en marcha?"))
      .mockResolvedValueOnce({ ...filled, duplicate: true });
    render(<OrderTicket />);
    fireEvent.click(screen.getByText("Revisar compra simulada…"));
    await act(async () => { fireEvent.click(screen.getByText("Enviar orden simulada")); });
    expect(screen.getAllByRole("alert")[0].textContent).toMatch(/reintentar con seguridad/);
    await act(async () => { fireEvent.click(screen.getByText("Reintentar")); });
    expect(spy).toHaveBeenCalledTimes(2);
    expect(spy.mock.calls[1][0].client_order_id).toBe(spy.mock.calls[0][0].client_order_id);
    expect(screen.getByRole("status").textContent).toContain("Ya ejecutada");
  });

  it("shows the backend rejection reason", async () => {
    vi.spyOn(api, "placeOrder").mockRejectedValueOnce(new ApiError(409, "risk engine: Manual pause: paused manually: holiday"));
    render(<OrderTicket />);
    fireEvent.click(screen.getByText("Revisar compra simulada…"));
    await act(async () => { fireEvent.click(screen.getByText("Enviar orden simulada")); });
    expect(screen.getByRole("alert").textContent).toContain("Motor de riesgo: Pausa manual: en pausa manual: holiday");
    expect(toast).toHaveBeenCalledWith(expect.stringContaining("rechazada"), "error");
  });
});

describe("LoadState", () => {
  it("turns a failed load into a visible, retryable error", () => {
    const retry = vi.fn();
    render(<LoadState error="HTTP 500" onRetry={retry} />);
    expect(screen.getByRole("alert").textContent).toContain("HTTP 500");
    fireEvent.click(screen.getByText("Reintentar"));
    expect(retry).toHaveBeenCalled();
  });
  it("is a skeleton while loading", () => {
    const { container } = render(<LoadState />);
    expect(container.querySelector("[role=alert]")).toBeNull();
  });
});
