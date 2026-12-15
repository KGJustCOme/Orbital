import { useEffect, useRef, useState, type ReactNode } from "react";
import { NavLink, useLocation, useNavigate } from "react-router-dom";
import { api } from "../lib/api";
import { useLive } from "../lib/store";
import { useArt } from "../lib/art";
import { Dot, Icon, Logo } from "./ui";

export const NAV = [
  { to: "/", label: "Inicio", icon: Icon.home },
  { to: "/trading", label: "Trading", icon: Icon.candles },
  { to: "/scanner", label: "Mercados", icon: Icon.scanner },
  { to: "/strategies", label: "Estrategias", icon: Icon.strategies },
  { to: "/signals", label: "Señales", icon: Icon.signals },
  { to: "/paper", label: "Cartera", icon: Icon.wallet },
  { to: "/risk", label: "Riesgo", icon: Icon.risk },
  { to: "/analytics", label: "Analítica", icon: Icon.analytics },
  { to: "/activity", label: "Actividad", icon: Icon.activity },
];
const SETTINGS = { to: "/settings", label: "Ajustes", icon: Icon.settings };

const STATE_ES: Record<string, string> = { running: "Operando", paused: "En pausa", starting: "Iniciando", stopping: "Deteniendo", stopped: "Detenido", error: "Error" };

export default function Shell({ children }: { children: ReactNode }) {
  const { conn, status, toast, refreshStatus } = useLive();
  const loc = useLocation();
  const page = [...NAV, SETTINGS].find((n) => (n.to === "/" ? loc.pathname === "/" : loc.pathname.startsWith(n.to)))?.label ?? "Inicio";
  const [busy, setBusy] = useState(false);
  useEffect(() => { document.title = `${page} · Orbital`; }, [page]);

  const state = status?.state ?? "unknown";
  const engineDot = conn !== "open" ? "bad" : state === "running" ? "ok" : state === "paused" || state === "starting" ? "warn" : "bad";
  const m = status?.market;
  const today = new Date().toLocaleDateString("es-ES", { weekday: "long", day: "numeric", month: "long" }).replace(/^./, (c) => c.toUpperCase());

  const act = async (a: "start" | "stop" | "pause" | "resume" | "restart") => {
    setBusy(true);
    try { await api.engine(a); toast(`Motor: ${a}`); await refreshStatus(); }
    catch (e) { toast((e as Error).message, "error"); }
    finally { setBusy(false); }
  };

  const [collapsed, setCollapsed] = useState(() => localStorage.getItem("orbital.side") === "mini");
  useEffect(() => { localStorage.setItem("orbital.side", collapsed ? "mini" : "full"); }, [collapsed]);

  // Desktop behaviour: every section opens at the top, like a native app.
  const workspace = useRef<HTMLElement>(null);
  useEffect(() => { workspace.current?.scrollTo({ top: 0 }); }, [loc.pathname]);

  // Keyboard shortcuts: Ctrl+1…9 sections, Ctrl+, settings, Ctrl+B collapse the menu.
  const navigate = useNavigate();
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (!(e.ctrlKey || e.metaKey) || e.altKey || e.shiftKey) return;
      const t = e.target as HTMLElement | null;
      if (t && (t.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(t.tagName))) return;
      const n = Number(e.key);
      if (Number.isInteger(n) && n >= 1 && n <= NAV.length) { e.preventDefault(); navigate(NAV[n - 1].to); }
      else if (e.key === ",") { e.preventDefault(); navigate(SETTINGS.to); }
      else if (e.key.toLowerCase() === "b") { e.preventDefault(); setCollapsed((c) => !c); }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [navigate]);

  const shortcut = (to: string) => {
    const i = NAV.findIndex((n) => n.to === to);
    return i >= 0 ? `Ctrl+${i + 1}` : to === SETTINGS.to ? "Ctrl+," : "";
  };
  const link = (n: { to: string; label: string; icon: ReactNode }) => (
    <NavLink key={n.to} to={n.to} end={n.to === "/"} aria-label={n.label} title={`${n.label} · ${shortcut(n.to)}`}>
      <span className="side-ic">{n.icon}</span><span className="side-label">{n.label}</span>
    </NavLink>
  );

  return (
    <div className={`shell ${collapsed ? "mini" : ""}`}>
      <ArtBackdrop />
      <aside className="side">
        <div className="side-brand">
          <span className="side-logo"><Logo size={24} /></span>
          <span className="side-name">Orbital</span>
          <button className="side-toggle" onClick={() => setCollapsed((c) => !c)} aria-label={collapsed ? "Expandir menú" : "Contraer menú"} title={collapsed ? "Expandir menú" : "Contraer menú"}>
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round"><path d={collapsed ? "M9 6l6 6-6 6" : "M15 6l-6 6 6 6"} /></svg>
          </button>
        </div>
        <div className="side-section">Panel</div>
        <nav className="side-nav" aria-label="Principal">{NAV.slice(0, 6).map(link)}</nav>
        <div className="side-section">Control</div>
        <nav className="side-nav" aria-label="Control">{NAV.slice(6).map(link)}{link(SETTINGS)}</nav>
        <div className="side-foot">
          <span className="side-foot-dot" />
          <span className="side-label">Paper trading · sin dinero real</span>
        </div>
      </aside>
      <div className="main">
        <header className="topbar">
          <div className="topbar-title"><h1>{page}</h1><div>{today}</div></div>
          <div className="spacer" />
          <span className="pill" title={status?.state_reason ?? ""}>
            <Dot state={engineDot} live={state === "running"} /><b>{conn === "open" ? STATE_ES[state] ?? state : "Sin conexión"}</b>
          </span>
          {m && <span className="pill">{m.connected ? <>{(m.active_provider ?? "").replace(/^./, (c) => c.toUpperCase())} · {m.mode === "websocket" ? "tiempo real" : "sondeo"}</> : "Mercado desconectado"}</span>}
          {state === "running" && <button className="icon-btn" disabled={busy} onClick={() => act("pause")} title="Pausar motor" aria-label="Pausar motor">{Icon.pause}</button>}
          {state === "paused" && <button className="icon-btn" disabled={busy} onClick={() => act("resume")} title="Reanudar motor" aria-label="Reanudar motor">{Icon.play}</button>}
          {(state === "stopped" || state === "error") && <button className="icon-btn" disabled={busy || conn !== "open"} onClick={() => act("start")} title="Iniciar motor" aria-label="Iniciar motor">{Icon.play}</button>}
          <button className="icon-btn" disabled={busy || conn !== "open"} onClick={() => act("restart")} title="Reiniciar motor" aria-label="Reiniciar motor">{Icon.restart}</button>
          <span className="sim-tag" title="Datos de mercado reales, ejecución simulada. No se envían órdenes reales."><span style={{ width: 15, height: 15, display: "inline-flex" }}>{Icon.flask}</span>Simulado</span>
        </header>
        <main className="workspace" ref={workspace}>{children}</main>
      </div>
    </div>
  );
}

/** Full-screen monochrome artwork behind the glass, cross-fading between images. */
function ArtBackdrop() {
  const { list, index } = useArt();
  return (
    <div className="art-bg" aria-hidden>
      <div className="ink" />
      {list.map((a, i) => <img key={a.url} src={a.url} alt="" className={i === index ? "on" : ""} loading={i === index ? "eager" : "lazy"} />)}
      <div className="grain" />
    </div>
  );
}
