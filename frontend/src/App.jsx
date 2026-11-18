import { useCallback, useEffect, useState } from "react";
import { api } from "./api.js";
import { useTelemetry } from "./hooks/useTelemetry.js";
import StatusPills from "./components/StatusPills.jsx";
import EmulatorCard from "./components/EmulatorCard.jsx";
import FeedCard from "./components/FeedCard.jsx";
import Tiles from "./components/Tiles.jsx";
import LiveChart from "./components/LiveChart.jsx";
import RecordBar from "./components/RecordBar.jsx";
import CanPanel from "./components/CanPanel.jsx";
import LogPanel from "./components/LogPanel.jsx";
import RulCard from "./RulCard.jsx";

export default function App() {
  const t = useTelemetry();
  const [tab, setTab] = useState("obd");
  const [vehicle, setVehicle] = useState("V01");
  const [error, setError] = useState("");

  // Every button goes through here: errors from the server (e.g. "Start the emulator first.") show in a banner.
  const act = useCallback(async (path, body) => {
    try {
      setError("");
      return await api(path, body);
    } catch (e) {
      setError(e.message);
      return null;
    }
  }, []);

  useEffect(() => {
    if (!error) return;
    const id = setTimeout(() => setError(""), 8000);
    return () => clearTimeout(id);
  }, [error]);

  return (
    <div className="app">
      <header className="top">
        <div className="brand">
          <h1>Fleet Data Pipeline</h1>
          <p>CSV → ELM327 emulator → python-OBD → CSV</p>
        </div>
        <StatusPills connected={t.connected} status={t.status} />
      </header>

      {error && (
        <div className="notice" role="alert">
          <span>{error}</span>
          <button className="btn ghost" onClick={() => setError("")} aria-label="Dismiss">
            Dismiss
          </button>
        </div>
      )}

      <main className="layout">
        <aside className="side">
          <EmulatorCard status={t.status} act={act} />
          <FeedCard status={t.status} dataset={t.dataset} progress={t.progress} act={act} />
        </aside>

        <section className="main card">
          <div className="tabs" role="tablist">
            <button role="tab" aria-selected={tab === "obd"} className={tab === "obd" ? "on" : ""} onClick={() => setTab("obd")}>
              <span className="step">3</span> Read and record (OBD-II)
            </button>
            <button role="tab" aria-selected={tab === "can"} className={tab === "can" ? "on" : ""} onClick={() => setTab("can")}>
              <span className="step">4</span> CAN bus
            </button>
          </div>

          {tab === "obd" ? (
            <div className="pane" role="tabpanel">
              <RecordBar status={t.status} vehicle={vehicle} setVehicle={setVehicle} out={t.out} act={act} />
              <RulCard frame={t.live} />
              <Tiles live={t.live} />
              <LiveChart history={t.history} live={t.live} />
            </div>
          ) : (
            <div className="pane" role="tabpanel">
              <CanPanel
                status={t.status}
                vehicle={vehicle}
                info={t.canInfo}
                stat={t.canStat}
                frames={t.canFrames}
                signals={t.canSignals}
                act={act}
                clear={t.clearCan}
              />
            </div>
          )}
        </section>
      </main>

      <LogPanel log={t.log} />
    </div>
  );
}
