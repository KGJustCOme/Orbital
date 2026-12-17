// Inicio — account overview: balance, what was earned and lost, capital curve, positions, market, strategies, trades.
import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import EquityChart from "../charts/EquityChart";
import { api, type Position } from "../lib/api";
import { num, price, strategyName, usd } from "../lib/format";
import { useFetch, useLive } from "../lib/store";
import { Banner, Icon, Seg } from "../components/ui";
import { artTitle, useArt } from "../lib/art";
import "../styles/home.css";

const COINS: Record<string, { name: string; color: string }> = {
  BTC: { name: "Bitcoin", color: "#d9b062" }, ETH: { name: "Ethereum", color: "#f5f5f4" }, SOL: { name: "Solana", color: "#c8c8c2" },
  BNB: { name: "BNB", color: "#e9cf94" }, XRP: { name: "XRP", color: "#b4b4b0" }, ADA: { name: "Cardano", color: "#e2e2de" },
  DOGE: { name: "Dogecoin", color: "#a9813c" },
};
const coin = (sym: string) => { const b = sym.split("/")[0]; return { base: b, ...(COINS[b] ?? { name: b, color: "#f5f5f4" }) }; };
const RANGES = { "24 h": 24, "7 d": 168, "30 d": 720 } as const;
type Range = keyof typeof RANGES;
const sgn = (x: number) => (x > 0 ? "+" : x < 0 ? "−" : "");
const money = (x: number | null | undefined, d = 2) => (x == null ? "—" : `${sgn(x)}${usd(Math.abs(x), d)}`);

