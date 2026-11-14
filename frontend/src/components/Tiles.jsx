import { SIGNALS } from "../constants.js";

export default function Tiles({ live }) {
  return (
    <div className="tiles">
      {SIGNALS.map((s) => {
        const v = live[s.key];
        const has = v !== null && v !== undefined;
        const pct = has ? Math.max(0, Math.min(1, (v - s.min) / (s.max - s.min))) * 100 : 0;
        const hot = has && s.warn !== undefined && v > s.warn;
        return (
          <div className="tile" key={s.key}>
            <span className="tile-name">{s.name}</span>
            <span className="tile-value" style={{ color: s.color }}>
              {has ? v.toFixed(s.decimals) : "-"}
              <small>{s.unit}</small>
            </span>
            <span className="bar">
              <i style={{ width: pct + "%", background: hot ? "var(--red)" : s.color }} />
            </span>
          </div>
        );
      })}
    </div>
  );
}
