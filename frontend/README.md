# Fleet Data Pipeline: React front end

## Run it

```bash
cd frontend
npm install
npm run dev          # http://localhost:5173  (proxies /api and /ws to port 8000)
```

Backend in another terminal, from the project root. Until the real server exists, use the mock:

```bash
pip install fastapi "uvicorn[standard]" python-multipart
uvicorn mock_server:app --port 8000
```

Production: `npm run build`, then serve `frontend/dist` from FastAPI:

```python
from fastapi.staticfiles import StaticFiles
app.mount("/", StaticFiles(directory="frontend/dist", html=True), name="ui")   # after the API routes
```

## API contract

All request and response bodies are JSON unless noted. Errors use an HTTP 4xx and `{"detail": "message"}`;
the UI shows `detail` in a banner (e.g. 409 `"Start the emulator first."`).

| Method + path | Body | Maps to (Tk app) |
|---|---|---|
| `GET /api/status` | none | pills |
| `POST /api/emulator/start` | `{port, scenario}` | `start_emu` |
| `POST /api/emulator/stop` | none | `stop_emu` |
| `POST /api/dataset` | multipart `file` (CSV) | `load_csv` / `load_dataset` |
| `POST /api/replay/start` | `{rate, loop}` | `start_replay` |
| `POST /api/replay/stop` | none | `stop_replay.set()` |
| `POST /api/manual` | `{rpm, speed, coolant}` | `manual` |
| `POST /api/collect/start` | `{vehicle, interval}` | `start_collect` |
| `POST /api/collect/stop` | none | `stop_collect.set()` |
| `POST /api/can/start` | `{interface, channel, bitrate, dbc, raw, vehicle}` | `start_can` |
| `POST /api/can/stop` | none | `can_stop.set()` |

### WebSocket `/ws`

Server to browser only. Every message is `{"type": ..., "payload": ...}`. These are the same events the Tk app
puts on `self.q`.

| type | payload | Tk equivalent |
|---|---|---|
| `status` | `{emulator, recording, can, replay}` (booleans, partial updates OK) | the three status pills |
| `data` | `{rpm, speed, coolant, load, throttle, intake, maf, fuel, voltage}` (numbers or `null`) | `"data"` |
| `log` | string | `"log"` |
| `progress` | string, e.g. `"row 3 / 1200"` | `"progress"` |
| `out` | string, e.g. `"recording to ..."` | `"out"` |
| `dataset` | `{name, rows, used[], missing[], extra[]}` | `csv_info` text |
| `canout` | string | `"canout"` |
| `canstat` | string | `"canstat"` |
| `can` | rows `[[id, message, dlc, data, hz], ...]` (upserted by `id`) | `"can"` |
| `cansig` | rows `[[signal, value, unit, message], ...]` (upserted by `signal`) | `"cansig"` |
| `can_reset` | `null` | clears both CAN tables |

On connect the server should send one `status` message (and `dataset` if one is loaded) so a freshly opened
page shows the current state. Send `can` / `cansig` batches about 5 to 10 times a second, not per frame.

## Layout

```
src/
  main.jsx, App.jsx, styles.css
  api.js                   fetch helper, throws Error(detail)
  constants.js             the 9 signals: names, units, ranges, colours
  hooks/useTelemetry.js    WebSocket + reducer: live values, history, log, CAN rows
  components/
    StatusPills, EmulatorCard, FeedCard, RecordBar,
    Tiles, LiveChart, CanPanel, CanTables, LogPanel, Card
```
