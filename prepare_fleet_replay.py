"""Prepare a browser replay from an aligned CSV using Demo's RUL estimator.

Usage: python prepare_fleet_replay.py input.csv output.json
"""
import argparse
import csv
import json
from datetime import datetime
from math import isfinite
from pathlib import Path

from rul import RULEstimator

SIGNALS = ("rpm", "speed", "coolant", "load", "throttle", "intake", "maf", "fuel", "voltage")


def prepare(source, destination):
    estimators = {}
    latest = {}
    last_second = {}
    frames = []
    start = None
    previous = None
    day_offset = 0
    with source.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        required = {"timestamp", "vehicle_id", *SIGNALS}
        if not required.issubset(reader.fieldnames or []):
            raise ValueError("CSV is missing required signal columns")
        for row in reader:
            vehicle = row["vehicle_id"].strip()
            if not vehicle:
                continue
            clock = datetime.strptime(row["timestamp"].strip(), "%H:%M:%S.%f")
            seconds = clock.hour * 3600 + clock.minute * 60 + clock.second + clock.microsecond / 1e6
            if previous is not None and seconds < previous - 43200:
                day_offset += 86400
            previous = seconds
            seconds += day_offset
            if start is None:
                start = seconds
            elapsed = seconds - start
            values = latest.setdefault(vehicle, {})
            for signal in SIGNALS:
                try:
                    value = float(row[signal])
                except (TypeError, ValueError):
                    continue
                if isfinite(value):
                    values[signal] = value
            estimator = estimators.setdefault(vehicle, RULEstimator())
            result = estimator.update({**values, "timestamp": elapsed})
            second = int(elapsed)
            if last_second.get(vehicle) != second:
                frames.append({"vehicle_id": vehicle, "time": row["timestamp"], "elapsed": elapsed,
                               **values, "rul": result})
                last_second[vehicle] = second
    if not frames:
        raise ValueError("CSV contains no usable readings")
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(json.dumps({"source": source.name, "frames": frames},
                                      separators=(",", ":"), allow_nan=False), encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("source", type=Path)
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    prepare(args.source, args.destination)
