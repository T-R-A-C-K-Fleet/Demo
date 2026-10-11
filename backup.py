"""Fleet data pipeline demo:  CSV dataset -> ELM327-emulator -> python-OBD -> CSV.

  1. Start emulator  : launches `python -m elm -s car -n <port>` in the background
  2. Load CSV/replay : feeds one dataset row per tick into the emulator
  3. Connect/record  : polls the emulator like a real OBD-II adapter and logs to CSV
  4. CAN bus tab     : receive-only CAN logger + DBC decoder (needs python-can and cantools);
                       on the "virtual" interface the dataset is also broadcast as CAN frames

Setup for the CAN tab:  python -m pip install python-can cantools
(files needed next to this script: can_bus.py and fleet_vehicle.dbc)

Setup:  python -m pip install ELM327-emulator      (obd + tkinter come with it / Python)
Run  :  python fleet_sim_gui.py
"""
import csv, datetime, os, queue, re, subprocess, sys, threading, time
import tkinter as tk
from collections import deque
from tkinter import filedialog, messagebox, ttk

# ---- signal table: key, python-OBD command, emulator PID name, CSV aliases, encoder
clamp = lambda v, hi: max(0, min(hi, int(round(v))))
SIGNALS = [
    ("rpm",      "RPM",                    "RPM",                    ["rpm", "engine_rpm"],              lambda v: "%04X" % clamp(v * 4, 65535)),
    ("speed",    "SPEED",                  "SPEED",                  ["speed_kmh", "speed"],             lambda v: "%02X" % clamp(v, 255)),
    ("coolant",  "COOLANT_TEMP",           "COOLANT_TEMP",           ["coolant_c", "coolant_temp"],      lambda v: "%02X" % clamp(v + 40, 255)),
    ("load",     "ENGINE_LOAD",            "ENGINE_LOAD",            ["engine_load_pct", "engine_load"], lambda v: "%02X" % clamp(v * 2.55, 255)),
    ("throttle", "THROTTLE_POS",           "THROTTLE_POS",           ["throttle_pct", "throttle"],       lambda v: "%02X" % clamp(v * 2.55, 255)),
    ("intake",   "INTAKE_TEMP",            "INTAKE_TEMP",            ["intake_temp_c", "intake_temp"],   lambda v: "%02X" % clamp(v + 40, 255)),
    ("maf",      "MAF",                    "MAF",                    ["maf_gs", "maf"],                  lambda v: "%04X" % clamp(v * 100, 65535)),
    ("fuel",     "FUEL_LEVEL",             "FUEL_LEVEL",             ["fuel_level_pct", "fuel_level"],   lambda v: "%02X" % clamp(v * 2.55, 255)),
    ("voltage",  "CONTROL_MODULE_VOLTAGE", "CONTROL_MODULE_VOLTAGE", ["battery_v", "voltage"],           lambda v: "%04X" % clamp(v * 1000, 65535)),
]
KEYS = [s[0] for s in SIGNALS]
UNITS = {"rpm": "rpm", "speed": "km/h", "coolant": "\u00b0C", "load": "%", "throttle": "%",
         "intake": "\u00b0C", "maf": "g/s", "fuel": "%", "voltage": "V"}
NAMES = {"rpm": "Engine RPM", "speed": "Speed", "coolant": "Coolant temp", "load": "Engine load",
         "throttle": "Throttle", "intake": "Intake air temp", "maf": "Air flow (MAF)",
         "fuel": "Fuel level", "voltage": "Module voltage"}
ANSI = re.compile(r"\x1b\[[0-9;]*m|[\x01\x02]")


def pid_command(sig, value):
    return "emulator.answer['%s'] = '<pos_answer>%s</pos_answer>'" % (sig[2], sig[4](value))


