import { describe, expect, it } from "vitest";
import { NA, age, dateTime, parseNum, pct, price, qty, signedUsd, strategyName, tone, usd } from "./format";

describe("format", () => {
  it("never renders missing values as zero", () => {
    for (const f of [price, (x: number | null) => pct(x), (x: number | null) => signedUsd(x)]) {
      expect(f(null)).toBe(NA);
      expect(f(Number.NaN)).toBe(NA);
    }
    expect(age(null)).toBe(NA);
  });
  it("adapts price precision to magnitude (Spanish separators)", () => {
    expect(price(45123.456)).toBe("45.123,46");
    expect(price(1.23456)).toBe("1,2346");
    expect(price(0.0451234)).toBe("0,04512");
    expect(usd(9936.486)).toBe("9.936,49");              // 4-digit amounts are grouped too
    expect(qty(0.00012345)).toBe("0,00012345");
  });
  it("signs percentages and P&L", () => {
    expect(pct(1.234)).toBe("+1,23 %");
    expect(pct(-1.234)).toBe("−1,23 %");
    expect(signedUsd(-5)).toBe("−5,00");
    expect(tone(2)).toBe("up");
    expect(tone(-2)).toBe("down");
    expect(tone(0)).toBe("");
  });
  it("formats dates day-first", () => {
    expect(dateTime(new Date(2026, 11, 17, 9, 5).getTime())).toBe("17/12/2026 09:05");
  });
  it("parses user input with comma or dot decimals", () => {
    expect(parseNum("100")).toBe(100);
    expect(parseNum("100,5")).toBe(100.5);
    expect(parseNum("1.234,5")).toBe(1234.5);
    expect(parseNum(" 0.25 ")).toBe(0.25);
    expect(parseNum("1e3")).toBe(1000);
    for (const bad of ["", "abc", "1,2,3", "--1", "Infinity", "NaN", "12abc"]) expect(parseNum(bad)).toBeNull();
  });
  it("names strategies in Spanish", () => {
    expect(strategyName("macd_trend")).toBe("Tendencia MACD");
    expect(strategyName("manual")).toBe("Orden manual");
    expect(strategyName("my_new_strategy")).toBe("My New Strategy");
  });
});

import { exitReason, serverText } from "./format";

describe("server texts", () => {
  it("translates known order and risk messages", () => {
    expect(serverText("opened simulated position #12")).toBe("Posición simulada #12 abierta");
    expect(serverText("sold 0.25 BTC/USDT of simulated position #3 (closed part #9); 0.75 remain open"))
      .toBe("Vendidos 0.25 BTC/USDT de la posición simulada #3 (parte cerrada #9); quedan 0.75 abiertos");
    expect(serverText("risk engine: Manual pause: paused manually: holiday; Open position limit: 5/5"))
      .toBe("Motor de riesgo: Pausa manual: en pausa manual: holiday; Límite de posiciones abiertas: 5/5");
    expect(serverText("Simulated trading paused automatically: 5 consecutive losses >= 5"))
      .toBe("Operativa simulada en pausa automática: 5 pérdidas consecutivas (límite 5)");
    expect(serverText("market price for ETH/USDT is stale (95s old, limit 60s)"))
      .toBe("El precio de ETH/USDT está desactualizado (95 s de antigüedad, límite 60 s)");
    expect(serverText("Manual SELL BTC/USDT rejected: quantity must be a positive number"))
      .toBe("Venta manual de BTC/USDT rechazada: La cantidad debe ser un número positivo");
  });
  it("never invents a translation", () => {
    expect(serverText("Something completely new")).toBe("Something completely new");
    expect(serverText(null)).toBe("—");
  });
  it("names exit reasons", () => {
    expect(exitReason("take-profit")).toBe("objetivo alcanzado");
    expect(exitReason("manual partial sell")).toBe("venta parcial manual");
  });
});
