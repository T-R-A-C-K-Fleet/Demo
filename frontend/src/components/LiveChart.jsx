import { CartesianGrid, Line, LineChart, ResponsiveContainer, Tooltip, YAxis } from "recharts";
import { CHART_KEYS, SIGNAL } from "../constants.js";

export default function LiveChart({ history, live }) {
  const empty = history.length < 2;
  return (
    <div className="chart">
      <div className="legend">
        {CHART_KEYS.map((k) => {
          const s = SIGNAL[k];
          const v = live[k];
          return (
            <span key={k} className="legend-item">
              <i className="dot" style={{ background: s.color }} />
              {s.name.replace(" temp", "")}
              <b>{v === null || v === undefined ? "-" : v.toFixed(0)}</b>
            </span>
          );
        })}
      </div>
      <div className="chart-body">
        {empty && (
          <p className="chart-empty">
            Waiting for data. Start the emulator, then press Connect and record.
          </p>
        )}
        <ResponsiveContainer width="100%" height="100%">
          <LineChart data={history} margin={{ top: 6, right: 8, bottom: 6, left: 8 }}>
            <CartesianGrid stroke="#26374a" strokeDasharray="2 5" vertical={false} />
            {CHART_KEYS.map((k) => (
              <YAxis key={k} yAxisId={k} hide domain={[SIGNAL[k].min, SIGNAL[k].max]} />
            ))}
            <Tooltip
              contentStyle={{ background: "#16202b", border: "1px solid #2a3b4e", borderRadius: 6 }}
              labelFormatter={() => ""}
              formatter={(v, name) => [v === null ? "-" : Number(v).toFixed(1), SIGNAL[name]?.name ?? name]}
            />
            {CHART_KEYS.map((k) => (
              <Line
                key={k}
                yAxisId={k}
                dataKey={k}
                stroke={SIGNAL[k].color}
                strokeWidth={2}
                dot={false}
                type="monotone"
                isAnimationActive={false}
                connectNulls
              />
            ))}
          </LineChart>
        </ResponsiveContainer>
      </div>
    </div>
  );
}
