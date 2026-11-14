import { useRef, useState } from "react";
import Card from "./Card.jsx";
import { SIGNAL } from "../constants.js";

function Slider({ name, value, onChange, onCommit }) {
  const s = SIGNAL[name];
  return (
    <label className="slider">
      <span className="slider-head">
        <span>Manual {s.name.toLowerCase()}</span>
        <output style={{ color: s.color }}>
          {value} {s.unit}
        </output>
      </span>
      <input
        type="range"
        min={s.min}
        max={s.max}
        value={value}
        style={{ accentColor: s.color }}
        onChange={(e) => onChange(Number(e.target.value))}
        onPointerUp={(e) => onCommit(Number(e.currentTarget.value))}
        onKeyUp={(e) => onCommit(Number(e.currentTarget.value))}
      />
    </label>
  );
}

function datasetSummary(d) {
  const parts = [`${d.name}: ${d.rows} rows.`];
  if (d.used?.length) parts.push(`Used: ${d.used.join(", ")}.`);
  if (d.missing?.length) parts.push(`Not in file (emulator defaults): ${d.missing.join(", ")}.`);
  if (d.extra?.length) parts.push(`Extra columns for CAN: ${d.extra.slice(0, 6).join(", ")}${d.extra.length > 6 ? "…" : ""}.`);
  return parts.join(" ");
}

export default function FeedCard({ status, dataset, progress, act }) {
  const fileRef = useRef(null);
  const [rate, setRate] = useState("1");
  const [loop, setLoop] = useState(false);
  const [manual, setManual] = useState({ rpm: 800, speed: 0, coolant: 90 });

  const upload = (e) => {
    const file = e.target.files?.[0];
    if (!file) return;
    const form = new FormData();
    form.append("file", file);
    act("/dataset", form);
    e.target.value = "";
  };

  const commit = (key, value) => {
    const next = { ...manual, [key]: value };
    setManual(next);
    act("/manual", next);
  };

  return (
    <Card step="2" title="Feed data into the emulator">
      <div className="row">
        <input ref={fileRef} type="file" accept=".csv" hidden onChange={upload} />
        <button className="btn" onClick={() => fileRef.current.click()}>
          Load CSV…
        </button>
        <label className="field inline">
          <span>Rows/second</span>
          <input value={rate} onChange={(e) => setRate(e.target.value)} inputMode="decimal" size={5} />
        </label>
        <label className="check">
          <input type="checkbox" checked={loop} onChange={(e) => setLoop(e.target.checked)} />
          Loop
        </label>
      </div>
      <p className="muted small">
        {dataset ? datasetSummary(dataset) : "No dataset loaded. Use a CSV with columns like rpm, speed_kmh, coolant_c."}
      </p>
      <div className="row">
        <button
          className="btn primary"
          disabled={status.replay}
          onClick={() => act("/replay/start", { rate: Number(rate) || 1, loop })}
        >
          Start replay
        </button>
        <button className="btn danger" disabled={!status.replay} onClick={() => act("/replay/stop")}>
          Stop
        </button>
        <span className="muted small">{progress}</span>
      </div>
      <div className="sliders">
        {["rpm", "speed", "coolant"].map((k) => (
          <Slider
            key={k}
            name={k}
            value={manual[k]}
            onChange={(v) => setManual((m) => ({ ...m, [k]: v }))}
            onCommit={(v) => commit(k, v)}
          />
        ))}
      </div>
    </Card>
  );
}
