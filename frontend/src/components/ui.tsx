import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { NA } from "../lib/format";

// ------------------------------------------------------------------ icons (1.6px stroke, 24 grid)
const P = { fill: "none", stroke: "currentColor", strokeWidth: 1.6, strokeLinecap: "round", strokeLinejoin: "round" } as const;
export const Icon = {
  home: <svg viewBox="0 0 24 24" {...P}><path d="M3 10.5L12 3l9 7.5" /><path d="M5 9.5V20a1 1 0 0 0 1 1h4v-6h4v6h4a1 1 0 0 0 1-1V9.5" /></svg>,
  candles: <svg viewBox="0 0 24 24" {...P}><path d="M7 3v3M7 16v5M17 3v5M17 18v3" /><rect x="4.5" y="6" width="5" height="10" rx="1.2" /><rect x="14.5" y="8" width="5" height="10" rx="1.2" /></svg>,
  wallet: <svg viewBox="0 0 24 24" {...P}><path d="M19 7V5.5A1.5 1.5 0 0 0 17.5 4H5a2 2 0 0 0 0 4h14a1 1 0 0 1 1 1v10a1 1 0 0 1-1 1H5a2 2 0 0 1-2-2V6" /><path d="M16.5 14h.01" /></svg>,
  coins: <svg viewBox="0 0 24 24" {...P}><circle cx="9" cy="9" r="6" /><path d="M15.5 9.2A6 6 0 1 1 9.2 15.5" /><path d="M9 6.5v5M7.5 8h2.6a1 1 0 0 1 0 2H8" /></svg>,
  arrowUp: <svg viewBox="0 0 24 24" {...P}><path d="M7 17L17 7M9 7h8v8" /></svg>,
  arrowDown: <svg viewBox="0 0 24 24" {...P}><path d="M17 7L7 17M15 17H7V9" /></svg>,
  overview: <svg viewBox="0 0 24 24" {...P}><rect x="3" y="3" width="7" height="9" rx="1.5" /><rect x="14" y="3" width="7" height="5" rx="1.5" /><rect x="14" y="12" width="7" height="9" rx="1.5" /><rect x="3" y="16" width="7" height="5" rx="1.5" /></svg>,
  scanner: <svg viewBox="0 0 24 24" {...P}><circle cx="11" cy="11" r="7" /><path d="M11 7v4l2.5 2.5M20 20l-3.5-3.5" /></svg>,
  strategies: <svg viewBox="0 0 24 24" {...P}><path d="M4 19V9M10 19V5M16 19v-7M22 19H2" /><circle cx="16" cy="8" r="2" /></svg>,
  signals: <svg viewBox="0 0 24 24" {...P}><path d="M2 12h4l3-8 4 16 3-8h6" /></svg>,
  paper: <svg viewBox="0 0 24 24" {...P}><rect x="3" y="6" width="18" height="14" rx="2" /><path d="M3 10h18M8 15h3M16 3v3M8 3v3" /></svg>,
  risk: <svg viewBox="0 0 24 24" {...P}><path d="M12 3l8 3v6c0 4.5-3.4 8.2-8 9-4.6-.8-8-4.5-8-9V6l8-3z" /><path d="M12 8v5M12 16.5v.5" /></svg>,
  analytics: <svg viewBox="0 0 24 24" {...P}><path d="M3 3v18h18" /><path d="M7 15l4-5 3 3 5-7" /></svg>,
  activity: <svg viewBox="0 0 24 24" {...P}><path d="M4 6h16M4 12h10M4 18h13" /></svg>,
  settings: <svg viewBox="0 0 24 24" {...P}><circle cx="12" cy="12" r="3" /><path d="M19.4 15a1.7 1.7 0 0 0 .3 1.8l.1.1a2 2 0 1 1-2.8 2.8l-.1-.1a1.7 1.7 0 0 0-1.8-.3 1.7 1.7 0 0 0-1 1.5V21a2 2 0 1 1-4 0v-.1a1.7 1.7 0 0 0-1.1-1.5 1.7 1.7 0 0 0-1.8.3l-.1.1a2 2 0 1 1-2.8-2.8l.1-.1a1.7 1.7 0 0 0 .3-1.8 1.7 1.7 0 0 0-1.5-1H3a2 2 0 1 1 0-4h.1a1.7 1.7 0 0 0 1.5-1.1 1.7 1.7 0 0 0-.3-1.8l-.1-.1a2 2 0 1 1 2.8-2.8l.1.1a1.7 1.7 0 0 0 1.8.3H9a1.7 1.7 0 0 0 1-1.5V3a2 2 0 1 1 4 0v.1a1.7 1.7 0 0 0 1 1.5 1.7 1.7 0 0 0 1.8-.3l.1-.1a2 2 0 1 1 2.8 2.8l-.1.1a1.7 1.7 0 0 0-.3 1.8V9a1.7 1.7 0 0 0 1.5 1H21a2 2 0 1 1 0 4h-.1a1.7 1.7 0 0 0-1.5 1z" /></svg>,
  play: <svg viewBox="0 0 24 24" {...P}><path d="M7 4l13 8-13 8V4z" /></svg>,
  pause: <svg viewBox="0 0 24 24" {...P}><path d="M8 5v14M16 5v14" /></svg>,
  stop: <svg viewBox="0 0 24 24" {...P}><rect x="6" y="6" width="12" height="12" rx="1.5" /></svg>,
  restart: <svg viewBox="0 0 24 24" {...P}><path d="M3 12a9 9 0 1 0 3-6.7L3 8" /><path d="M3 3v5h5" /></svg>,
  alert: <svg viewBox="0 0 24 24" {...P}><path d="M10.3 3.9L1.8 18a2 2 0 0 0 1.7 3h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0z" /><path d="M12 9v4M12 17h.01" /></svg>,
  info: <svg viewBox="0 0 24 24" {...P}><circle cx="12" cy="12" r="9" /><path d="M12 11v5M12 8h.01" /></svg>,
  check: <svg viewBox="0 0 24 24" {...P}><path d="M5 12l5 5L20 7" /></svg>,
  x: <svg viewBox="0 0 24 24" {...P}><path d="M6 6l12 12M18 6L6 18" /></svg>,
  offline: <svg viewBox="0 0 24 24" {...P}><path d="M2 2l20 20M8.5 16.5a5 5 0 0 1 7 0M5 13a10 10 0 0 1 4.2-2.4M19 13a10 10 0 0 0-2.3-1.6M12 20h.01" /></svg>,
  flask: <svg viewBox="0 0 24 24" {...P}><path d="M9 3h6M10 3v6L4.5 18.5A1.7 1.7 0 0 0 6 21h12a1.7 1.7 0 0 0 1.5-2.5L14 9V3" /><path d="M7 15h10" /></svg>,
};