export default function Home() {
  const { status, account, tickers, conn, version } = useLive();
  const [range, setRange] = useState<Range>("24 h");
  const curve = useFetch(() => api.portfolio(RANGES[range]), [range], 60_000);
  const closed = useFetch(() => api.closed(500), [version.position], 20_000);
  const positions = useFetch(() => api.positions(), [version.position, version.account], 8_000);
  const trades = useFetch(() => api.trades(8), [version.position], 20_000);
  const strategies = useFetch(() => api.strategies(), [version.position], 20_000);
  const symbols = status?.market.monitored ?? status?.market.symbols ?? Object.keys(tickers);

  const points = useMemo(() => {
    const p = (curve.data?.snapshots ?? []).map((s) => ({ t: s.ts, v: s.equity }));
    if (account && p.length) p.push({ t: Date.now(), v: account.equity });
    return p;
  }, [curve.data, account]);

  const st = closed.data?.stats;
  const a = account;
  const whole = a ? usd(Math.trunc(a.equity), 0) : "—";
  const cents = a ? `,${(a.equity % 1).toFixed(2).slice(2)}` : "";   // Spanish decimal comma

  return (
    <div className="page home">
      {conn !== "open" && <Banner kind="critical">Conexión con el servidor perdida. Reconectando…</Banner>}
      {status?.risk.trading_paused && <Banner kind="warning">Operativa simulada en pausa: {status.risk.manual_pause ? `pausa manual (${status.risk.manual_pause.reason})` : ""}{status.risk.manual_pause && status.risk.automatic_pause ? " · " : ""}{status.risk.automatic_pause ? "pausa automática del motor de riesgo" : ""}. <Link to="/risk">Ver riesgo →</Link></Banner>}

      {/* ------------------------------------------------ hero */}
      <section className="hero-row">
        <div className="glass balance-card">
          <div className="kanji" aria-hidden>残高</div>
          <div className="hero-label">
            Valor total
            {a && <span className={`delta ${a.total_pnl >= 0 ? "pos" : "neg"}`}>{sgn(a.total_return_pct)}{num(Math.abs(a.total_return_pct), 2)} % desde el inicio</span>}
          </div>
          <div className="hero-amount">{whole}<span className="cents">{cents}</span><span className="cur">USDT</span></div>
          <div className="hero-sub">
            Beneficio <b className={a && a.total_pnl < 0 ? "down" : "up"}>{money(a?.total_pnl)}</b>
            <i />Realizado <b>{money(a?.realized_pnl)}</b>
            <i />Abierto <b className={a && a.unrealized_pnl < 0 ? "down" : a && a.unrealized_pnl > 0 ? "up" : ""}>{money(a?.unrealized_pnl)}</b>
          </div>
          <div className="hero-kpis">
            <Kpi label="Capital inicial" value={a ? usd(a.initial_balance) : "—"} />
            <Kpi label="Ganado" value={st ? usd(st.gross_profit) : "—"} tone="up" icon={Icon.arrowUp} />
            <Kpi label="Perdido" value={st ? usd(Math.abs(st.gross_loss)) : "—"} tone="down" icon={Icon.arrowDown} />
            <Kpi label="Disponible" value={a ? usd(a.cash) : "—"} />
            <Kpi label="Invertido" value={a ? usd(a.positions_value) : "—"} />
            <Kpi label="Comisiones" value={a ? usd(a.fees_paid) : "—"} />
          </div>
        </div>
        <ArtPoster />
      </section>

      <section className="glass chart-card">
        <div className="card-head">
          <div><h3>Evolución del capital</h3><p>Valor de la cuenta simulada</p></div>
          <Seg options={Object.keys(RANGES) as Range[]} value={range} onChange={setRange} label="Rango" />
        </div>
        <div className="chart-split">
          <EquityChart points={points} base={a?.initial_balance} height={280} />
          <div className="chart-metrics">
            <Metric label="Operaciones" value={st ? String(st.trades) : "—"} />
            <Metric label="Acierto" value={st?.win_rate != null ? `${num(st.win_rate, 0)} %` : "—"} />
            <Metric label="Factor de beneficio" value={st?.profit_factor != null ? (typeof st.profit_factor === "number" ? num(st.profit_factor, 2) : /inf/i.test(String(st.profit_factor)) ? "∞" : String(st.profit_factor)) : "—"} />
            <Metric label="Caída" value={a ? `${num(a.drawdown_pct, 2)} %` : "—"} />
            <Metric label="Exposición" value={a ? `${num(a.exposure_pct, 0)} %` : "—"} />
          </div>
        </div>
      </section>

      {/* ------------------------------------------------ positions */}
      <section>
        <div className="section-head">
          <h3>Posiciones abiertas <span>{positions.data?.length ?? 0}</span></h3>
          <Link to="/paper" className="link-more">Ver cartera →</Link>
        </div>
        {positions.data && positions.data.length === 0 && <div className="glass empty-card">No hay posiciones abiertas ahora mismo.</div>}
        <div className="pos-grid">
          {(positions.data ?? []).map((p) => <PositionCard key={p.id} p={p} />)}
        </div>
      </section>

      {/* ------------------------------------------------ bottom row */}
      <div className="home-row">
        <div className="glass card">
          <div className="card-head"><div><h3>Mercado</h3><p>Precio y variación 24 h</p></div><Link to="/scanner" className="link-more">Todos →</Link></div>
          <div className="mkt-list">{symbols.map((s) => <MarketRow key={s} symbol={s} price={tickers[s]?.price} change={tickers[s]?.change_pct ?? null} />)}</div>
        </div>

        <div className="glass card">
          <div className="card-head"><div><h3>Estrategias</h3><p>Resultado por estrategia</p></div><Link to="/strategies" className="link-more">Detalle →</Link></div>
          <StrategyBars list={strategies.data ?? []} />
        </div>

        <div className="glass card">
          <div className="card-head"><div><h3>Últimas operaciones</h3><p>Compras y ventas ejecutadas</p></div><Link to="/paper" className="link-more">Historial →</Link></div>
          <div className="trade-list">
            {(trades.data ?? []).length === 0 && <div className="muted-note">Todavía no hay operaciones.</div>}
            {(trades.data ?? []).map((t) => {
              const buy = t.side.toLowerCase() === "buy";
              const c = coin(t.symbol);
              return (
                <div key={t.id} className="trade">
                  <span className={`trade-ic ${buy ? "buy" : "sell"}`}>{buy ? Icon.arrowDown : Icon.arrowUp}</span>
                  <div className="trade-main"><b>{buy ? "Compra" : "Venta"} {c.base}</b><span>{strategyName(t.strategy)} · {new Date(t.ts).toLocaleTimeString("es-ES", { hour: "2-digit", minute: "2-digit" })}</span></div>
                  <div className="trade-val"><b>{buy ? "−" : "+"}{usd(t.value)}</b><span>@ {price(t.fill_price)}</span></div>
                </div>
              );
            })}
          </div>
        </div>
      </div>
    </div>
  );
}

