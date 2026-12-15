import { useEffect, useMemo, useState } from "react";
import { api, type LogEntry } from "../lib/api";
import { dateTime } from "../lib/format";
import { useLive } from "../lib/store";
import { Badge, Empty, LevelBadge, Panel, Skeleton } from "../components/ui";

const LEVELS = ["", "info", "success", "warning", "error"];
const CATEGORIES = ["", "engine", "market_data", "data_quality", "recovery", "signals", "paper_trading", "risk", "settings", "backtest"];

export default function Activity() {
  const { logs: live } = useLive();
  const [level, setLevel] = useState("");
  const [category, setCategory] = useState("");
  const [search, setSearch] = useState("");
  const [rows, setRows] = useState<LogEntry[] | null>(null);
  const [follow, setFollow] = useState(true);

  useEffect(() => { api.logs({ limit: 500, level, category }).then(setRows).catch(() => setRows([])); }, [level, category]);

  // merge live entries arriving over the websocket
  useEffect(() => {
    if (!follow || !rows || !live.length) return;
    const top = rows[0]?.id ?? 0;
    const fresh = live.filter((l) => l.id > top && (!level || l.level === level) && (!category || l.category === category));
    if (fresh.length) setRows([...fresh.sort((a, b) => b.id - a.id), ...rows].slice(0, 2000));
  }, [live, follow]); // eslint-disable-line react-hooks/exhaustive-deps

  const shown = useMemo(() => (rows ?? []).filter((r) => !search || r.message.toLowerCase().includes(search.toLowerCase())), [rows, search]);
  const older = async () => {
    if (!rows?.length) return;
    const r = await api.logs({ limit: 500, level, category, before_id: rows[rows.length - 1].id });
    setRows([...rows, ...r]);
  };

  return (
    <div className="page">
      <Panel title={`Activity log${rows ? ` · ${shown.length}` : ""}`} flush actions={
        <div className="toolbar">
          <input className="input" placeholder="Search messages…" value={search} onChange={(e) => setSearch(e.target.value)} style={{ width: 200 }} aria-label="Search" />
          <select className="input" value={level} onChange={(e) => setLevel(e.target.value)} aria-label="Level">{LEVELS.map((l) => <option key={l} value={l}>{l || "All levels"}</option>)}</select>
          <select className="input" value={category} onChange={(e) => setCategory(e.target.value)} aria-label="Category">{CATEGORIES.map((c) => <option key={c} value={c}>{c ? c.replace("_", " ") : "All categories"}</option>)}</select>
          <button className={`btn sm ${follow ? "primary" : ""}`} onClick={() => setFollow(!follow)} aria-pressed={follow}>{follow ? "● Live" : "Paused"}</button>
        </div>}>
        {!rows ? <Skeleton rows={10} /> : !shown.length ? <Empty>No log entries match.</Empty> : (
          <div className="table-wrap" style={{ maxHeight: "calc(100vh - 190px)" }}>
            <table className="data">
              <thead><tr><th style={{ width: 150 }}>Time</th><th style={{ width: 100 }}>Level</th><th style={{ width: 130 }}>Category</th><th>Message</th></tr></thead>
              <tbody>
                {shown.map((l) => (
                  <tr key={l.id}>
                    <td className="num dim">{dateTime(l.ts)}:{String(new Date(l.ts).getSeconds()).padStart(2, "0")}</td>
                    <td><LevelBadge level={l.level} /></td>
                    <td><Badge>{l.category.replace("_", " ")}</Badge></td>
                    <td style={{ whiteSpace: "normal" }}>
                      {l.details ? (
                        <details className="expand"><summary className={l.level === "error" ? "down" : "muted"}>{l.message} <span className="dim">▸</span></summary>
                          <pre className="mono dim" style={{ fontSize: 11, margin: "6px 0 0", whiteSpace: "pre-wrap" }}>{JSON.stringify(l.details, null, 2)}</pre></details>
                      ) : <span className={l.level === "error" ? "down" : "muted"}>{l.message}</span>}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
            <div style={{ padding: 12, textAlign: "center" }}><button className="btn sm" onClick={older}>Load older entries</button></div>
          </div>
        )}
      </Panel>
    </div>
  );
}
