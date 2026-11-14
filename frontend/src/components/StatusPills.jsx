function Pill({ on, children, warn }) {
  return (
    <span className={"pill" + (on ? " on" : "") + (warn ? " warn" : "")}>
      <i className="dot" />
      {children}
    </span>
  );
}

export default function StatusPills({ connected, status }) {
  return (
    <div className="pills">
      <Pill on={connected} warn={!connected}>{connected ? "Server connected" : "Server offline"}</Pill>
      <Pill on={status.emulator}>{status.emulator ? "Emulator running" : "Emulator stopped"}</Pill>
      <Pill on={status.recording}>{status.recording ? "Recording" : "Not recording"}</Pill>
      <Pill on={status.can}>{status.can ? "CAN active" : "CAN idle"}</Pill>
    </div>
  );
}