def load_dataset(path):
    """Read a CSV and return (rows, matched, missing); rows are {key: float}."""
    with open(path, newline="") as f:
        reader = csv.DictReader(f)
        cols = {c.strip().lower(): c for c in reader.fieldnames}
        colmap = {s[0]: next((cols[a] for a in s[3] if a in cols), None) for s in SIGNALS}
        used, rows = set(colmap.values()), []
        for r in reader:
            try:
                row = {k: float(r[c]) for k, c in colmap.items() if c}
            except (ValueError, TypeError):
                continue                      # skip rows with blanks / text
            for c in cols.values():           # extra numeric columns ride along (used by the CAN simulator)
                if c not in used:
                    try:
                        row[c.strip()] = float(r[c])
                    except (ValueError, TypeError):
                        pass
            rows.append(row)
    matched = [k for k, c in colmap.items() if c]
    return rows, matched, [k for k in KEYS if k not in matched]


class Emulator:
    """Runs ELM327-emulator as a subprocess and sends it commands on stdin."""

    def __init__(self, log):
        self.log, self.proc, self.lock = log, None, threading.Lock()

    @property
    def running(self):
        return self.proc is not None and self.proc.poll() is None

    def start(self, port, scenario):
        flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        self.proc = subprocess.Popen(
            [sys.executable, "-m", "elm", "-s", scenario, "-n", str(port)],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, bufsize=1, creationflags=flags)
        threading.Thread(target=self._drain, daemon=True).start()

    def _drain(self):                         # must keep reading or the pipe fills up
        for line in self.proc.stdout:
            line = ANSI.sub("", line).replace("CMD>", "").strip()
            if line:
                self.log("[emu] " + line)

    def send(self, *cmds):
        if not self.running:
            return
        with self.lock:
            try:
                self.proc.stdin.write("\n".join(cmds) + "\n")
                self.proc.stdin.flush()
            except OSError:
                pass

    def set_values(self, values):
        self.send(*[pid_command(s, values[s[0]]) for s in SIGNALS if s[0] in values])

    def stop(self):
        if self.running:
            self.proc.terminate()


