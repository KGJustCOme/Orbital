// Smooth equity area chart (SVG) with baseline, axes and hover tooltip. Used on Inicio.
import { useEffect, useMemo, useRef, useState } from "react";
import { usd } from "../lib/format";

export interface EqPoint { t: number; v: number }

export default function EquityChart({ points, base, height = 250 }: { points: EqPoint[]; base?: number; height?: number }) {
  const box = useRef<HTMLDivElement>(null);
  const [w, setW] = useState(600);
  const [hover, setHover] = useState<number | null>(null);
  useEffect(() => {
    if (!box.current) return;
    const ro = new ResizeObserver((e) => setW(Math.max(200, e[0].contentRect.width)));
    ro.observe(box.current);
    return () => ro.disconnect();
  }, []);

  const PAD = { l: 8, r: 64, t: 16, b: 28 };
  const geo = useMemo(() => {
    if (points.length < 2) return null;
    const vals = points.map((p) => p.v);
    let lo = Math.min(...vals, base ?? Infinity), hi = Math.max(...vals, base ?? -Infinity);
    const padV = (hi - lo || Math.abs(hi) * 0.001 || 1) * 0.15; lo -= padV; hi += padV;
    const t0 = points[0].t, t1 = points[points.length - 1].t || t0 + 1;
    const iw = w - PAD.l - PAD.r, ih = height - PAD.t - PAD.b;
    const x = (t: number) => PAD.l + ((t - t0) / (t1 - t0 || 1)) * iw;
    const y = (v: number) => PAD.t + (1 - (v - lo) / (hi - lo)) * ih;
    const xy = points.map((p) => [x(p.t), y(p.v)] as const);
    let d = `M${xy[0][0]},${xy[0][1]}`;
    for (let i = 1; i < xy.length; i++) {
      const [x0, y0] = xy[i - 1], [x1, y1] = xy[i];
      const cx = (x0 + x1) / 2;
      d += `C${cx},${y0} ${cx},${y1} ${x1},${y1}`;
    }
    const area = `${d}L${xy[xy.length - 1][0]},${PAD.t + ih}L${xy[0][0]},${PAD.t + ih}Z`;
    const ticks = Array.from({ length: 4 }, (_, i) => lo + ((hi - lo) * (i + 0.5)) / 4);
    const span = t1 - t0;
    const xt = Array.from({ length: 5 }, (_, i) => t0 + (span * i) / 4);
    return { d, area, xy, ticks, xt, y, x, ih, span };
  }, [points, base, w, height]);

  if (!geo) return <div ref={box} className="eq-empty" style={{ height }}>La curva de capital aparecerá con los primeros datos.</div>;
  const fmtT = (t: number) => geo.span > 36 * 3600e3
    ? new Date(t).toLocaleDateString("es-ES", { day: "numeric", month: "short" })
    : new Date(t).toLocaleTimeString("es-ES", { hour: "2-digit", minute: "2-digit" });
  const up = points[points.length - 1].v >= (base ?? points[0].v);
  const hp = hover != null ? points[hover] : null;

  const onMove = (e: React.MouseEvent<SVGSVGElement>) => {
    const r = e.currentTarget.getBoundingClientRect();
    const mx = e.clientX - r.left;
    let best = 0, bd = Infinity;
    geo.xy.forEach(([px], i) => { const dd = Math.abs(px - mx); if (dd < bd) { bd = dd; best = i; } });
    setHover(best);
  };

  return (
    <div ref={box} className="eq-box" style={{ height }}>
      <svg width={w} height={height} onMouseMove={onMove} onMouseLeave={() => setHover(null)}>
        <defs>
          <linearGradient id="eqLine" x1="0" x2="1"><stop offset="0" stopColor="#77776f" /><stop offset=".6" stopColor="#ffffff" /><stop offset="1" stopColor="#d9b062" /></linearGradient>
          <linearGradient id="eqFill" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stopColor="#ffffff" stopOpacity=".2" /><stop offset="1" stopColor="#ffffff" stopOpacity="0" /></linearGradient>
          <pattern id="eqHatch" width="7" height="7" patternUnits="userSpaceOnUse" patternTransform="rotate(45)"><line x1="0" y1="0" x2="0" y2="7" stroke="rgba(255,255,255,.035)" strokeWidth="3" /></pattern>
        </defs>
        {geo.ticks.map((v) => (
          <g key={v}>
            <line x1={PAD.l} x2={w - PAD.r} y1={geo.y(v)} y2={geo.y(v)} stroke="rgba(255,255,255,.045)" />
            <text x={w - PAD.r + 10} y={geo.y(v) + 4} className="eq-axis">{usd(v, 0)}</text>
          </g>
        ))}
        {geo.xt.map((t, i) => <text key={i} x={geo.x(t)} y={height - 8} className="eq-axis" textAnchor={i === 0 ? "start" : i === 4 ? "end" : "middle"}>{fmtT(t)}</text>)}
        <path d={geo.area} fill="url(#eqHatch)" />
        <path d={geo.area} fill="url(#eqFill)" />
        {base != null && <line x1={PAD.l} x2={w - PAD.r} y1={geo.y(base)} y2={geo.y(base)} stroke="rgba(255,255,255,.22)" strokeDasharray="3 5" />}
        <path d={geo.d} fill="none" stroke="url(#eqLine)" strokeWidth="2.2" strokeLinecap="round" style={{ filter: "drop-shadow(0 4px 12px rgba(255,255,255,.35))" }} />
        {(() => { const [lx, ly] = geo.xy[geo.xy.length - 1]; return <><circle cx={lx} cy={ly} r="9" fill={up ? "rgba(217,176,98,.22)" : "rgba(240,154,154,.2)"} className="eq-pulse" /><circle cx={lx} cy={ly} r="4" fill="#fff" stroke={up ? "#d9b062" : "#f09a9a"} strokeWidth="2" /></>; })()}
        {hp && hover != null && (
          <g>
            <line x1={geo.xy[hover][0]} x2={geo.xy[hover][0]} y1={PAD.t} y2={PAD.t + geo.ih} stroke="rgba(255,255,255,.18)" />
            <circle cx={geo.xy[hover][0]} cy={geo.xy[hover][1]} r="5" fill="#d9b062" stroke="#fff" strokeWidth="2" />
          </g>
        )}
      </svg>
      {hp && hover != null && (
        <div className="eq-tip" style={{ left: Math.min(Math.max(geo.xy[hover][0] - 70, 0), w - 150), top: Math.max(geo.xy[hover][1] - 74, 0) }}>
          <div className="eq-tip-t">{new Date(hp.t).toLocaleString("es-ES", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" })}</div>
          <div className="eq-tip-v">{usd(hp.v)} <span>USDT</span></div>
          {base != null && <div className={hp.v >= base ? "up" : "down"}>{hp.v >= base ? "+" : "−"}{usd(Math.abs(hp.v - base))} vs inicio</div>}
        </div>
      )}
    </div>
  );
}
