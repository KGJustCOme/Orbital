import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";
import Shell from "./components/Shell";
import { LiveProvider } from "./lib/store";
import { ArtProvider } from "./lib/art";
import { Component, Suspense, lazy, type ReactNode } from "react";
import { Banner, Skeleton } from "./components/ui";
import Home from "./pages/Home";

// Home is the landing page and stays in the main bundle; every other page (and the charting library
// most of them use) is loaded on first visit, so the desktop window opens faster.
const Overview = lazy(() => import("./pages/Overview"));
const Scanner = lazy(() => import("./pages/Scanner"));
const Strategies = lazy(() => import("./pages/Strategies"));
const Signals = lazy(() => import("./pages/Signals"));
const PaperTrading = lazy(() => import("./pages/PaperTrading"));
const Risk = lazy(() => import("./pages/Risk"));
const Analytics = lazy(() => import("./pages/Analytics"));
const Activity = lazy(() => import("./pages/Activity"));
const SettingsPage = lazy(() => import("./pages/Settings"));

/** A page chunk that fails to load (e.g. the app was updated while open) shows a way out instead of a blank screen. */
class PageBoundary extends Component<{ children: ReactNode }, { failed: boolean }> {
  state = { failed: false };
  static getDerivedStateFromError() { return { failed: true }; }
  render() {
    if (!this.state.failed) return this.props.children;
    return (
      <div className="page"><Banner kind="critical">
        No se ha podido cargar esta página. <button className="btn sm" onClick={() => location.reload()}>Recargar</button>
      </Banner></div>
    );
  }
}

export default function App() {
  return (
    <LiveProvider>
      <ArtProvider>
      <BrowserRouter>
        <Routes>
          <Route path="/live" element={<Navigate to="/" replace />} />
          <Route path="*" element={
            <Shell>
              <PageBoundary>
              <Suspense fallback={<div className="page"><Skeleton rows={8} /></div>}>
              <Routes>
                <Route path="/" element={<Home />} />
                <Route path="/trading" element={<Overview />} />
                <Route path="/scanner" element={<Scanner />} />
                <Route path="/strategies" element={<Strategies />} />
                <Route path="/signals" element={<Signals />} />
                <Route path="/paper" element={<PaperTrading />} />
                <Route path="/risk" element={<Risk />} />
                <Route path="/analytics" element={<Analytics />} />
                <Route path="/activity" element={<Activity />} />
                <Route path="/settings" element={<SettingsPage />} />
                <Route path="*" element={<Home />} />
              </Routes>
              </Suspense>
              </PageBoundary>
            </Shell>
          } />
        </Routes>
      </BrowserRouter>
      </ArtProvider>
    </LiveProvider>
  );
}