/* ------------------------------------------------------------------ pieces */

function Kpi({ label, value, tone, icon }: { label: string; value: string; tone?: "up" | "down"; icon?: React.ReactNode }) {
  return (
    <div className="kpi">
      <span className="kpi-l">{icon && <i className={tone}>{icon}</i>}{label}</span>
      <span className="kpi-v">{value}<em>USDT</em></span>
    </div>
  );
}

function Metric({ label, value }: { label: string; value: string }) {
  return <div className="metric"><span>{label}</span><b>{value}</b></div>;
}

function CoinAvatar({ symbol, size = 36 }: { symbol: string; size?: number }) {
  const c = coin(symbol);
  return <span className="coin" style={{ width: size, height: size, ["--c" as string]: c.color }}>{c.base.slice(0, c.base.length > 3 ? 2 : c.base.length === 3 ? 1 : 2)}</span>;
}

function PositionCard({ p }: { p: Position }) {
  const c = coin(p.symbol);
  const last = p.last_price ?? p.entry_price;
  const lo = p.stop_price ?? p.entry_price * 0.98, hi = p.take_profit ?? p.entry_price * 1.02;
  const prog = Math.max(0, Math.min(1, (last - lo) / (hi - lo || 1)));
  const entryAt = Math.max(0, Math.min(1, (p.entry_price - lo) / (hi - lo || 1)));
  const pnl = p.unrealized_pnl ?? 0;
  return (
    <div className="glass pos-card">
      <div className="pos-top">
        <CoinAvatar symbol={p.symbol} />
        <div className="pos-name"><b>{c.name}</b><span>{strategyName(p.strategy)}</span></div>
        <div className={`pos-pnl ${pnl >= 0 ? "up" : "down"}`}>{money(pnl)}<span>{p.unrealized_pct != null ? `${sgn(p.unrealized_pct)}${num(Math.abs(p.unrealized_pct), 2)} %` : ""}</span></div>
      </div>
      <div className="pos-track" title="Recorrido entre stop y objetivo">
        <div className="pos-fill" style={{ width: `${prog * 100}%` }} />
        <div className="pos-entry" style={{ left: `${entryAt * 100}%` }} />
        <div className="pos-now" style={{ left: `${prog * 100}%` }} />
      </div>
      <div className="pos-foot">
        <span>Stop <b>{price(p.stop_price)}</b></span>
        <span>Actual <b>{price(last)}</b></span>
        <span>Objetivo <b>{price(p.take_profit)}</b></span>
      </div>
    </div>
  );
}

function MarketRow({ symbol, price: px, change }: { symbol: string; price?: number; change: number | null }) {
  const c = coin(symbol);
  const [spark, setSpark] = useState<number[]>([]);
  useEffect(() => {
    let alive = true;
    const load = () => api.candles(symbol, "1h", 50).then((r) => alive && setSpark(r.candles.slice(-25).map((k) => k.c))).catch(() => {});
    load();
    const t = setInterval(load, 300_000);
    return () => { alive = false; clearInterval(t); };
  }, [symbol]);
  const data = px != null && spark.length ? [...spark.slice(0, -1), px] : spark;
  const up = (change ?? 0) >= 0;
  return (
    <div className="mkt">
      <CoinAvatar symbol={symbol} size={34} />
      <div className="mkt-name"><b>{c.name}</b><span>{c.base}</span></div>
      <Spark data={data} up={up} />
      <div className="mkt-px"><b>{px != null ? price(px) : "—"}</b><span className={up ? "up" : "down"}>{change != null ? `${sgn(change)}${num(Math.abs(change), 2)} %` : "—"}</span></div>
    </div>
  );
}