export function Logo({ size = 28 }: { size?: number }) {
  return (
    <svg className="brand-mark" width={size} height={size} viewBox="0 0 32 32" aria-hidden>
      <defs>
        <linearGradient id="og" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stopColor="#ffffff" /><stop offset="1" stopColor="#8f8f8a" /></linearGradient>
      </defs>
      <ellipse cx="16" cy="16" rx="13" ry="5.5" fill="none" stroke="url(#og)" strokeWidth="1.5" transform="rotate(-28 16 16)" />
      <circle cx="16" cy="16" r="4.6" fill="url(#og)" />
      <circle cx="26.6" cy="10.6" r="1.9" fill="#d9b062" />
    </svg>
  );
}

// ------------------------------------------------------------------ layout primitives
export function Panel({ title, actions, children, flush, className = "", style }: {
  title?: ReactNode; actions?: ReactNode; children: ReactNode; flush?: boolean; className?: string; style?: React.CSSProperties;
}) {
  return (
    <section className={`panel ${className}`} style={style}>
      {(title || actions) && (
        <header className="panel-head">
          {title && <h2 className="panel-title" style={{ margin: 0 }}>{title}</h2>}
          <div className="spacer" />
          {actions}
        </header>
      )}
      <div className={`panel-body ${flush ? "flush" : ""}`}>{children}</div>
    </section>
  );
}

export function Stat({ label, value, sub, tone, title }: { label: ReactNode; value: ReactNode; sub?: ReactNode; tone?: string; title?: string }) {
  return (
    <div className="stat" title={title}>
      <div className="stat-label">{label}</div>
      <div className={`stat-value ${tone ?? ""}`}>{value}</div>
      {sub !== undefined && <div className="stat-sub">{sub}</div>}
    </div>
  );
}

export function Badge({ kind = "", children, title }: { kind?: string; children: ReactNode; title?: string }) {
  return <span className={`badge ${kind}`} title={title}>{children}</span>;
}

