import { useState } from "react";
import Card from "./Card.jsx";

export default function EmulatorCard({ status, act }) {
  const [port, setPort] = useState("35000");
  const [scenario, setScenario] = useState("car");

  return (
    <Card step="1" title="Emulator">
      <div className="row">
        <label className="field">
          <span>TCP port</span>
          <input value={port} onChange={(e) => setPort(e.target.value)} inputMode="numeric" size={7} />
        </label>
        <label className="field">
          <span>Scenario</span>
          <input value={scenario} onChange={(e) => setScenario(e.target.value)} size={10} />
        </label>
      </div>
      <div className="row">
        <button
          className="btn primary"
          disabled={status.emulator}
          onClick={() => act("/emulator/start", { port: Number(port), scenario: scenario.trim() || "car" })}
        >
          Start emulator
        </button>
        <button className="btn danger" disabled={!status.emulator} onClick={() => act("/emulator/stop")}>
          Stop
        </button>
      </div>
    </Card>
  );
}
