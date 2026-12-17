import { afterEach, describe, expect, it } from "vitest";
import { cleanup, fireEvent, render } from "@testing-library/react";
import { DataTable, SignalBadge, Unavailable } from "./ui";

afterEach(cleanup);

type Row = { s: string; v: number | null };

describe("DataTable", () => {
  const rows: Row[] = [{ s: "A", v: 2 }, { s: "B", v: null }, { s: "C", v: 9 }];
  const cols = [
    { key: "s", header: "Sym", render: (r: Row) => r.s, sort: (r: Row) => r.s },
    { key: "v", header: "Val", render: (r: Row) => String(r.v), sort: (r: Row) => r.v },
  ];
  const order = (c: HTMLElement) => [...c.querySelectorAll("tbody tr")].map((tr) => tr.firstChild!.textContent);

  it("sorts on header click and keeps missing values last", () => {
    const { container, getByText } = render(<DataTable rows={rows} columns={cols} rowKey={(r) => r.s} />);
    fireEvent.click(getByText("Val"));            // descending first
    expect(order(container)).toEqual(["C", "A", "B"]);
    fireEvent.click(getByText("Val"));            // ascending
    expect(order(container)).toEqual(["A", "C", "B"]);
  });

  it("shows an empty state", () => {
    const { getByText } = render(<DataTable rows={[]} columns={cols} rowKey={(r) => r.s} empty={<span>nothing</span>} />);
    expect(getByText("nothing")).toBeTruthy();
  });
});

describe("badges", () => {
  it("labels signals with direction text, not color alone", () => {
    const { container } = render(<SignalBadge c="STRONG_SELL" />);
    expect(container.textContent).toContain("▼");
    expect(container.textContent).toContain("VENTA FUERTE");
  });
  it("renders explicit unavailable state", () => {
    const { container } = render(<Unavailable reason="stale" />);
    expect(container.textContent).toContain("n/d");
  });
});
