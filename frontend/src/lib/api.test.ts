import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiError, api, newClientOrderId } from "./api";

function respond(status: number, body: unknown) {
  return vi.fn().mockResolvedValue(new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } }));
}

afterEach(() => vi.unstubAllGlobals());

describe("api error handling", () => {
  it("surfaces a business rejection (409) with the backend reason and body", async () => {
    vi.stubGlobal("fetch", respond(409, { detail: "insufficient simulated cash", order: { status: "rejected" } }));
    const err = await api.placeOrder({ client_order_id: "ui-abcdefgh", symbol: "BTC/USDT", side: "BUY", notional: 1 }).catch((e) => e);
    expect(err).toBeInstanceOf(ApiError);
    expect(err.status).toBe(409);
    expect(err.message).toBe("insufficient simulated cash");
    expect((err.body as { order: { status: string } }).order.status).toBe("rejected");
  });

  it("joins validation errors (422) without the 'body' prefix", async () => {
    vi.stubGlobal("fetch", respond(422, { detail: [{ loc: ["body", "notional"], msg: "Input should be greater than 0" }] }));
    const err = await api.orders().catch((e) => e);
    expect(err.message).toBe("notional: Input should be greater than 0");
  });

  it("reports an unreachable backend as status 0", async () => {
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new TypeError("Failed to fetch")));
    const err = await api.account().catch((e) => e);
    expect(err.status).toBe(0);
    expect(err.message).toMatch(/No se puede conectar/);
  });

  it("keeps a generic message for non-JSON errors", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response("<html>bad gateway</html>", { status: 502 })));
    const err = await api.account().catch((e) => e);
    expect(err.message).toBe("HTTP 502");
  });

  it("sends trade pagination parameters", async () => {
    const f = respond(200, []);
    vi.stubGlobal("fetch", f);
    await api.trades(50, 123);
    expect(f.mock.calls[0][0]).toBe("/api/paper/trades?limit=50&before_id=123");
  });
});

describe("newClientOrderId", () => {
  it("matches the backend pattern and is unique", () => {
    const ids = new Set(Array.from({ length: 200 }, newClientOrderId));
    expect(ids.size).toBe(200);
    for (const id of ids) expect(id).toMatch(/^[A-Za-z0-9_-]{8,64}$/);
  });
});
