// Artwork from F:\ORBITAL\art (served by the backend at /api/art). Rotates on a timer; shared by the backdrop and the Inicio poster.
import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from "react";

export interface ArtItem { name: string; url: string }
interface ArtState { list: ArtItem[]; index: number; current: ArtItem | null; go: (i: number) => void; next: () => void; prev: () => void }

const Ctx = createContext<ArtState>({ list: [], index: 0, current: null, go: () => {}, next: () => {}, prev: () => {} });
const ROTATE_MS = 30_000;

export function ArtProvider({ children }: { children: ReactNode }) {
  const [list, setList] = useState<ArtItem[]>([]);
  const [index, setIndex] = useState(0);
  const [tick, setTick] = useState(0); // resets the rotation timer after manual navigation

  useEffect(() => {
    const load = () => fetch("/api/art").then((r) => (r.ok ? r.json() : [])).then((l: ArtItem[]) => setList(Array.isArray(l) ? l : [])).catch(() => {});
    load();
    const t = setInterval(load, 60_000); // pick up images dropped into the folder
    return () => clearInterval(t);
  }, []);

  useEffect(() => {
    if (list.length < 2) return;
    const t = setInterval(() => setIndex((i) => (i + 1) % list.length), ROTATE_MS);
    return () => clearInterval(t);
  }, [list.length, tick]);

  const go = useCallback((i: number) => { setIndex(i); setTick((x) => x + 1); }, []);
  const n = list.length || 1;
  const value: ArtState = {
    list, index: index % n, current: list.length ? list[index % n] : null,
    go, next: () => go((index + 1) % n), prev: () => go((index - 1 + n) % n),
  };
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

export const useArt = () => useContext(Ctx);

/** Human caption from a file name: "01-soi-fon" → "Soi Fon". */
export const artTitle = (name: string) => name.replace(/^\d+[-_ ]*/, "").replace(/[-_]+/g, " ").replace(/\b\w/g, (c) => c.toUpperCase());
