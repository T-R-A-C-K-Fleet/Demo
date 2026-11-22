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

const fleetVehicles = [
  { id: "TRK-101", driver: "A. Reyes", status: "Ready", engine: 81, voltage: 12.6, fuel: 7.6, rulDays: 120, rulPercent: 85 },
  { id: "TRK-102", driver: "M. Chen", status: "On a mission", engine: 94, voltage: 12.4, fuel: 8.9, rulDays: 18, rulPercent: 76 },
  { id: "TRK-103", driver: "S. Okafor", status: "Ready", engine: 110, voltage: 13.1, fuel: 7.9, rulDays: 96, rulPercent: 92 },
  { id: "TRK-104", driver: "L. Novak", status: "On a mission", engine: 108, voltage: 12.1, fuel: 9.8, rulDays: 3, rulPercent: 68 },
  { id: "TRK-105", driver: "J. Haddad", status: "Ready", engine: 83, voltage: 12.8, fuel: 7.2, rulDays: 140, rulPercent: 88 },
  { id: "TRK-106", driver: "P. Silva", status: "Out of commission", engine: 106, voltage: 12.5, fuel: 8.4, rulDays: 27, rulPercent: 35 },
  { id: "TRK-107", driver: "K. Tanaka", status: "Ready", engine: 93, voltage: 12.9, fuel: 7.7, rulDays: 74, rulPercent: 81 },
];

const recentAlerts = [
  { vehicle: "TRK-106", message: "RUL below 40% threshold", time: "Sample data", severity: "fault" },
  { vehicle: "TRK-102", message: "Coolant temperature rising", time: "14 min ago", severity: "warning" },
  { vehicle: "TRK-106", message: "Brake pad wear at 80%", time: "1 h ago", severity: "warning" },
  { vehicle: "TRK-103", message: "Service due in 6 days", time: "3 h ago", severity: "info" },
];

const vehicleToSimulator = {
  "TRK-101": "V02",
  "TRK-104": "V01",
};

const simulatorToVehicle = Object.fromEntries(
  Object.entries(vehicleToSimulator).map(([vehicle, simulator]) => [simulator, vehicle])
);

function formatFailureEta(seconds) {
  if (!Number.isFinite(seconds)) return "Failure risk detected";
  const minutes = Math.ceil(seconds / 60);
  return minutes <= 1 ? "Failure predicted within 1 minute" : `Failure predicted in about ${minutes} minutes`;
}

