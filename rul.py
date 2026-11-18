"""Baseline RUL estimator for streamed OBD-II frames.

Idea: turn raw signals into 0..1 health scores, combine them into one health
index (HI), fit a line to HI over a rolling window, and extrapolate to HI = 0.
No training needed; the same features can feed a Ridge model later.
"""
from collections import deque
from datetime import datetime
from math import isfinite

import numpy as np

# --- tunable thresholds (made-up but plausible; adjust to your CSV) ---------
COOLANT_OK, COOLANT_FAIL = 95.0, 110.0   # degC, only judged once warmed up
COOLANT_WARM = 80.0                      # below this the engine is still warming up
VOLT_OK, VOLT_FAIL = 13.8, 12.5          # V, charging voltage sagging = failing alternator/battery
MAF_DRIFT_FAIL = 0.30                    # 30% drop in maf/load vs. baseline = failing
WINDOW = 60                              # frames in the rolling window
MIN_FRAMES = 20                          # frames before we report anything
BASELINE_FRAMES = 30                     # frames used to learn the maf/load baseline
HORIZON_S = 3600.0                       # RUL beyond this is shown as "> 1 h"
HI_ALERT = 0.9                           # only predict once health has dropped below this
MIN_SLOPE = 1e-4                         # HI units per second; ignores sensor-noise slopes


def _clip01(x: float) -> float:
    return float(min(1.0, max(0.0, x)))


def _ts(frame: dict) -> float:
    raw = frame.get("timestamp")
    if isinstance(raw, (int, float)):
        value = float(raw)
    else:
        text = str(raw).strip()
        if not text:
            raise ValueError("timestamp is required")
        value = datetime.fromisoformat(text.replace("Z", "+00:00")).timestamp()
    if not isfinite(value):
        raise ValueError("timestamp must be finite")
    return value


def _value(frame: dict, *names: str) -> float | None:
    for name in names:
        if name not in frame:
            continue
        try:
            value = float(frame[name])
        except (TypeError, ValueError):
            continue
        if isfinite(value):
            return value
    return None


class RULEstimator:
    """One instance per vehicle. Call update(frame) for every incoming frame."""

    def __init__(self):
        self.t = deque(maxlen=WINDOW)
        self.hi = deque(maxlen=WINDOW)
        self._ratios = []
        self._recent = deque(maxlen=15)   # smooths the noisy maf/load ratio
        self._ratio_base = None
        self._rul_smooth = None

    def _scores(self, f: dict) -> dict:
        coolant = _value(f, "coolant", "coolant_c", "coolant_temp")
        volt = _value(f, "voltage", "battery_v", "control_module_voltage")
        load = _value(f, "load", "engine_load_pct", "engine_load")
        maf = _value(f, "maf", "maf_gs")

        s_cool = 1.0
        if coolant is not None:
            s_cool = 1.0 if coolant < COOLANT_WARM else _clip01(
                (COOLANT_FAIL - coolant) / (COOLANT_FAIL - COOLANT_OK))
        s_volt = 1.0 if volt is None else _clip01(
            (volt - VOLT_FAIL) / (VOLT_OK - VOLT_FAIL))

        s_maf = 1.0
        if load is not None and maf is not None and load > 15:
            self._recent.append(maf / load)
            ratio = float(np.mean(self._recent))
            if self._ratio_base is None:
                self._ratios.append(ratio)
                if len(self._ratios) >= BASELINE_FRAMES:
                    self._ratio_base = float(np.median(self._ratios))
                    if not isfinite(self._ratio_base) or abs(self._ratio_base) < 1e-9:
                        self._ratio_base = None
            elif abs(self._ratio_base) >= 1e-9:
                drift = max(0.0, (self._ratio_base - ratio) / self._ratio_base)
                s_maf = _clip01(1.0 - drift / MAF_DRIFT_FAIL)
        return {"coolant": s_cool, "voltage": s_volt, "airflow": s_maf}

    def update(self, frame: dict) -> dict:
        if not isinstance(frame, dict):
            raise TypeError("frame must be a dictionary")
        scores = self._scores(frame)
        hi = min(scores.values())              # weakest link
        try:
            timestamp = _ts(frame)
        except (TypeError, ValueError, KeyError) as exc:
            return {
                "health_index": round(hi, 3),
                "scores": {k: round(v, 3) for k, v in scores.items()},
                "rul_s": None,
                "status": "calibrating",
                "error": str(exc),
            }
        self.t.append(timestamp)
        self.hi.append(hi)

        out = {"health_index": round(hi, 3), "scores": {k: round(v, 3) for k, v in scores.items()},
               "rul_s": None, "status": "calibrating"}
        if len(self.t) < MIN_FRAMES:
            return out

        t = np.array(self.t, dtype=float) - timestamp
        health = np.array(self.hi, dtype=float)
        if np.ptp(t) < 1.0:
            return out
        slope, intercept = np.polyfit(t, health, 1)
        if not isfinite(slope) or not isfinite(intercept):
            return out
        hi_now = float(np.clip(intercept, 0.0, 1.0))  # fitted HI at t=0, less noisy than last point

        if hi_now <= 0.02:
            out.update(status="failed", rul_s=0.0)
        elif hi_now > HI_ALERT or slope > -MIN_SLOPE:
            self._rul_smooth = None
            out.update(status="stable")        # healthy, or too flat to trust -> no finite RUL
        else:
            raw = hi_now / -slope
            self._rul_smooth = raw if self._rul_smooth is None else 0.6 * self._rul_smooth + 0.4 * raw
            out.update(status="degrading" if self._rul_smooth <= HORIZON_S else "stable",
                       rul_s=round(min(self._rul_smooth, HORIZON_S), 1))
        return out
