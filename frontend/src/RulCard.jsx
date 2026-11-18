// Shows the RUL fields the backend adds to each frame:
//   frame.rul = { rul_s, status, health_index, scores: { coolant, voltage, airflow } }
// Usage: <RulCard frame={latestFrameForThisVehicle} />

function formatRul(rul) {
  if (rul.status === "calibrating") return "Calibrating";
  if (rul.status === "failed") return "Failure threshold reached";
  if (rul.status === "stable" || rul.rul_s == null) return "No degradation detected";
  const s = rul.rul_s;
  if (s >= 3600) return "More than 1 h";
  const m = Math.floor(s / 60);
  return m > 0 ? `${m} min ${Math.round(s % 60)} s` : `${Math.round(s)} s`;
}

const COLORS = { stable: "#1a7f4b", degrading: "#b26a00", failed: "#b3261e", calibrating: "#6b7280" };

function Bar({ label, value }) {
  const pct = Math.round(value * 100);
  const color = value > 0.66 ? COLORS.stable : value > 0.33 ? COLORS.degrading : COLORS.failed;
  return (
    <div style={{ display: "grid", gridTemplateColumns: "72px 1fr 40px", alignItems: "center", gap: 8, fontSize: 13 }}>
      <span>{label}</span>
      <div style={{ height: 8, background: "rgba(128,128,128,.25)", borderRadius: 4 }}>
        <div style={{ width: `${pct}%`, height: "100%", background: color, borderRadius: 4, transition: "width .3s" }} />
      </div>
      <span style={{ textAlign: "right" }}>{pct}%</span>
    </div>
  );
}

export default function RulCard({ frame }) {
  const rul = frame?.rul;
  if (!rul) return <div>Waiting for data…</div>;
  return (
    <section aria-live="polite" style={{ border: "1px solid rgba(128,128,128,.4)", borderRadius: 8, padding: 16, maxWidth: 360 }}>
      <div style={{ fontSize: 13, opacity: 0.7 }}>Remaining useful life · {frame.vehicle_id}</div>
      <div style={{ fontSize: 26, fontWeight: 600, color: COLORS[rul.status], margin: "4px 0 12px" }}>
        {formatRul(rul)}
      </div>
      <div style={{ display: "grid", gap: 6 }}>
        <Bar label="Overall" value={rul.health_index} />
        <Bar label="Coolant" value={rul.scores.coolant} />
        <Bar label="Voltage" value={rul.scores.voltage} />
        <Bar label="Airflow" value={rul.scores.airflow} />
      </div>
    </section>
  );
}
