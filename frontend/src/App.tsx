import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";
import Shell from "./components/Shell";
import { LiveProvider } from "./lib/store";
import { ArtProvider } from "./lib/art";
import Overview from "./pages/Overview";
import Scanner from "./pages/Scanner";
import Strategies from "./pages/Strategies";
import Signals from "./pages/Signals";
import PaperTrading from "./pages/PaperTrading";
import Risk from "./pages/Risk";
import Analytics from "./pages/Analytics";
import Activity from "./pages/Activity";
import SettingsPage from "./pages/Settings";
import Home from "./pages/Home";

export default function App() {
  return (
    <LiveProvider>
      <ArtProvider>
      <BrowserRouter>
        <Routes>
          <Route path="/live" element={<Navigate to="/" replace />} />
          <Route path="*" element={
            <Shell>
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
            </Shell>
          } />
        </Routes>
      </BrowserRouter>
      </ArtProvider>
    </LiveProvider>
  );
}