class App:
    def __init__(self, root):
        self.root, self.q = root, queue.Queue()
        self.emu = Emulator(lambda m: self.q.put(("log", m)))
        self.rows, self.stop_replay, self.stop_collect = [], threading.Event(), threading.Event()
        self.history = {k: deque(maxlen=150) for k in ("rpm", "speed", "coolant")}
        self.vars = {}
        self.stop_replay.set()                          # "not replaying" until a replay starts
        self.current = {"rpm": 800, "speed": 0, "coolant": 90, "load": 20, "throttle": 12,
                        "intake": 30, "maf": 3, "fuel": 60, "voltage": 14.0}   # shared with the CAN simulator
        self.can_stop, self.can_sim = threading.Event(), None
        self.can_stop.set()
        root.title("Fleet data pipeline - ELM327 emulator")
        self.build()
        root.protocol("WM_DELETE_WINDOW", self.close)
        self.tick()

    # ---------------------------------------------------------------- layout
    def build(self):
        pad = {"padx": 6, "pady": 4}
        f1 = ttk.LabelFrame(self.root, text="1. Emulator"); f1.grid(row=0, column=0, sticky="nsew", **pad)
        self.port = tk.StringVar(value="35000"); self.scen = tk.StringVar(value="car")
        ttk.Label(f1, text="TCP port").grid(row=0, column=0); ttk.Entry(f1, textvariable=self.port, width=7).grid(row=0, column=1)
        ttk.Label(f1, text="Scenario").grid(row=0, column=2); ttk.Entry(f1, textvariable=self.scen, width=9).grid(row=0, column=3)
        ttk.Button(f1, text="Start", command=self.start_emu).grid(row=0, column=4, **pad)
        ttk.Button(f1, text="Stop", command=self.stop_emu).grid(row=0, column=5, **pad)
        self.emu_status = ttk.Label(f1, text="stopped"); self.emu_status.grid(row=0, column=6)

        f2 = ttk.LabelFrame(self.root, text="2. Feed data into the emulator"); f2.grid(row=1, column=0, sticky="nsew", **pad)
        ttk.Button(f2, text="Load CSV...", command=self.load_csv).grid(row=0, column=0, **pad)
        self.csv_info = ttk.Label(f2, text="no dataset loaded"); self.csv_info.grid(row=0, column=1, columnspan=4, sticky="w")
        self.rate = tk.StringVar(value="1"); self.loop = tk.BooleanVar(value=False)
        ttk.Label(f2, text="Rows/second").grid(row=1, column=0); ttk.Entry(f2, textvariable=self.rate, width=6).grid(row=1, column=1)
        ttk.Checkbutton(f2, text="Loop", variable=self.loop).grid(row=1, column=2)
        ttk.Button(f2, text="Start replay", command=self.start_replay).grid(row=1, column=3, **pad)
        ttk.Button(f2, text="Stop", command=self.stop_replay.set).grid(row=1, column=4, **pad)
        self.progress = ttk.Label(f2, text=""); self.progress.grid(row=1, column=5)
        self.sliders = {}
        for i, (key, lo, hi, start) in enumerate([("rpm", 0, 7000, 800), ("speed", 0, 200, 0), ("coolant", 40, 130, 90)]):
            ttk.Label(f2, text="Manual %s (%s)" % (NAMES[key].lower(), UNITS[key])).grid(row=2 + i, column=0, sticky="e")
            s = tk.Scale(f2, from_=lo, to=hi, orient="horizontal", length=320)
            s.set(start); s.grid(row=2 + i, column=1, columnspan=4, sticky="ew")
            s.bind("<ButtonRelease-1>", self.manual); self.sliders[key] = s

        nb = ttk.Notebook(self.root); nb.grid(row=2, column=0, sticky="nsew", **pad)
        f3 = ttk.Frame(nb); nb.add(f3, text="3. OBD-II adapter: read and record")
        self.vehicle = tk.StringVar(value="V01"); self.interval = tk.StringVar(value="1")
        ttk.Label(f3, text="Vehicle ID").grid(row=0, column=0); ttk.Entry(f3, textvariable=self.vehicle, width=8).grid(row=0, column=1)
        ttk.Label(f3, text="Poll every (s)").grid(row=0, column=2); ttk.Entry(f3, textvariable=self.interval, width=5).grid(row=0, column=3)
        ttk.Button(f3, text="Connect and record", command=self.start_collect).grid(row=0, column=4, **pad)
        ttk.Button(f3, text="Stop", command=self.stop_collect.set).grid(row=0, column=5, **pad)
        self.out_info = ttk.Label(f3, text=""); self.out_info.grid(row=1, column=0, columnspan=6, sticky="w")
        for i, k in enumerate(KEYS):
            self.vars[k] = tk.StringVar(value="-")
            r, c = 2 + i // 3, (i % 3) * 3
            ttk.Label(f3, text=NAMES[k]).grid(row=r, column=c, sticky="e", padx=(8, 2))
            ttk.Label(f3, textvariable=self.vars[k], width=8, anchor="e", font=("Consolas", 11, "bold")).grid(row=r, column=c + 1, sticky="e")
            ttk.Label(f3, text=UNITS[k], width=5).grid(row=r, column=c + 2, sticky="w")
        self.chart = tk.Canvas(f3, width=560, height=150, bg="white", highlightthickness=1, highlightbackground="#999")
        self.chart.grid(row=5, column=0, columnspan=9, **pad)

        f4 = ttk.Frame(nb); nb.add(f4, text="4. CAN bus: raw frames + DBC")
        self.can_if = tk.StringVar(value="virtual"); self.can_ch = tk.StringVar(value="fleet")
        self.can_br = tk.StringVar(value="500000"); self.can_raw = tk.BooleanVar(value=False)
        self.can_dbc = tk.StringVar(value=os.path.join(os.path.dirname(os.path.abspath(__file__)), "fleet_vehicle.dbc"))
        ttk.Label(f4, text="Interface").grid(row=0, column=0, sticky="e")
        ttk.Combobox(f4, textvariable=self.can_if, width=10, values=["virtual", "slcan", "pcan", "kvaser", "vector", "socketcan"]).grid(row=0, column=1)
        ttk.Label(f4, text="Channel").grid(row=0, column=2, sticky="e"); ttk.Entry(f4, textvariable=self.can_ch, width=12).grid(row=0, column=3)
        ttk.Label(f4, text="Bitrate").grid(row=0, column=4, sticky="e"); ttk.Entry(f4, textvariable=self.can_br, width=8).grid(row=0, column=5)
        ttk.Label(f4, text="DBC file").grid(row=1, column=0, sticky="e"); ttk.Entry(f4, textvariable=self.can_dbc, width=52).grid(row=1, column=1, columnspan=4, sticky="w")
        ttk.Button(f4, text="Browse...", command=lambda: self.can_dbc.set(filedialog.askopenfilename(filetypes=[("DBC", "*.dbc")]) or self.can_dbc.get())).grid(row=1, column=5)
        ttk.Checkbutton(f4, text="Log every raw frame", variable=self.can_raw).grid(row=2, column=0, columnspan=2, sticky="w", **pad)
        ttk.Button(f4, text="Start CAN", command=self.start_can).grid(row=2, column=2, **pad)
        ttk.Button(f4, text="Stop", command=self.can_stop.set).grid(row=2, column=3, **pad)
        self.can_info = ttk.Label(f4, text="Receive-only: this tool never transmits on a real bus. 'virtual' = built-in simulated vehicle fed by your dataset.", wraplength=900)
        self.can_info.grid(row=3, column=0, columnspan=6, sticky="w")
        self.can_stat = ttk.Label(f4, text="", font=("Consolas", 9)); self.can_stat.grid(row=4, column=0, columnspan=6, sticky="w")
        fr = ttk.Frame(f4); fr.grid(row=5, column=0, columnspan=6, sticky="nsew", **pad)
        self.can_tree = self.make_table(fr, [("id", 55), ("message", 90), ("dlc", 32), ("data", 190), ("hz", 38)], 0)
        self.sig_tree = self.make_table(fr, [("signal", 125), ("value", 75), ("unit", 45), ("message", 85)], 1)
        fr.columnconfigure(1, weight=1); fr.rowconfigure(0, weight=1)
        f4.columnconfigure(5, weight=1); f4.rowconfigure(5, weight=1)
        self.root.columnconfigure(0, weight=1)

        self.logbox = tk.Text(self.root, height=6, width=80, state="disabled", font=("Consolas", 9))
        self.logbox.grid(row=3, column=0, sticky="nsew", **pad)

    def make_table(self, parent, cols, column):
        box = ttk.Frame(parent); box.grid(row=0, column=column, sticky="nsew", padx=(0, 6))
        tree = ttk.Treeview(box, columns=[c for c, _ in cols], show="headings", height=9)
        bar = ttk.Scrollbar(box, orient="vertical", command=tree.yview); tree.configure(yscrollcommand=bar.set)
        for c, w in cols:
            tree.heading(c, text=c.upper()); tree.column(c, width=w, anchor="w", stretch=False)
        tree.pack(side="left", fill="both", expand=True); bar.pack(side="right", fill="y")
        return tree

    # --------------------------------------------------------------- helpers
    def log(self, msg):
        self.q.put(("log", "%s %s" % (time.strftime("%H:%M:%S"), msg)))

    def start_emu(self):
        if self.emu.running:
            return
        try:
            self.emu.start(int(self.port.get()), self.scen.get().strip() or "car")
        except Exception as e:
            messagebox.showerror("Emulator", "Could not start emulator:\n%s\n\nIs it installed? python -m pip install ELM327-emulator" % e)
            return
        self.log("emulator started on port %s (scenario %s)" % (self.port.get(), self.scen.get()))

    def stop_emu(self):
        self.stop_replay.set(); self.stop_collect.set(); self.emu.stop(); self.log("emulator stopped")

    def load_csv(self):
        path = filedialog.askopenfilename(filetypes=[("CSV files", "*.csv")])
        if not path:
            return
        self.rows, matched, missing = load_dataset(path)
        extra = [k for k in (self.rows[0] if self.rows else {}) if k not in KEYS]
        self.csv_info.config(text="%s: %d rows | used: %s%s%s" % (
            os.path.basename(path), len(self.rows), ", ".join(matched),
            (" | not in file (emulator defaults): " + ", ".join(missing)) if missing else "",
            (" | extra columns (CAN): " + ", ".join(extra[:6]) + ("..." if len(extra) > 6 else "")) if extra else ""))

    def manual(self, _event=None):
        self.current.update({k: s.get() for k, s in self.sliders.items()})
        if self.emu.running and self.stop_replay.is_set():
            self.emu.set_values({k: s.get() for k, s in self.sliders.items()})

    # ---------------------------------------------------------------- replay
    def start_replay(self):
        if not self.emu.running:
            return messagebox.showinfo("Replay", "Start the emulator first.")
        if not self.rows:
            return messagebox.showinfo("Replay", "Load a CSV first.")
        try:
            delay = 1.0 / max(float(self.rate.get()), 0.01)
        except ValueError:
            return
        self.stop_replay.clear()
        threading.Thread(target=self._replay, args=(delay, self.loop.get()), daemon=True).start()

    def _replay(self, delay, loop):
        i, n = 0, len(self.rows)
        while not self.stop_replay.is_set() and self.emu.running:
            self.emu.set_values(self.rows[i]); self.current.update(self.rows[i])
            self.q.put(("progress", "row %d / %d" % (i + 1, n)))
            i += 1
            if i >= n:
                if not loop:
                    break
                i = 0
            time.sleep(delay)
        self.stop_replay.set(); self.q.put(("progress", "replay finished"))

    # --------------------------------------------------------------- collect
    def start_collect(self):
        if not self.emu.running:
            return messagebox.showinfo("Record", "Start the emulator first.")
        if not self.stop_collect.is_set() and getattr(self, "collector", None) and self.collector.is_alive():
            return
        try:
            interval = max(float(self.interval.get()), 0.1)
        except ValueError:
            return
        self.stop_collect.clear()
        self.collector = threading.Thread(
            target=self._collect, args=(interval, self.port.get(), self.vehicle.get()), daemon=True)
        self.collector.start()

    def _collect(self, interval, port, vehicle):
        import obd                                        # imported here so the GUI opens even if missing
        conn = obd.OBD("socket://127.0.0.1:%s" % port, baudrate=38400, fast=False)
        if not conn.is_connected():
            return self.log("collector: could not connect to the emulator")
        path = "collected_%s_%s.csv" % (vehicle, datetime.datetime.now().strftime("%Y%m%d_%H%M%S"))
        self.q.put(("out", "recording to " + os.path.abspath(path)))
        with open(path, "w", newline="") as f:
            w = csv.writer(f); w.writerow(["timestamp", "vehicle_id"] + KEYS)
            while not self.stop_collect.is_set() and self.emu.running:
                t0, row = time.time(), {}
                for key, cmd, *_ in SIGNALS:
                    r = conn.query(obd.commands[cmd])
                    row[key] = None if r.is_null() else round(float(r.value.magnitude), 2)
                w.writerow([datetime.datetime.now().isoformat(timespec="seconds"), vehicle] + [row[k] for k in KEYS])
                f.flush(); self.q.put(("data", row))
                time.sleep(max(0, interval - (time.time() - t0)))
        conn.close(); self.q.put(("out", "saved " + os.path.abspath(path)))

    # ------------------------------------------------------------------- CAN
    def start_can(self):
        if not self.can_stop.is_set():
            return
        try:
            import can_bus, cantools
            db = cantools.database.load_file(self.can_dbc.get(), strict=False)
        except ImportError:
            return messagebox.showinfo("CAN", "Install the CAN libraries first:\n\npython -m pip install python-can cantools")
        except Exception as e:
            return messagebox.showerror("CAN", "Could not load the DBC file:\n%s" % e)
        iface, channel = self.can_if.get().strip(), self.can_ch.get().strip()
        self.can_stop.clear()
        for tree in (self.can_tree, self.sig_tree):
            for row in tree.get_children():
                tree.delete(row)
        self.can_stat.config(text="")
        if iface == "virtual":                          # only simulate on the virtual bus, never on real hardware
            try:
                self.can_sim = can_bus.CanSimulator(db, channel, self.current, self.q)
            except Exception as e:
                self.can_stop.set()
                return messagebox.showerror("CAN", "Could not open the virtual CAN bus:\n%r" % e)
            self.can_sim.start()
        can_bus.CanLogger(db, iface, channel, self.can_br.get(), self.vehicle.get(),
                          self.can_raw.get(), self.q, self.can_stop).start()
        threading.Thread(target=self._watch_can, daemon=True).start()
        import can
        self.log("CAN: python-can %s, cantools %s, interface=%s channel=%s, DBC has %d messages" % (
            can.__version__, cantools.__version__, iface, channel, len(db.messages)))
        self.can_info.config(text="CAN starting... (waiting for frames)")
        self.root.after(3000, self._can_check)

    def _watch_can(self):                               # stops the simulator when logging stops
        self.can_stop.wait()
        if self.can_sim:
            self.can_sim.stop_evt.set(); self.can_sim = None

    def _can_check(self):                               # warn if nothing arrived after 3 s
        if not self.can_stop.is_set() and not self.can_tree.get_children():
            self.can_info.config(text="No CAN frames after 3 s. Interface '%s', channel '%s'. See the log below; "
                                "for a real adapter check COM port, bitrate and wiring." % (self.can_if.get(), self.can_ch.get()))

    def show_can(self, rows, tree=None):
        tree = tree or self.can_tree
        for r in rows:
            if tree.exists(r[0]):
                tree.item(r[0], values=r)
            else:
                tree.insert("", "end", iid=r[0], values=r)

    # ------------------------------------------------------------- UI updates
    def tick(self):
        try:
            while True:
                kind, val = self.q.get_nowait()
                if kind == "log":
                    self.logbox.config(state="normal"); self.logbox.insert("end", val + "\n")
                    self.logbox.see("end"); self.logbox.config(state="disabled")
                elif kind == "progress":
                    self.progress.config(text=val)
                elif kind == "out":
                    self.out_info.config(text=val)
                elif kind == "canout":
                    self.can_info.config(text=val)
                elif kind == "can":
                    self.show_can(val)
                elif kind == "cansig":
                    self.show_can(val, self.sig_tree)
                elif kind == "canstat":
                    self.can_stat.config(text=val)
                elif kind == "data":
                    for k, v in val.items():
                        self.vars[k].set("-" if v is None else ("%.2f" % v if k in ("maf", "voltage") else "%.1f" % v))
                    for k in self.history:
                        self.history[k].append(val.get(k) or 0)
                    self.draw()
        except queue.Empty:
            pass
        self.emu_status.config(text="running" if self.emu.running else "stopped")
        self.root.after(200, self.tick)

    def draw(self):
        c = self.chart; c.delete("all")
        for k, (hi, colour) in {"rpm": (6000, "#d62728"), "speed": (180, "#1f77b4"), "coolant": (130, "#2ca02c")}.items():
            pts = list(self.history[k])
            if len(pts) > 1:
                xy = [(i * 560 / 149, 145 - min(v, hi) / hi * 135) for i, v in enumerate(pts)]
                c.create_line(*[p for xy_ in xy for p in xy_], fill=colour, width=2)
        c.create_text(8, 8, anchor="w", fill="#d62728", text="RPM (0-6000 rpm)")
        c.create_text(150, 8, anchor="w", fill="#1f77b4", text="Speed (0-180 km/h)")
        c.create_text(305, 8, anchor="w", fill="#2ca02c", text="Coolant (0-130 \u00b0C)")

    def close(self):
        self.stop_replay.set(); self.stop_collect.set(); self.can_stop.set(); self.emu.stop(); self.root.destroy()


if __name__ == "__main__":
    root = tk.Tk()
    root.geometry("1000x780")
    App(root)
    root.mainloop()