export const SIGNAL_ES: Record<string, string> = {
  STRONG_BUY: "COMPRA FUERTE", BUY: "COMPRA", NEUTRAL: "NEUTRAL", SELL: "VENTA", STRONG_SELL: "VENTA FUERTE",
};
export function SignalBadge({ c }: { c: string }) {
  const kind = c.includes("BUY") ? "buy" : c.includes("SELL") ? "sell" : "";
  const arrow = c.includes("BUY") ? "▲" : c.includes("SELL") ? "▼" : "•";
  return <Badge kind={`${kind} ${c.startsWith("STRONG") ? "strong" : ""}`}>{arrow} {SIGNAL_ES[c] ?? c.replace("_", " ")}</Badge>;
}

const STATUS_KIND: Record<string, string> = {
  executed: "good", rejected_risk: "critical", rejected: "critical", below_threshold: "", ignored: "",
  no_position: "", observed: "info", pending: "warning",
};
const STATUS_ES: Record<string, string> = {
  executed: "ejecutada", rejected_risk: "rechazada por riesgo", rejected: "rechazada", below_threshold: "bajo el umbral",
  ignored: "ignorada", no_position: "sin posición", observed: "observada", pending: "pendiente",
};
export function StatusBadge({ s }: { s: string }) {
  return <Badge kind={STATUS_KIND[s] ?? ""}>{STATUS_ES[s] ?? s.replace(/_/g, " ")}</Badge>;
}

export function LevelBadge({ level }: { level: string }) {
  const map: Record<string, [string, string]> = {
    error: ["critical", "✕ error"], critical: ["critical", "✕ crítico"], warning: ["warning", "! aviso"],
    success: ["good", "✓ ok"], info: ["info", "i info"],
  };
  const [k, t] = map[level] ?? ["", level];
  return <Badge kind={k}>{t}</Badge>;
}

export function Dot({ state, live }: { state: "ok" | "warn" | "bad" | "off"; live?: boolean }) {
  return <span className={`dot ${state === "off" ? "" : state} ${live ? "live" : ""}`} aria-hidden />;
}

export function Empty({ children, icon = Icon.info }: { children: ReactNode; icon?: ReactNode }) {
  return <div className="empty"><span className="icon">{icon}</span><div>{children}</div></div>;
}

/** Loading placeholder that turns into a visible, retryable error instead of spinning forever. */
export function LoadState({ error, rows = 4, onRetry }: { error?: string | null; rows?: number; onRetry?: () => void }) {
  if (error) {
    return (
      <div className="empty" role="alert">
        <span className="icon">{Icon.info}</span>
        <div>No se han podido cargar los datos: {error}
          {onRetry && <div style={{ marginTop: 8 }}><button className="btn sm" onClick={onRetry}>Reintentar</button></div>}
        </div>
      </div>
    );
  }
  return <Skeleton rows={rows} />;
}

export function Unavailable({ reason }: { reason?: string | null }) {
  return <span className="unavailable" title={reason ?? "Dato no disponible"}>{NA} n/d</span>;
}

export function Banner({ kind, children }: { kind: "warning" | "critical" | "info"; children: ReactNode }) {
  return <div className={`banner ${kind}`} role={kind === "critical" ? "alert" : "status"}>{kind === "info" ? Icon.info : Icon.alert}<div>{children}</div></div>;
}

export function Toggle({ checked, onChange, label, disabled }: { checked: boolean; onChange: (v: boolean) => void; label: string; disabled?: boolean }) {
  return (
    <label className="switch" title={label}>
      <input type="checkbox" checked={checked} disabled={disabled} aria-label={label} onChange={(e) => onChange(e.target.checked)} />
      <span />
    </label>
  );
}

export function Seg<T extends string>({ options, value, onChange, label }: { options: readonly T[]; value: T; onChange: (v: T) => void; label: string }) {
  return (
    <div className="seg" role="group" aria-label={label}>
      {options.map((o) => <button key={o} className={o === value ? "on" : ""} aria-pressed={o === value} onClick={() => onChange(o)}>{o}</button>)}
    </div>
  );
}

export function Skeleton({ rows = 4 }: { rows?: number }) {
  return <div style={{ display: "flex", flexDirection: "column", gap: 10, padding: 14 }}>{Array.from({ length: rows }, (_, i) => <div key={i} className="skeleton" style={{ width: `${90 - i * 12}%` }} />)}</div>;
}