function Spark({ data, up }: { data: number[]; up: boolean }) {
  if (data.length < 2) return <svg className="spark" />;
  const w = 84, h = 30, lo = Math.min(...data), hi = Math.max(...data), sp = hi - lo || 1;
  const d = data.map((v, i) => `${i ? "L" : "M"}${((i / (data.length - 1)) * w).toFixed(1)},${(h - 3 - ((v - lo) / sp) * (h - 6)).toFixed(1)}`).join("");
  const col = up ? "#9fe0b8" : "#f09a9a";
  return (
    <svg className="spark" viewBox={`0 0 ${w} ${h}`} preserveAspectRatio="none">
      <path d={`${d}L${w},${h}L0,${h}Z`} fill={col} opacity=".08" />
      <path d={d} fill="none" stroke={col} strokeWidth="1.6" strokeLinejoin="round" vectorEffect="non-scaling-stroke" />
    </svg>
  );
}

const BAR_COLORS = ["#f5f5f4", "#d9b062", "#b4b4b0", "#e9cf94", "#8f8f8a", "#d6d6d2"];

function StrategyBars({ list }: { list: { id: string; name: string; enabled: boolean; stats: { trades: number; win_rate: number | null; total_pnl: number }; unrealized_pnl: number; open_positions: number }[] }) {
  if (!list.length) return <div className="muted-note">Cargando estrategias…</div>;
  const rows = list.map((s, i) => ({ ...s, pnl: s.stats.total_pnl + s.unrealized_pnl, color: BAR_COLORS[i % BAR_COLORS.length] }));
  const max = Math.max(1, ...rows.map((r) => Math.abs(r.pnl)));
  return (
    <div className="strat-list">
      {rows.map((r) => (
        <div key={r.id} className={`strat ${r.enabled ? "" : "off"}`}>
          <div className="strat-top">
            <span className="strat-dot" style={{ background: r.color, boxShadow: `0 0 10px ${r.color}` }} />
            <b>{r.name}</b>
            <span className={`strat-pnl ${r.pnl >= 0 ? "up" : "down"}`}>{money(r.pnl)}</span>
          </div>
          <div className="strat-bar"><i style={{ width: `${Math.max(3, (Math.abs(r.pnl) / max) * 100)}%`, background: `linear-gradient(90deg, ${r.color}33, ${r.color})` }} /></div>
          <div className="strat-meta">{r.stats.trades} operaciones · acierto {r.stats.win_rate != null ? `${num(r.stats.win_rate, 0)} %` : "—"} · {r.open_positions} abiertas</div>
        </div>
      ))}
    </div>
  );
}

/** The artwork poster: current image from F:\ORBITAL\art, with navigation when there are several. */
function ArtPoster() {
  const { list, index, current, go, next, prev } = useArt();
  if (!current) {
    return <div className="glass poster poster-empty"><span>Añade imágenes a la carpeta</span><code>{"F:\\ORBITAL\\art"}</code></div>;
  }
  return (
    <div className="poster">
      {list.map((a, i) => <img key={a.url} src={a.url} alt={artTitle(a.name)} className={i === index ? "on" : ""} />)}
      <div className="poster-shade" />
      <div className="poster-cap">
        <span>{String(index + 1).padStart(2, "0")} / {String(list.length).padStart(2, "0")}</span>
        <b>{artTitle(current.name)}</b>
      </div>
      {list.length > 1 && (
        <div className="poster-nav">
          <button onClick={prev} aria-label="Imagen anterior">‹</button>
          <div className="poster-dots">{list.map((a, i) => <i key={a.url} className={i === index ? "on" : ""} onClick={() => go(i)} />)}</div>
          <button onClick={next} aria-label="Imagen siguiente">›</button>
        </div>
      )}
    </div>
  );
}
