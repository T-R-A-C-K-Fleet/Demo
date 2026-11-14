import { useState } from "react";
import CanTables from "./CanTables.jsx";

const INTERFACES = ["virtual", "slcan", "pcan", "kvaser", "vector", "socketcan"];
const DEFAULT_INFO =
  "Receive-only: this tool never transmits on a real bus. 'virtual' is a built-in simulated vehicle fed by your dataset.";

export default function CanPanel({ status, vehicle, info, stat, frames, signals, act, clear }) {
  const [iface, setIface] = useState("virtual");
  const [channel, setChannel] = useState("fleet");
  const [bitrate, setBitrate] = useState("500000");
  const [dbc, setDbc] = useState("fleet_vehicle.dbc");
  const [raw, setRaw] = useState(false);

  const start = () => {
    clear();
    act("/can/start", {
      interface: iface,
      channel: channel.trim(),
      bitrate: Number(bitrate) || 500000,
      dbc: dbc.trim(),
      raw,
      vehicle: vehicle.trim() || "V01",
    });
  };

  return (
    <div className="canpanel">
      <div className="row spread">
        <div className="row">
          <label className="field">
            <span>Interface</span>
            <select value={iface} onChange={(e) => setIface(e.target.value)}>
              {INTERFACES.map((i) => (
                <option key={i}>{i}</option>
              ))}
            </select>
          </label>
          <label className="field">
            <span>Channel</span>
            <input value={channel} onChange={(e) => setChannel(e.target.value)} size={14} />
          </label>
          <label className="field">
            <span>Bitrate</span>
            <input value={bitrate} onChange={(e) => setBitrate(e.target.value)} inputMode="numeric" size={9} />
          </label>
          <label className="check low">
            <input type="checkbox" checked={raw} onChange={(e) => setRaw(e.target.checked)} />
            Log every raw frame
          </label>
        </div>
        <div className="row">
          <button className="btn primary" disabled={status.can} onClick={start}>
            Start CAN
          </button>
          <button className="btn danger" disabled={!status.can} onClick={() => act("/can/stop")}>
            Stop
          </button>
        </div>
      </div>

      <label className="field wide">
        <span>DBC file (path on the server)</span>
        <input value={dbc} onChange={(e) => setDbc(e.target.value)} />
      </label>

      <div className="row spread statusline">
        <p className="muted small">{info || DEFAULT_INFO}</p>
        <code className="muted small">{stat}</code>
      </div>

      <CanTables frames={frames} signals={signals} />
    </div>
  );
}
