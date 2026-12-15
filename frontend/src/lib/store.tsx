// Live state fed by the backend WebSocket (/ws) with automatic reconnection.
import { createContext, useCallback, useContext, useEffect, useRef, useState, type ReactNode } from "react";
import { api, type Account, type EngineStatus, type LogEntry, type RiskEvent, type Signal, type Ticker } from "./api";

export type Conn = "connecting" | "open" | "closed";

interface LiveState {
  conn: Conn;
  status: EngineStatus | null;
  account: Account | null;
  tickers: Record<string, Ticker>;
  prevPrices: Record<string, number>;
  signals: Signal[];
  logs: LogEntry[];
  riskEvents: RiskEvent[];
  version: Record<string, number>;   // bump counters per message type, used to trigger refetches
  refreshStatus: () => Promise<void>;
  toast: (msg: string, kind?: "info" | "error") => void;
}

const Ctx = createContext<LiveState | null>(null);

export function LiveProvider({ children }: { children: ReactNode }) {
  const [conn, setConn] = useState<Conn>("connecting");
  const [status, setStatus] = useState<EngineStatus | null>(null);
  const [account, setAccount] = useState<Account | null>(null);
  const [tickers, setTickers] = useState<Record<string, Ticker>>({});
  const [prevPrices, setPrev] = useState<Record<string, number>>({});
  const [signals, setSignals] = useState<Signal[]>([]);
  const [logs, setLogs] = useState<LogEntry[]>([]);
  const [riskEvents, setRiskEvents] = useState<RiskEvent[]>([]);
  const [version, setVersion] = useState<Record<string, number>>({});
  const [toasts, setToasts] = useState<{ id: number; msg: string; kind: string }[]>([]);
  const wsRef = useRef<WebSocket | null>(null);
  const tickRef = useRef<Record<string, Ticker>>({});

  const bump = (k: string) => setVersion((v) => ({ ...v, [k]: (v[k] ?? 0) + 1 }));

  const toast = useCallback((msg: string, kind: "info" | "error" = "info") => {
    const id = Date.now() + Math.random();
    setToasts((t) => [...t.slice(-3), { id, msg, kind }]);
    setTimeout(() => setToasts((t) => t.filter((x) => x.id !== id)), 4500);
  }, []);

  const applyTickers = (list: Ticker[]) => {
    const prev: Record<string, number> = {};
    const next = { ...tickRef.current };
    for (const t of list) {
      if (next[t.symbol]) prev[t.symbol] = next[t.symbol].price;
      next[t.symbol] = t;
    }
    tickRef.current = next;
    setPrev((p) => ({ ...p, ...prev }));
    setTickers(next);
  };

  const refreshStatus = useCallback(async () => {
    try { setStatus(await api.status()); } catch { /* shown via conn state */ }
  }, []);

  useEffect(() => {
    let stopped = false;
    let retry = 1000;
    let timer: ReturnType<typeof setTimeout>;
    const connect = () => {
      setConn("connecting");
      const proto = location.protocol === "https:" ? "wss" : "ws";
      const ws = new WebSocket(`${proto}://${location.host}/ws`);
      wsRef.current = ws;
      ws.onopen = () => { setConn("open"); retry = 1000; };
      ws.onmessage = (ev) => {
        const msg = JSON.parse(ev.data) as { type: string; data: any };
        switch (msg.type) {
          case "hello":
            setStatus(msg.data.status); setAccount(msg.data.account); applyTickers(msg.data.tickers); break;
          case "status": setStatus(msg.data); break;
          case "account": setAccount(msg.data); break;
          case "tickers": applyTickers(msg.data); break;
          case "signal": setSignals((s) => [msg.data, ...s].slice(0, 200)); bump("signal"); break;
          case "log": setLogs((l) => [msg.data, ...l].slice(0, 500)); break;
          case "risk_event": setRiskEvents((r) => [msg.data, ...r].slice(0, 100)); bump("risk"); break;
          default: bump(msg.type);
        }
      };
      ws.onclose = () => {
        setConn("closed");
        if (!stopped) { timer = setTimeout(connect, retry); retry = Math.min(retry * 2, 15000); }
      };
      ws.onerror = () => ws.close();
    };
    connect();
    api.signals({ limit: 50 }).then(setSignals).catch(() => {});
    api.logs({ limit: 200 }).then(setLogs).catch(() => {});
    return () => { stopped = true; clearTimeout(timer); wsRef.current?.close(); };
  }, []);

  return (
    <Ctx.Provider value={{ conn, status, account, tickers, prevPrices, signals, logs, riskEvents, version, refreshStatus, toast }}>
      {children}
      <div className="toast-wrap" role="status" aria-live="polite">
        {toasts.map((t) => <div key={t.id} className={`toast ${t.kind}`}>{t.msg}</div>)}
      </div>
    </Ctx.Provider>
  );
}

export function useLive(): LiveState {
  const v = useContext(Ctx);
  if (!v) throw new Error("useLive outside LiveProvider");
  return v;
}

/** Fetch helper: loads on mount, on `deps` change, and every `intervalMs` (if given). */
export function useFetch<T>(fn: () => Promise<T>, deps: unknown[] = [], intervalMs?: number) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const fnRef = useRef(fn);
  fnRef.current = fn;
  const load = useCallback(async () => {
    try {
      const d = await fnRef.current();
      setData(d); setError(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setLoading(false);
    }
  }, []);
  useEffect(() => {
    setLoading(true);
    load();
    if (!intervalMs) return;
    const t = setInterval(load, intervalMs);
    return () => clearInterval(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps);
  return { data, error, loading, reload: load, setData };
}
