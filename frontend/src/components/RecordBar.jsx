import { useState } from "react";

export default function RecordBar({ status, vehicle, setVehicle, out, act }) {
  const [interval, setIntervalValue] = useState("1");

  return (
    <div className="recordbar">
      <div className="row">
        <label className="field inline">
          <span>Vehicle ID</span>
          <input value={vehicle} onChange={(e) => setVehicle(e.target.value)} size={8} />
        </label>
        <label className="field inline">
          <span>Poll every (s)</span>
          <input value={interval} onChange={(e) => setIntervalValue(e.target.value)} inputMode="decimal" size={4} />
        </label>
        <button
          className="btn primary"
          disabled={status.recording}
          onClick={() => act("/collect/start", { vehicle: vehicle.trim() || "V01", interval: Math.max(Number(interval) || 1, 0.1) })}
        >
          Connect and record
        </button>
        <button className="btn danger" disabled={!status.recording} onClick={() => act("/collect/stop")}>
          Stop
        </button>
      </div>
      {out && <p className="muted small">{out}</p>}
    </div>
  );
}
