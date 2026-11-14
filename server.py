# server.py
import asyncio
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware

app = FastAPI()
app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:5173"],
                   allow_methods=["*"], allow_headers=["*"])
core = Core()
clients: set[asyncio.Queue] = set()

@app.on_event("startup")
async def hook():
    loop = asyncio.get_running_loop()
    def fan_out(kind, payload):                 # called from worker threads
        for q in clients:
            loop.call_soon_threadsafe(q.put_nowait, {"type": kind, "payload": payload})
    core.publish = fan_out

@app.post("/api/replay/start")
def replay(rate: float = 1.0, loop_: bool = False):
    core.start_replay(rate, loop_)
    return core.status()

@app.websocket("/ws")
async def ws(sock: WebSocket):
    await sock.accept()
    q = asyncio.Queue(); clients.add(q)
    try:
        while True:
            await sock.send_json(await q.get())
    except WebSocketDisconnect:
        clients.discard(q)


from fastapi.staticfiles import StaticFiles
app.mount("/", StaticFiles(directory="frontend/dist", html=True), name="ui")