import { useEffect, useRef } from "react";
import Card from "./Card.jsx";

const kind = (t) => (t.includes("[emu]") ? "emu" : /could not|error|fail/i.test(t) ? "err" : "info");

export default function LogPanel({ log }) {
  const box = useRef(null);
  useEffect(() => {
    if (box.current) box.current.scrollTop = box.current.scrollHeight;
  }, [log]);

  return (
    <Card title="Log" className="logcard">
      <div className="log" ref={box} role="log" aria-live="polite">
        {log.length === 0 && <span className="muted">Nothing yet.</span>}
        {log.map((l) => (
          <div key={l.id} className={"line " + kind(l.text)}>
            {l.text}
          </div>
        ))}
      </div>
    </Card>
  );
}