export default function App() {
  const t = useTelemetry();
  const [tab, setTab] = useState("obd");
  const [vehicle, setVehicle] = useState("V01");
  const [fleetVehicle, setFleetVehicle] = useState("TRK-104");
  const [fleetFilter, setFleetFilter] = useState("All");
  const [error, setError] = useState("");
  const liveRul = t.live?.rul;
  const liveSimulatorId = t.live?.vehicle_id;
  const liveFleetId = simulatorToVehicle[liveSimulatorId] || liveSimulatorId || fleetVehicle;
  const statusForVehicle = (item) =>
    liveRul?.status === "failed" && liveFleetId === item.id ? "Failed" : item.status;
  const visibleVehicles = fleetVehicles.filter((item) => fleetFilter === "All" || statusForVehicle(item) === fleetFilter);
  const averageFuel = fleetVehicles.reduce((total, item) => total + item.fuel, 0) / fleetVehicles.length;
  const activeAlerts = fleetVehicles.filter((item) => statusForVehicle(item) !== "Ready").length;
  const servicesDue = fleetVehicles.filter((item) => item.rulDays <= 30).length;
  const liveFailure = liveRul && ["degrading", "failed"].includes(liveRul.status)
    ? {
        vehicle: liveFleetId,
        message: liveRul.status === "failed"
          ? "Failure threshold reached"
          : formatFailureEta(liveRul.rul_s),
        time: "Live now",
        severity: liveRul.status === "failed" ? "fault" : "warning",
      }
    : null;
  const displayedAlerts = liveFailure ? [liveFailure, ...recentAlerts] : recentAlerts;
  const selectedLiveVehicle = fleetVehicles.find((item) => item.id === fleetVehicle);
  const liveData = liveFleetId === fleetVehicle ? t.live : null;
  const liveRulForSelection = liveData?.rul;

  const selectFleetVehicle = (id) => {
    setFleetVehicle(id);
    setVehicle(vehicleToSimulator[id] || id);
  };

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
        <div className="nav-inner">
          <a className="nav-brand" href="#fleet" aria-label="T.R.A.C.K. home">T.R.A.C.K.</a>
          <nav className="nav-links" aria-label="Main navigation">
            <a href="#fleet">Home</a>
            <a href="#fleet-table">Vehicles</a>
            <a href="#alerts">Alerts</a>
            <a href="#telemetry">Live data</a>
          </nav>
          <a className="nav-dashboard" href="#fleet">Dashboard</a>
        </div>
      </header>

      {error && (
        <div className="notice" role="alert">
          <span>{error}</span>
          <button className="btn ghost" onClick={() => setError("")} aria-label="Dismiss">
            Dismiss
          </button>
        </div>
      )}

      <section className="fleet-overview" id="fleet" aria-labelledby="fleet-heading">
        <div className="overview-heading">
          <h1 id="fleet-heading">Fleet overview</h1>
          <div className="fleet-filters" role="group" aria-label="Filter vehicles by status">
            {["All", "Ready", "On a mission", "Failed", "Out of commission"].map((filter) => (
              <button
                type="button"
                key={filter}
                className={`filter-chip ${fleetFilter === filter ? "active" : ""}`}
                aria-pressed={fleetFilter === filter}
                onClick={() => setFleetFilter(filter)}
              >
                {filter}
              </button>
            ))}
          </div>
        </div>
        <p className="sample-note">Sample fleet data · select a vehicle to use its ID in live diagnostics</p>
        {liveFailure && (
          <div className={`live-failure-alert ${liveFailure.severity}`} role="alert">
            <span className="live-alert-indicator" aria-hidden="true" />
            <div>
              <strong>{liveFailure.vehicle} · {liveFailure.message}</strong>
              <span>{liveRul.status === "failed" ? "Vehicle failure detected. Inspect before returning it to service." : "Predicted from live vehicle health."}</span>
            </div>
            <span className="live-label">LIVE</span>
          </div>
        )}

        <div className="fleet-stats" aria-label="Fleet summary">
          <article className="metric-card">
            <strong>{fleetVehicles.length}</strong><span>Vehicles tracked</span>
          </article>
          <article className="metric-card">
            <strong>{activeAlerts}</strong><span>Active alerts</span>
          </article>
          <article className="metric-card">
            <strong>{averageFuel.toFixed(1)}</strong><span>Avg fuel use (L/100 km)</span>
          </article>
          <article className="metric-card">
            <strong>{servicesDue}</strong><span>Service due within 30 days</span>
          </article>
        </div>

        <div className="overview-grid">
          <section className="dashboard-panel fleet-table-panel" id="fleet-table" aria-label="Fleet vehicles">
            <div className="fleet-table-wrap">
              <table className="fleet-table">
                <thead>
                  <tr>
                    <th scope="col">Vehicle</th>
                    <th scope="col">Driver</th>
                    <th scope="col">Status</th>
                    <th scope="col">Oil Temp °C</th>
                    <th scope="col">Voltage</th>
                    <th scope="col">Fuel</th>
                    <th scope="col">RUL (%)</th>
                  </tr>
                </thead>
                <tbody>
                  {visibleVehicles.map((item) => {
                    const status = statusForVehicle(item);
                    return (
                    <tr key={item.id} className={`${fleetVehicle === item.id ? "selected " : ""}${status === "Failed" ? "failed" : ""}`}>
                      <td><button className="vehicle-link" onClick={() => selectFleetVehicle(item.id)}>{item.id}</button></td>
                      <td>{item.driver}</td>
                      <td><span className={`status-tag ${status === "Ready" ? "ready" : status === "On a mission" ? "on-mission" : status === "Failed" ? "failed" : "out"}`}>{status}</span></td>
                      <td>{liveData && liveFleetId === item.id ? Number(liveData.coolant ?? item.engine).toFixed(1) : item.engine}</td>
                      <td>{liveData && liveFleetId === item.id
                        ? Number(liveData.voltage ?? item.voltage).toFixed(1)
                        : item.voltage.toFixed(1)}</td>
                      <td>{item.fuel.toFixed(1)} L/100 km</td>
                      <td>{liveRul && liveFleetId === item.id && Number.isFinite(liveRul.health_index)
                        ? `${Math.round(liveRul.health_index * 100)}%`
                        : `${item.rulPercent}%`}</td>
                    </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </section>
          <aside className="dashboard-aside">
            <section className="dashboard-panel alerts-panel" id="alerts" aria-labelledby="alerts-heading">
              <h2 id="alerts-heading">Recent alerts</h2>
              <ul className="alert-list">
                {displayedAlerts.map((alert, index) => (
                  <li key={`${alert.vehicle}-${alert.message}`}>
                    <span className={`alert-dot ${alert.severity}`} />
                    <div>
                      <p><strong>{alert.vehicle}:</strong> {alert.message}</p>
                      <time>{alert.time}</time>
                    </div>
                    {liveFailure && index === 0 && <span className="live-label">LIVE</span>}
                  </li>
                ))}
              </ul>
            </section>
            <section className="dashboard-panel live-vehicle-panel" aria-labelledby="live-vehicle-heading">
              <h2 id="live-vehicle-heading">Selected vehicle · {fleetVehicle}</h2>
              {liveData ? (
                <dl className="live-vehicle-grid">
                  <div><dt>RPM</dt><dd>{Number(liveData.rpm ?? 0).toFixed(0)}</dd></div>
                  <div><dt>Speed</dt><dd>{Number(liveData.speed ?? 0).toFixed(1)} km/h</dd></div>
                  <div><dt>Coolant</dt><dd>{Number(liveData.coolant ?? 0).toFixed(1)} °C</dd></div>
                  <div><dt>Voltage</dt><dd>{Number(liveData.voltage ?? 0).toFixed(2)} V</dd></div>
                  <div><dt>Fuel</dt><dd>{Number(liveData.fuel ?? 0).toFixed(1)}%</dd></div>
                  <div><dt>Health</dt><dd>{liveRulForSelection ? `${Math.round(liveRulForSelection.health_index * 100)}%` : "-"}</dd></div>
                </dl>
              ) : (
                <p className="live-vehicle-empty">
                  {selectedLiveVehicle
                    ? `${vehicleToSimulator[fleetVehicle] || fleetVehicle} is mapped. Start the simulator to stream live data.`
                    : "Select a vehicle to view its live simulator data."}
                </p>
              )}
            </section>
          </aside>
        </div>
      </section>

      <details className="ops-section" id="telemetry">
        <summary>
          <span>Live telemetry &amp; diagnostics</span>
          <StatusPills connected={t.connected} status={t.status} />
        </summary>
        <div className="ops-content">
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
      </details>
    </div>
  );
}
