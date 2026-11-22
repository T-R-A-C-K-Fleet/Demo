"""
mock_server.py - a fake backend so the React UI can be built and tested before the real simulator
is wired in. It speaks the same API contract the frontend expects (see frontend/README.md).

    pip install fastapi "uvicorn[standard]" python-multipart
    uvicorn mock_server:app --port 8000
"""
import asyncio
import csv
import io
import math
import time
import pandas as pd
from datetime import datetime, timezone
from contextlib import asynccontextmanager
from collections import defaultdict

from fastapi import FastAPI, File, HTTPException, UploadFile, WebSocket, WebSocketDisconnect
from pydantic import BaseModel
from rul import RULEstimator

state = {"emulator": False, "recording": False, "can": False, "replay": False, "vehicle": "V01"}
dataset = None
clients: set[asyncio.Queue] = set()
estimators = defaultdict(RULEstimator)


def publish(kind, payload):
    for q in clients:
        q.put_nowait({"type": kind, "payload": payload})


def log(msg):
    publish("log", time.strftime("%H:%M:%S ") + msg)


def set_state(**kw):
    state.update(kw)
    publish("status", dict(state))


# ------------------------------------------------------------------ fake data
def sample(t):
    vehicle_id = state["vehicle"]
    frame = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "vehicle_id": vehicle_id,
        "rpm": round(2500 + 1500 * math.sin(t / 3), 1),
        "speed": round(80 + 50 * math.sin(t / 5), 1),
        "coolant": round(min(112, 60 + (t % 120) / 2), 1),
        "load": round(45 + 20 * math.sin(t / 4), 1),
        "throttle": round(30 + 15 * math.sin(t / 2), 1),
        "intake": round(33 + 3 * math.sin(t / 9), 1),
        "maf": round(12.5 + 4 * math.sin(t / 3), 2),
        "fuel": round(max(5, 80 - (t % 600) / 8), 1),
        "voltage": 12.4 if vehicle_id == "V01" else round(13.9 + 0.3 * math.sin(t), 2),
    }
    frame["rul"] = estimators[vehicle_id].update(frame)
    return frame


async def ticker():
    n = 0
    while True:
        await asyncio.sleep(0.25)
        n += 1
        t = time.time()
        if n % 4 == 0 and state["emulator"] and (state["recording"] or state["replay"]):
            publish("data", sample(t))
            if state["replay"]:
                publish("progress", f"row {n // 4 % 1200 + 1} / 1200")
        if state["can"]:
            s = sample(t)
            publish("can", [
                ["0x100", "Engine", "8", "11 22 33 44 55 66 77 88", "10"],
                ["0x200", "Body", "8", f"{n % 256:02X} 00 00 00 00 00 00 00", "5"],
                ["0x300", "Fuel", "4", "AA BB CC DD", "2"],
            ])
            publish("cansig", [
                ["rpm", str(round(s["rpm"])), "rpm", "Engine"],
                ["speed", str(round(s["speed"])), "km/h", "Engine"],
                ["fuel", str(round(s["fuel"])), "%", "Fuel"],
            ])
            publish("canstat", f"frames {n * 17}  rate 68/s")


@asynccontextmanager
async def lifespan(_app):
    task = asyncio.create_task(ticker())
    yield
    task.cancel()


app = FastAPI(lifespan=lifespan)


# ------------------------------------------------------------------ requests
class EmuStart(BaseModel):
    port: int = 35000
    scenario: str = "car"


class ReplayStart(BaseModel):
    rate: float = 1.0
    loop: bool = False


class Manual(BaseModel):
    rpm: float
    speed: float
    coolant: float


class CollectStart(BaseModel):
    vehicle: str = "V01"
    interval: float = 1.0


class CanStart(BaseModel):
    interface: str = "virtual"
    channel: str = "fleet"
    bitrate: int = 500000
    dbc: str = "fleet_vehicle.dbc"
    raw: bool = False
    vehicle: str = "V01"


def need_emulator():
    if not state["emulator"]:
        raise HTTPException(409, "Start the emulator first.")


@app.get("/api/status")
async def get_status():
    return {**state, "dataset": dataset}


@app.post("/api/emulator/start")
async def emulator_start(b: EmuStart):
    if not state["emulator"]:
        set_state(emulator=True)
        log(f"emulator started on port {b.port} (scenario {b.scenario})")
        publish("log", "[emu] ELM327 ready")
    return state


@app.post("/api/emulator/stop")
async def emulator_stop():
    set_state(emulator=False, replay=False, recording=False)
    log("emulator stopped")
    return state


@app.post("/api/dataset")
async def dataset_upload(file: UploadFile = File(...)):
    global dataset
    text = (await file.read()).decode("utf-8-sig", errors="replace")
    reader = csv.DictReader(io.StringIO(text))
    rows = sum(1 for _ in reader)
    cols = [c.strip() for c in (reader.fieldnames or [])]
    dataset = {"name": file.filename, "rows": rows, "used": cols[:6], "missing": [], "extra": cols[6:]}
    publish("dataset", dataset)
    return dataset


@app.post("/api/replay/start")
async def replay_start(b: ReplayStart):
    need_emulator()
    if not dataset:
        raise HTTPException(409, "Load a CSV first.")
    set_state(replay=True)
    return state


@app.post("/api/replay/stop")
async def replay_stop():
    set_state(replay=False)
    publish("progress", "replay finished")
    return state


@app.post("/api/manual")
async def manual(b: Manual):
    log(f"manual values: rpm={b.rpm:g} speed={b.speed:g} coolant={b.coolant:g}")
    return state


@app.post("/api/collect/start")
async def collect_start(b: CollectStart):
    need_emulator()
    set_state(recording=True, vehicle=b.vehicle)
    publish("out", f"recording to collected_{b.vehicle}_demo.csv")
    return state


@app.post("/api/collect/stop")
async def collect_stop():
    set_state(recording=False)
    publish("out", "saved collected_demo.csv")
    return state


@app.post("/api/can/start")
async def can_start(b: CanStart):
    publish("can_reset", None)
    set_state(can=True)
    log(f"CAN: interface={b.interface} channel={b.channel}")
    publish("canout", "CAN running. Receiving frames.")
    return state


@app.post("/api/can/stop")
async def can_stop():
    set_state(can=False)
    return state


@app.websocket("/ws")
async def ws(sock: WebSocket):
    await sock.accept()
    q: asyncio.Queue = asyncio.Queue()
    clients.add(q)
    await sock.send_json({"type": "status", "payload": dict(state)})   # snapshot on connect
    if dataset:
        await sock.send_json({"type": "dataset", "payload": dataset})
    try:
        while True:
            await sock.send_json(await q.get())
    except (WebSocketDisconnect, RuntimeError):
        pass
    finally:
        clients.discard(q)

@app.websocket("/ws/telemetry")
async def telemetry(ws: WebSocket):
    await ws.accept()
    df = pd.read_csv("telemetry_with_wear.csv")      # your simulator's CSV
    for frame in df.drop(columns=["true_rul_s"], errors="ignore").to_dict("records"):
        frame["rul"] = estimators[frame["vehicle_id"]].update(frame)   # <-- the only new line
        await ws.send_json(frame)
        await asyncio.sleep(0.05)                    # replay speed; 1.0 = real time
