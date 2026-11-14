import { useCallback, useEffect, useReducer } from "react";
import { HISTORY_LENGTH, LOG_LENGTH } from "../constants.js";

const initial = {
  connected: false,
  status: { emulator: false, recording: false, can: false, replay: false },
  live: {},
  history: [],
  log: [],
  nextLogId: 1,
  progress: "",
  out: "",
  dataset: null,
  canInfo: "",
  canStat: "",
  canFrames: [],
  canSignals: [],
};

// Rows are arrays whose first item is the id (same shape the Tk tables used).
function upsert(list, rows) {
  const next = list.slice();
  for (const r of rows) {
    const i = next.findIndex((x) => x[0] === r[0]);
    if (i >= 0) next[i] = r;
    else next.push(r);
  }
  return next;
}

function reducer(state, action) {
  switch (action.type) {
    case "connected":
      return { ...state, connected: action.value };
    case "clearCan":
      return { ...state, canFrames: [], canSignals: [], canStat: "", canInfo: "" };
    case "msg": {
      const { type, payload } = action.msg;
      switch (type) {
        case "status":
          return { ...state, status: { ...state.status, ...payload } };
        case "data":
          return {
            ...state,
            live: payload,
            history: [...state.history.slice(-(HISTORY_LENGTH - 1)), payload],
          };
        case "log":
          return {
            ...state,
            nextLogId: state.nextLogId + 1,
            log: [...state.log.slice(-(LOG_LENGTH - 1)), { id: state.nextLogId, text: payload }],
          };
        case "progress":
          return { ...state, progress: payload };
        case "out":
          return { ...state, out: payload };
        case "dataset":
          return { ...state, dataset: payload };
        case "canout":
          return { ...state, canInfo: payload };
        case "canstat":
          return { ...state, canStat: payload };
        case "can":
          return { ...state, canFrames: upsert(state.canFrames, payload) };
        case "cansig":
          return { ...state, canSignals: upsert(state.canSignals, payload) };
        case "can_reset":
          return { ...state, canFrames: [], canSignals: [], canStat: "", canInfo: "" };
        default:
          return state;
      }
    }
    default:
      return state;
  }
}

/** Connects to the server's WebSocket (auto-reconnects) and keeps all live state. */
export function useTelemetry() {
  const [state, dispatch] = useReducer(reducer, initial);

  useEffect(() => {
    let ws;
    let timer;
    let closed = false;

    const connect = () => {
      const proto = location.protocol === "https:" ? "wss" : "ws";
      ws = new WebSocket(`${proto}://${location.host}/ws`);
      ws.onopen = () => dispatch({ type: "connected", value: true });
      ws.onclose = () => {
        dispatch({ type: "connected", value: false });
        if (!closed) timer = setTimeout(connect, 1000);
      };
      ws.onmessage = (e) => {
        try {
          dispatch({ type: "msg", msg: JSON.parse(e.data) });
        } catch {
          /* ignore malformed frames */
        }
      };
    };

    connect();
    return () => {
      closed = true;
      clearTimeout(timer);
      if (ws) ws.close();
    };
  }, []);

  const clearCan = useCallback(() => dispatch({ type: "clearCan" }), []);
  return { ...state, clearCan };
}
