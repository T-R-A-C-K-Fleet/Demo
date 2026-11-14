// Same nine signals, units, ranges and colours as the Tk GUI.
export const SIGNALS = [
  { key: "rpm",      name: "Engine RPM",      unit: "rpm",  color: "#ff6b6b", min: 0,   max: 7000, warn: 6000, decimals: 0 },
  { key: "speed",    name: "Speed",           unit: "km/h", color: "#4dabf7", min: 0,   max: 200,  decimals: 1 },
  { key: "coolant",  name: "Coolant temp",    unit: "°C",   color: "#51cf66", min: 40,  max: 130,  warn: 105, decimals: 1 },
  { key: "load",     name: "Engine load",     unit: "%",    color: "#ffa94d", min: 0,   max: 100,  decimals: 1 },
  { key: "throttle", name: "Throttle",        unit: "%",    color: "#da77f2", min: 0,   max: 100,  decimals: 1 },
  { key: "intake",   name: "Intake air temp", unit: "°C",   color: "#66d9e8", min: -10, max: 80,   decimals: 1 },
  { key: "maf",      name: "Air flow (MAF)",  unit: "g/s",  color: "#ffd43b", min: 0,   max: 50,   decimals: 2 },
  { key: "fuel",     name: "Fuel level",      unit: "%",    color: "#a9e34b", min: 0,   max: 100,  decimals: 1 },
  { key: "voltage",  name: "Module voltage",  unit: "V",    color: "#f783ac", min: 10,  max: 16,   decimals: 2 },
];

export const SIGNAL = Object.fromEntries(SIGNALS.map((s) => [s.key, s]));

// The three signals drawn on the live chart; each gets its own hidden axis so they share one plot.
export const CHART_KEYS = ["rpm", "speed", "coolant"];

export const HISTORY_LENGTH = 150;
export const LOG_LENGTH = 200;