export function Confirm({ title, body, confirmLabel, danger, onConfirm, onClose, children }: {
  title: string; body: ReactNode; confirmLabel: string; danger?: boolean; onConfirm: () => void; onClose: () => void; children?: ReactNode;
}) {
  useEffect(() => {
    const k = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", k);
    return () => window.removeEventListener("keydown", k);
  }, [onClose]);
  return (
    <div className="modal-bg" onClick={onClose}>
      <div className="modal" role="dialog" aria-modal aria-label={title} onClick={(e) => e.stopPropagation()}>
        <h3>{title}</h3>
        <div className="muted" style={{ fontSize: 12.5, marginBottom: 14 }}>{body}</div>
        {children}
        <div className="toolbar" style={{ justifyContent: "flex-end", marginTop: 14 }}>
          <button type="button" className="btn ghost" onClick={onClose}>Cancelar</button>
          <button type="button" className={`btn ${danger ? "danger" : "primary"}`} onClick={onConfirm} autoFocus>{confirmLabel}</button>
        </div>
      </div>
    </div>
  );
}

/** Price cell that flashes on change. */
export function LivePrice({ value, prev, text, flash = true }: { value: number | null | undefined; prev?: number; text: string; flash?: boolean }) {
  const [cls, setCls] = useState("");
  const last = useRef(value);
  useEffect(() => {
    if (flash && value != null && last.current != null && value !== last.current) {
      setCls(value > last.current ? "flash-up" : "flash-down");
      const t = setTimeout(() => setCls(""), 800);
      last.current = value;
      return () => clearTimeout(t);
    }
    last.current = value;
  }, [value, flash]);
  const dir = prev != null && value != null ? (value > prev ? "up" : value < prev ? "down" : "") : "";
  return <span className={`num ${cls} ${dir}`} style={{ borderRadius: 3, padding: "1px 3px", margin: "-1px -3px" }}>{text}</span>;
}

// ------------------------------------------------------------------ sortable table
export interface Column<T> {
  key: string; header: ReactNode; render: (row: T) => ReactNode; sort?: (row: T) => number | string | null | undefined;
  num?: boolean; title?: string; width?: number | string;
}

export function DataTable<T>({ rows, columns, rowKey, onRowClick, selected, initialSort, maxHeight, empty, compact }: {
  rows: T[]; columns: Column<T>[]; rowKey: (r: T) => string | number; onRowClick?: (r: T) => void; selected?: string | number | null;
  initialSort?: { key: string; dir: 1 | -1 }; maxHeight?: number | string; empty?: ReactNode; compact?: boolean;
}) {
  const [sort, setSort] = useState(initialSort ?? null);
  const sorted = useMemo(() => {
    if (!sort) return rows;
    const col = columns.find((c) => c.key === sort.key);
    if (!col?.sort) return rows;
    return [...rows].sort((a, b) => {
      const va = col.sort!(a), vb = col.sort!(b);
      if (va == null && vb == null) return 0;
      if (va == null) return 1;           // missing values always last
      if (vb == null) return -1;
      return (va < vb ? -1 : va > vb ? 1 : 0) * sort.dir;
    });
  }, [rows, columns, sort]);
  if (!rows.length) return <>{empty ?? <Empty>Todavía no hay registros.</Empty>}</>;
  return (
    <div className={`table-wrap ${compact ? "compact" : ""}`} style={{ ["--table-max" as string]: maxHeight ? (typeof maxHeight === "number" ? `${maxHeight}px` : maxHeight) : "none" }}>
      <table className="data">
        <thead>
          <tr>
            {columns.map((c) => (
              <th key={c.key} className={`${c.sort ? "sortable" : ""} ${c.num ? "num" : ""}`} title={c.title} style={{ width: c.width }}
                aria-sort={sort?.key === c.key ? (sort.dir === 1 ? "ascending" : "descending") : undefined}
                onClick={() => c.sort && setSort((s) => (s?.key === c.key ? { key: c.key, dir: (s.dir * -1) as 1 | -1 } : { key: c.key, dir: -1 }))}>
                {c.header}{sort?.key === c.key && <span className="arrow">{sort.dir === 1 ? "↑" : "↓"}</span>}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {sorted.map((r) => {
            const k = rowKey(r);
            return (
              <tr key={k} className={`${onRowClick ? "clickable" : ""} ${selected === k ? "selected" : ""}`} onClick={() => onRowClick?.(r)}>
                {columns.map((c) => <td key={c.key} className={c.num ? "num" : ""}>{c.render(r)}</td>)}
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
