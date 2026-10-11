"""Generate a synthetic 1 Hz drive log (sample_drive.csv) to test the pipeline.

Columns match what fleet_sim_gui.py expects. The last third of the drive has a
slow coolant-temperature drift and 'fault_soon' = 1, so you have something to
learn from later. Replace this with your real dataset when you have one.
"""
import csv, math, random

random.seed(7)
N = 1800                       # 30 minutes at 1 row/second
rows, speed, fuel = [], 0.0, 70.0
for t in range(N):
    target = 0 if (t // 90) % 4 == 3 else random.choice([30, 50, 60, 80, 90])
    prev, speed = speed, speed + (target - speed) * 0.05 + random.gauss(0, 0.8)
    speed = max(0.0, speed)
    accel = speed - prev
    rpm = 800 + speed * 28 + max(accel, 0) * 120 + random.gauss(0, 40) if speed > 1 else 780 + random.gauss(0, 25)
    load = min(100, 18 + speed * 0.35 + max(accel, 0) * 9 + random.gauss(0, 2))
    throttle = min(100, 12 + speed * 0.25 + max(accel, 0) * 7 + random.gauss(0, 1.5))
    coolant = 40 + 50 * (1 - math.exp(-t / 300)) + random.gauss(0, 0.4)
    fault = t > N * 2 // 3
    if fault:                                   # simulated cooling problem
        coolant += (t - N * 2 // 3) * 0.03
    fuel -= 0.004 + load * 0.00005
    rows.append({
        "timestamp": t, "rpm": round(rpm), "speed_kmh": round(speed, 1),
        "coolant_c": round(coolant, 1), "engine_load_pct": round(load, 1),
        "throttle_pct": round(throttle, 1), "intake_temp_c": round(32 + random.gauss(0, 0.5)),
        "maf_gs": round(2 + rpm * load / 9000, 2), "fuel_level_pct": round(fuel, 1),
        "battery_v": round(14.0 + random.gauss(0, 0.08), 2), "fault_soon": int(fault),
    })
with open("sample_drive.csv", "w", newline="") as f:
    w = csv.DictWriter(f, fieldnames=list(rows[0])); w.writeheader(); w.writerows(rows)
print("wrote sample_drive.csv with", len(rows), "rows")
