"""Make a fake OBD-II CSV with a vehicle that wears out, so RUL has something to predict.
V01 degrades (coolant creeps up, voltage sags); V02 stays healthy.
Columns match the simulator's frame, plus true_rul_s (ignore/drop when streaming)."""
import numpy as np
import pandas as pd

rng = np.random.default_rng(7)
N = 1800                                   # 30 min at 1 frame/s
start = pd.Timestamp("2026-11-18T21:00:00")
rows = []
for vid, wears in (("V01", True), ("V02", False)):
    fail_at = None
    for i in range(N):
        warm = min(1.0, i / 240)                         # engine warms up over 4 min
        coolant = 30 + 62 * warm + rng.normal(0, 0.6)
        volt = 13.9 + rng.normal(0, 0.05)
        load = np.clip(35 + 10 * np.sin(i / 40) + rng.normal(0, 4), 8, 90)
        maf = load * 0.23 + rng.normal(0, 0.3)
        if wears and i > 400:                            # wear starts at t=400s
            k = (i - 400) / 1000
            coolant += 22 * k
            volt -= 1.6 * k
        rows.append(dict(
            timestamp=(start + pd.Timedelta(seconds=i)).isoformat(),
            vehicle_id=vid,
            rpm=round(1600 + 600 * np.sin(i / 55) + rng.normal(0, 40), 1),
            speed=round(float(np.clip(40 + 25 * np.sin(i / 70) + rng.normal(0, 3), 0, 120)), 1),
            coolant=round(coolant, 1), load=round(load, 2),
            throttle=round(float(np.clip(load * 0.8 + rng.normal(0, 2), 0, 100)), 2),
            intake=round(32 + rng.normal(0, 0.5), 1), maf=round(maf, 2),
            fuel=round(80 - i * 0.004, 1), voltage=round(volt, 2)))
df = pd.DataFrame(rows).sort_values(["timestamp", "vehicle_id"]).reset_index(drop=True)

# ground-truth RUL for V01: seconds until coolant hits 110 C
v1 = df[df.vehicle_id == "V01"]
hit = v1[v1.coolant >= 110].timestamp.min()
df["true_rul_s"] = np.nan
if pd.notna(hit):
    m = df.vehicle_id == "V01"
    df.loc[m, "true_rul_s"] = (pd.to_datetime(hit) - pd.to_datetime(df.loc[m, "timestamp"])).dt.total_seconds().clip(lower=0)
df.to_csv("telemetry_with_wear.csv", index=False)
print(df.shape, "V01 hits 110C at", hit)
