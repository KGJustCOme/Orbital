import { useEffect, useMemo, useState } from "react";
import { api, type LogEntry } from "../lib/api";
import { dateTime, serverText } from "../lib/format";
import { useLive } from "../lib/store";
import { Badge, Empty, LevelBadge, LoadState, Panel } from "../components/ui";

const LEVELS = ["", "info", "success", "warning", "error"];
const CATEGORIES = ["", "engine", "market_data", "data_quality", "recovery", "signals", "paper_trading", "risk", "settings", "backtest"];
const LEVEL_ES: Record<string, string> = { info: "información", success: "correcto", warning: "aviso", error: "error" };
const CATEGORY_ES: Record<string, string> = {
  engine: "motor", market_data: "datos de mercado", data_quality: "calidad de datos", recovery: "recuperación", signals: "señales",
  paper_trading: "operativa simulada", risk: "riesgo", settings: "ajustes", backtest: "backtest",
};

export default function Activity() {
  const { logs: live, toast } = useLive();
  const [level, setLevel] = useState("");
  const [category, setCategory] = useState("");
  const [search, setSearch] = useState("");
  const [rows, setRows] = useState<LogEntry[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [attempt, setAttempt] = useState(0);
  const [follow, setFollow] = useState(true);

  useEffect(() => {
    setError(null);
    api.logs({ limit: 500, level, category }).then((r) => { setRows(r); setError(null); }).catch((e: Error) => { setRows(null); setError(e.message); });
  }, [level, category, attempt]);

  // merge live entries arriving over the websocket
  useEffect(() => {
    if (!follow || !rows || !live.length) return;
    const top = rows[0]?.id ?? 0;
    const fresh = live.filter((l) => l.id > top && (!level || l.level === level) && (!category || l.category === category));
    if (fresh.length) setRows([...fresh.sort((a, b) => b.id - a.id), ...rows].slice(0, 2000));
  }, [live, follow]); // eslint-disable-line react-hooks/exhaustive-deps

  // search both the original (English) text and its Spanish rendering
  const shown = useMemo(() => (rows ?? []).filter((r) => !search || `${r.message} ${serverText(r.message)}`.toLowerCase().includes(search.toLowerCase())), [rows, search]);
  const [loadingOlder, setLoadingOlder] = useState(false);
  const older = async () => {
    if (!rows?.length || loadingOlder) return;
    setLoadingOlder(true);
    try {
      const r = await api.logs({ limit: 500, level, category, before_id: rows[rows.length - 1].id });
      setRows([...rows, ...r]);
      if (!r.length) toast("No hay entradas más antiguas.");
    } catch (e) { toast(`No se han podido cargar entradas anteriores: ${(e as Error).message}`, "error"); }
    finally { setLoadingOlder(false); }
  };

  return (
    <div className="page">
      <Panel title={`Registro de actividad${rows ? ` · ${shown.length}` : ""}`} flush actions={
        <div className="toolbar">
          <input className="input" placeholder="Buscar mensajes…" value={search} onChange={(e) => setSearch(e.target.value)} style={{ width: 200 }} aria-label="Buscar" />
          <select className="input" value={level} onChange={(e) => setLevel(e.target.value)} aria-label="Nivel">{LEVELS.map((l) => <option key={l} value={l}>{l ? LEVEL_ES[l] ?? l : "Todos los niveles"}</option>)}</select>
          <select className="input" value={category} onChange={(e) => setCategory(e.target.value)} aria-label="Categoría">{CATEGORIES.map((c) => <option key={c} value={c}>{c ? CATEGORY_ES[c] ?? c : "Todas las categorías"}</option>)}</select>
          <button className={`btn sm ${follow ? "primary" : ""}`} onClick={() => setFollow(!follow)} aria-pressed={follow}>{follow ? "● En vivo" : "En pausa"}</button>
        </div>}>
        {!rows ? <LoadState error={error} rows={10} onRetry={() => setAttempt((n) => n + 1)} /> : !shown.length ? <Empty>Ninguna entrada coincide.</Empty> : (
          <div className="table-wrap" style={{ maxHeight: "calc(100vh - 190px)" }}>
            <table className="data">
              <thead><tr><th style={{ width: 150 }}>Hora</th><th style={{ width: 100 }}>Nivel</th><th style={{ width: 130 }}>Categoría</th><th>Mensaje</th></tr></thead>
              <tbody>
                {shown.map((l) => (
                  <tr key={l.id}>
                    <td className="num dim">{dateTime(l.ts)}:{String(new Date(l.ts).getSeconds()).padStart(2, "0")}</td>
                    <td><LevelBadge level={l.level} /></td>
                    <td><Badge>{CATEGORY_ES[l.category] ?? l.category.replace("_", " ")}</Badge></td>
                    <td style={{ whiteSpace: "normal" }}>
                      {l.details ? (
                        <details className="expand"><summary className={l.level === "error" ? "down" : "muted"} title={l.message}>{serverText(l.message)} <span className="dim">▸</span></summary>
                          <pre className="mono dim" style={{ fontSize: 11, margin: "6px 0 0", whiteSpace: "pre-wrap" }}>{JSON.stringify(l.details, null, 2)}</pre></details>
                      ) : <span className={l.level === "error" ? "down" : "muted"} title={l.message}>{serverText(l.message)}</span>}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
            <div style={{ padding: 12, textAlign: "center" }}><button className="btn sm" onClick={older} disabled={loadingOlder}>{loadingOlder ? "Cargando…" : "Cargar entradas anteriores"}</button></div>
          </div>
        )}
      </Panel>
    </div>
  );
}
