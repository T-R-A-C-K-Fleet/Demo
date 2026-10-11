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

# ---- look & feel
BG, PANEL, PANEL2, BORDER = "#0e151d", "#16202b", "#1d2a38", "#2a3b4e"
FG, MUTED = "#e8eef5", "#8296ac"
ACCENT, GREEN, RED, AMBER = "#3ea6ff", "#3ddc97", "#ff6b6b", "#ffb454"
FONT = "Segoe UI" if os.name == "nt" else "Helvetica"
MONO = "Consolas" if os.name == "nt" else "Courier"
SIG_COLOR = {"rpm": "#ff6b6b", "speed": "#4dabf7", "coolant": "#51cf66", "load": "#ffa94d", "throttle": "#da77f2",
             "intake": "#66d9e8", "maf": "#ffd43b", "fuel": "#a9e34b", "voltage": "#f783ac"}
RANGES = {"rpm": (0, 7000), "speed": (0, 200), "coolant": (40, 130), "load": (0, 100), "throttle": (0, 100),
          "intake": (-10, 80), "maf": (0, 50), "fuel": (0, 100), "voltage": (10, 16)}
WARN = {"rpm": 6000, "coolant": 105}          # tile bar turns red above these values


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
        self.setup_style()
        self.build()
        root.protocol("WM_DELETE_WINDOW", self.close)
        self.tick()

    # ----------------------------------------------------------------- style
    def setup_style(self):
        r = self.root
        r.configure(bg=BG)
        for opt, val in (("background", PANEL2), ("foreground", FG), ("selectBackground", "#1f4e79"),
                         ("selectForeground", FG)):
            r.option_add("*TCombobox*Listbox." + opt, val)
        s = ttk.Style(r)
        s.theme_use("clam")
        s.configure(".", background=PANEL, foreground=FG, fieldbackground=PANEL2, bordercolor=BORDER,
                    lightcolor=PANEL, darkcolor=PANEL, troughcolor=BG, focuscolor=PANEL, font=(FONT, 10))
        s.configure("Muted.TLabel", foreground=MUTED)
        # buttons
        s.configure("TButton", background=PANEL2, foreground=FG, bordercolor=BORDER, lightcolor=PANEL2,
                    darkcolor=PANEL2, padding=(12, 5), relief="flat", focuscolor=PANEL2)
        s.map("TButton", background=[("active", "#2a3b50"), ("pressed", "#33475f")])
        s.configure("Accent.TButton", background=ACCENT, foreground="#06121f", bordercolor=ACCENT,
                    lightcolor=ACCENT, darkcolor=ACCENT, focuscolor=ACCENT, font=(FONT, 10, "bold"))
        s.map("Accent.TButton", background=[("active", "#63b8ff"), ("pressed", "#2f8fdc")])
        s.configure("Danger.TButton", background="#3a2328", foreground="#ff9a9a", bordercolor="#5a2f36",
                    lightcolor="#3a2328", darkcolor="#3a2328", focuscolor="#3a2328")
        s.map("Danger.TButton", background=[("active", "#4d2c33"), ("pressed", "#5e353d")])
        # inputs
        s.configure("TEntry", fieldbackground=PANEL2, foreground=FG, insertcolor=FG, bordercolor=BORDER,
                    lightcolor=BORDER, darkcolor=BORDER, padding=4)
        s.map("TEntry", bordercolor=[("focus", ACCENT)], lightcolor=[("focus", ACCENT)], darkcolor=[("focus", ACCENT)])
        s.configure("TCombobox", fieldbackground=PANEL2, background=PANEL2, foreground=FG, arrowcolor=MUTED,
                    bordercolor=BORDER, lightcolor=BORDER, darkcolor=BORDER, padding=4,
                    selectbackground=PANEL2, selectforeground=FG)
        s.map("TCombobox", fieldbackground=[("readonly", PANEL2)], bordercolor=[("focus", ACCENT)])
        s.configure("TCheckbutton", background=PANEL, foreground=FG, indicatorbackground=PANEL2,
                    indicatorforeground=ACCENT, bordercolor=BORDER)
        s.map("TCheckbutton", indicatorbackground=[("selected", ACCENT)], background=[("active", PANEL)])
        # tabs
        s.configure("TNotebook", background=BG, borderwidth=0, tabmargins=(0, 4, 0, 0))
        s.configure("TNotebook.Tab", background=BG, foreground=MUTED, padding=(18, 8), borderwidth=0,
                    font=(FONT, 10, "bold"))
        s.map("TNotebook.Tab", background=[("selected", PANEL), ("active", PANEL2)],
              foreground=[("selected", ACCENT), ("active", FG)])
        # tables
        s.configure("Treeview", background=PANEL2, fieldbackground=PANEL2, foreground=FG, rowheight=24,
                    borderwidth=0, font=(MONO, 9))
        s.map("Treeview", background=[("selected", "#1f4e79")], foreground=[("selected", FG)])
        s.configure("Treeview.Heading", background="#243447", foreground=MUTED, relief="flat",
                    font=(FONT, 8, "bold"), padding=(6, 5))
        s.map("Treeview.Heading", background=[("active", "#2c4058")])
        for k in ("rpm", "speed", "coolant"):
            s.configure(k + ".Horizontal.TScale", background=SIG_COLOR[k], troughcolor=PANEL2, bordercolor=BORDER,
                        lightcolor=SIG_COLOR[k], darkcolor=SIG_COLOR[k])
        s.configure("Vertical.TScrollbar", background=BORDER, troughcolor=PANEL, bordercolor=PANEL,
                    arrowcolor=MUTED, lightcolor=BORDER, darkcolor=BORDER)
        s.map("Vertical.TScrollbar", background=[("active", "#3a506a")])

    def card(self, parent, title, step=None):
        """A bordered panel with a title row; returns (outer, body) - grid `outer`, fill `body`."""
        outer = tk.Frame(parent, bg=PANEL, highlightthickness=1, highlightbackground=BORDER)
        head = tk.Frame(outer, bg=PANEL)
        if title:
            head.pack(fill="x", padx=14, pady=(8, 4))
        if step:
            tk.Label(head, text=str(step), bg=ACCENT, fg="#06121f", font=(FONT, 9, "bold"), width=2).pack(side="left", padx=(0, 10))
        tk.Label(head, text=title, bg=PANEL, fg=FG, font=(FONT, 11, "bold")).pack(side="left")
        body = ttk.Frame(outer)
        body.pack(fill="both", expand=True, padx=14, pady=(0 if title else 10, 10))
        return outer, body

    def pill(self, parent):
        lab = tk.Label(parent, bg=PANEL2, fg=MUTED, font=(FONT, 9, "bold"), padx=12, pady=4,
                       highlightthickness=1, highlightbackground=BORDER)
        lab.pack(side="right", padx=4, pady=(6, 0))
        return lab

    def set_pill(self, label, text, on):
        label.config(text="\u25cf  " + text, fg=GREEN if on else MUTED)

    def set_bar(self, k, v):
        c = self.bars[k]
        c.delete("all")
        if v is None:
            return
        lo, hi = RANGES[k]
        frac = max(0.0, min(1.0, (v - lo) / (hi - lo)))
        colour = RED if k in WARN and v > WARN[k] else SIG_COLOR[k]
        c.create_rectangle(0, 0, c.winfo_width() * frac, c.winfo_height(), fill=colour, width=0)

    # ---------------------------------------------------------------- layout
    def build(self):
        pad = {"padx": 6, "pady": 4}
        root = self.root
        root.columnconfigure(0, weight=1); root.rowconfigure(3, weight=1)

        # header: title + live status pills
        hdr = tk.Frame(root, bg=BG); hdr.grid(row=0, column=0, sticky="ew", padx=14, pady=(12, 6))
        tk.Label(hdr, text="Fleet Data Pipeline", bg=BG, fg=FG, font=(FONT, 18, "bold")).pack(side="left")
        tk.Label(hdr, text="CSV  \u2192  ELM327 emulator  \u2192  python-OBD  \u2192  CSV", bg=BG, fg=MUTED,
                 font=(FONT, 10)).pack(side="left", padx=16, pady=(8, 0))
        self.can_status, self.rec_status, self.emu_status = self.pill(hdr), self.pill(hdr), self.pill(hdr)

        # 1. emulator
        c1, f1 = self.card(root, "Emulator", 1); c1.grid(row=1, column=0, sticky="ew", padx=14, pady=5)
        self.port = tk.StringVar(value="35000"); self.scen = tk.StringVar(value="car")
        ttk.Label(f1, text="TCP port").grid(row=0, column=0, padx=(0, 6)); ttk.Entry(f1, textvariable=self.port, width=7).grid(row=0, column=1)
        ttk.Label(f1, text="Scenario").grid(row=0, column=2, padx=(16, 6)); ttk.Entry(f1, textvariable=self.scen, width=9).grid(row=0, column=3)
        ttk.Button(f1, text="\u25b6  Start", style="Accent.TButton", command=self.start_emu).grid(row=0, column=4, padx=(16, 4))
        ttk.Button(f1, text="\u25a0  Stop", style="Danger.TButton", command=self.stop_emu).grid(row=0, column=5, padx=4)

        # 2. feed data
        c2, f2 = self.card(root, "Feed data into the emulator", 2); c2.grid(row=2, column=0, sticky="ew", padx=14, pady=5)
        self.rate = tk.StringVar(value="1"); self.loop = tk.BooleanVar(value=False)
        ttk.Button(f2, text="Load CSV...", command=self.load_csv).grid(row=0, column=0, padx=(0, 16))
        ttk.Label(f2, text="Rows/second").grid(row=0, column=1, padx=(0, 6)); ttk.Entry(f2, textvariable=self.rate, width=6).grid(row=0, column=2)
        ttk.Checkbutton(f2, text="Loop", variable=self.loop).grid(row=0, column=3, padx=12)
        ttk.Button(f2, text="\u25b6  Start replay", style="Accent.TButton", command=self.start_replay).grid(row=0, column=4, padx=4)
        ttk.Button(f2, text="\u25a0  Stop", style="Danger.TButton", command=self.stop_replay.set).grid(row=0, column=5, padx=4)
        self.progress = ttk.Label(f2, text="", style="Muted.TLabel"); self.progress.grid(row=0, column=6, sticky="w", padx=10)
        self.csv_info = ttk.Label(f2, text="no dataset loaded", style="Muted.TLabel", wraplength=1000, justify="left")
        self.csv_info.grid(row=1, column=0, columnspan=7, sticky="w", pady=(6, 0))
        sl = ttk.Frame(f2); sl.grid(row=2, column=0, columnspan=7, sticky="ew", pady=(8, 0))
        self.sliders = {}
        for i, (key, lo, hi, start) in enumerate([("rpm", 0, 7000, 800), ("speed", 0, 200, 0), ("coolant", 40, 130, 90)]):
            cell = ttk.Frame(sl); cell.grid(row=0, column=i, sticky="ew", padx=(0 if i == 0 else 16, 0)); sl.columnconfigure(i, weight=1)
            head = ttk.Frame(cell); head.pack(fill="x")
            ttk.Label(head, text="Manual %s" % NAMES[key].lower(), style="Muted.TLabel").pack(side="left")
            val = tk.StringVar(value="%d %s" % (start, UNITS[key]))
            tk.Label(head, textvariable=val, bg=PANEL, fg=SIG_COLOR[key], font=(MONO, 10, "bold")).pack(side="right")
            s = ttk.Scale(cell, from_=lo, to=hi, orient="horizontal", style=key + ".Horizontal.TScale",
                          command=lambda v, k=key, sv=val: sv.set("%d %s" % (float(v), UNITS[k])))
            s.set(start); s.pack(fill="x", pady=(3, 0))
            s.bind("<ButtonRelease-1>", self.manual); self.sliders[key] = s
        f2.columnconfigure(6, weight=1)

        # tabs
        nb = ttk.Notebook(root); nb.grid(row=3, column=0, sticky="nsew", padx=14, pady=5)
        f3 = ttk.Frame(nb, padding=10); nb.add(f3, text="3. OBD-II adapter: read and record")
        self.vehicle = tk.StringVar(value="V01"); self.interval = tk.StringVar(value="1")
        ctl = ttk.Frame(f3); ctl.grid(row=0, column=0, columnspan=2, sticky="w")
        ttk.Label(ctl, text="Vehicle ID").grid(row=0, column=0, padx=(0, 6)); ttk.Entry(ctl, textvariable=self.vehicle, width=8).grid(row=0, column=1)
        ttk.Label(ctl, text="Poll every (s)").grid(row=0, column=2, padx=(16, 6)); ttk.Entry(ctl, textvariable=self.interval, width=5).grid(row=0, column=3)
        ttk.Button(ctl, text="\u25cf  Connect and record", style="Accent.TButton", command=self.start_collect).grid(row=0, column=4, padx=(16, 4))
        ttk.Button(ctl, text="\u25a0  Stop", style="Danger.TButton", command=self.stop_collect.set).grid(row=0, column=5, padx=4)
        self.out_info = ttk.Label(f3, text="", style="Muted.TLabel"); self.out_info.grid(row=1, column=0, columnspan=2, sticky="w", pady=(6, 6))
        tiles = ttk.Frame(f3); tiles.grid(row=2, column=0, sticky="nw")
        self.bars = {}
        for i, k in enumerate(KEYS):
            self.vars[k] = tk.StringVar(value="-")
            t = tk.Frame(tiles, bg=PANEL2, highlightthickness=1, highlightbackground=BORDER)
            t.grid(row=i // 3, column=i % 3, padx=4, pady=4, sticky="nsew")
            tk.Label(t, text=NAMES[k].upper(), bg=PANEL2, fg=MUTED, font=(FONT, 8, "bold")).pack(anchor="w", padx=10, pady=(6, 0))
            row = tk.Frame(t, bg=PANEL2); row.pack(fill="x", padx=10)
            tk.Label(row, textvariable=self.vars[k], bg=PANEL2, fg=SIG_COLOR[k], font=(MONO, 16, "bold"), width=7, anchor="w").pack(side="left")
            tk.Label(row, text=UNITS[k], bg=PANEL2, fg=MUTED, font=(FONT, 9)).pack(side="left", pady=(8, 0))
            bar = tk.Canvas(t, height=4, width=150, bg=BG, highlightthickness=0); bar.pack(fill="x", padx=10, pady=(1, 8))
            self.bars[k] = bar
        self.chart = tk.Canvas(f3, width=420, height=220, bg=PANEL2, highlightthickness=1, highlightbackground=BORDER)
        self.chart.grid(row=2, column=1, sticky="nsew", padx=(10, 0), pady=4)
        self.chart.bind("<Configure>", lambda e: self.draw())
        f3.columnconfigure(1, weight=1); f3.rowconfigure(2, weight=1)

        f4 = ttk.Frame(nb, padding=12); nb.add(f4, text="4. CAN bus: raw frames + DBC")
        self.can_if = tk.StringVar(value="virtual"); self.can_ch = tk.StringVar(value="fleet")
        self.can_br = tk.StringVar(value="500000"); self.can_raw = tk.BooleanVar(value=False)
        self.can_dbc = tk.StringVar(value=os.path.join(os.path.dirname(os.path.abspath(__file__)), "fleet_vehicle.dbc"))
        # settings row: Interface / Channel / Bitrate / raw-log toggle, Start + Stop on the right
        cfg = ttk.Frame(f4); cfg.grid(row=0, column=0, sticky="ew")
        ttk.Label(cfg, text="Interface", style="Muted.TLabel").grid(row=0, column=0, sticky="w")
        ttk.Combobox(cfg, textvariable=self.can_if, width=11, values=["virtual", "slcan", "pcan", "kvaser", "vector", "socketcan"]).grid(row=1, column=0, sticky="w", padx=(0, 16))
        ttk.Label(cfg, text="Channel", style="Muted.TLabel").grid(row=0, column=1, sticky="w")
        ttk.Entry(cfg, textvariable=self.can_ch, width=14).grid(row=1, column=1, sticky="w", padx=(0, 16))
        ttk.Label(cfg, text="Bitrate", style="Muted.TLabel").grid(row=0, column=2, sticky="w")
        ttk.Entry(cfg, textvariable=self.can_br, width=10).grid(row=1, column=2, sticky="w", padx=(0, 20))
        ttk.Checkbutton(cfg, text="Log every raw frame", variable=self.can_raw).grid(row=1, column=3, sticky="w")
        ttk.Button(cfg, text="\u25b6  Start CAN", style="Accent.TButton", command=self.start_can).grid(row=1, column=5, padx=(0, 8))
        ttk.Button(cfg, text="\u25a0  Stop", style="Danger.TButton", command=self.can_stop.set).grid(row=1, column=6)
        cfg.columnconfigure(4, weight=1)

        # DBC row: path stretches, Browse sits at the end
        dbc = ttk.Frame(f4); dbc.grid(row=1, column=0, sticky="ew", pady=(8, 0))
        ttk.Label(dbc, text="DBC file", style="Muted.TLabel").grid(row=0, column=0, sticky="w")
        ttk.Entry(dbc, textvariable=self.can_dbc).grid(row=1, column=0, sticky="ew")
        ttk.Button(dbc, text="Browse...", command=lambda: self.can_dbc.set(filedialog.askopenfilename(filetypes=[("DBC", "*.dbc")]) or self.can_dbc.get())).grid(row=1, column=1, padx=(8, 0))
        dbc.columnconfigure(0, weight=1)

        # status line: message on the left, live frame stats on the right
        st = ttk.Frame(f4); st.grid(row=2, column=0, sticky="ew", pady=(6, 6))
        self.can_info = ttk.Label(st, text="Receive-only: this tool never transmits on a real bus. 'virtual' = built-in simulated vehicle fed by your dataset.", wraplength=720, style="Muted.TLabel", justify="left")
        self.can_info.grid(row=0, column=0, sticky="w")
        self.can_stat = ttk.Label(st, text="", font=(MONO, 9), style="Muted.TLabel"); self.can_stat.grid(row=0, column=1, sticky="e", padx=(12, 0))
        st.columnconfigure(0, weight=1)

        # tables: raw frames (wider) + decoded signals, both stretch with the window
        fr = ttk.Frame(f4); fr.grid(row=3, column=0, sticky="nsew")
        self.can_tree = self.make_table(fr, [("id", 60), ("message", 100), ("dlc", 42), ("data", 230), ("hz", 46)], 0, "RAW FRAMES")
        self.sig_tree = self.make_table(fr, [("signal", 140), ("value", 80), ("unit", 55), ("message", 100)], 1, "DECODED SIGNALS")
        fr.columnconfigure(0, weight=3); fr.columnconfigure(1, weight=2); fr.rowconfigure(0, weight=1)
        f4.columnconfigure(0, weight=1); f4.rowconfigure(3, weight=1)

        # log
        c5, f5 = self.card(root, ""); c5.grid(row=4, column=0, sticky="ew", padx=14, pady=(5, 14))
        self.logbox = tk.Text(f5, height=3, width=80, state="disabled", font=(MONO, 9), bg="#0b121a", fg="#a5d6a7",
                              relief="flat", highlightthickness=1, highlightbackground=BORDER, padx=8, pady=6, wrap="word")
        bar = ttk.Scrollbar(f5, orient="vertical", command=self.logbox.yview); self.logbox.configure(yscrollcommand=bar.set)
        self.logbox.pack(side="left", fill="both", expand=True); bar.pack(side="right", fill="y")
        self.logbox.tag_configure("emu", foreground="#6c8aa8")
        self.logbox.tag_configure("err", foreground=RED)
        self.logbox.tag_configure("info", foreground="#a5d6a7")

    def make_table(self, parent, cols, column, title=""):
        box = ttk.Frame(parent); box.grid(row=0, column=column, sticky="nsew", padx=(0 if column == 0 else 10, 0))
        if title:
            ttk.Label(box, text=title, style="Muted.TLabel", font=(FONT, 8, "bold")).pack(anchor="w", pady=(0, 4))
        wrap = ttk.Frame(box); wrap.pack(fill="both", expand=True)
        tree = ttk.Treeview(wrap, columns=[c for c, _ in cols], show="headings", height=6)
        bar = ttk.Scrollbar(wrap, orient="vertical", command=tree.yview); tree.configure(yscrollcommand=bar.set)
        for c, w in cols:
            tree.heading(c, text=c.upper(), anchor="w"); tree.column(c, width=w, anchor="w", stretch=c in ("data", "signal"))
        tree.tag_configure("odd", background="#223142")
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
                tree.insert("", "end", iid=r[0], values=r, tags=("odd",) if len(tree.get_children()) % 2 else ())

    # ------------------------------------------------------------- UI updates
    def tick(self):
        try:
            while True:
                kind, val = self.q.get_nowait()
                if kind == "log":
                    tag = "emu" if "[emu]" in val else ("err" if re.search(r"could not|error|fail", val, re.I) else "info")
                    self.logbox.config(state="normal"); self.logbox.insert("end", val + "\n", tag)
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
                        self.set_bar(k, v)
                    for k in self.history:
                        self.history[k].append(val.get(k) or 0)
                    self.draw()
        except queue.Empty:
            pass
        rec = getattr(self, "collector", None) is not None and self.collector.is_alive() and not self.stop_collect.is_set()
        self.set_pill(self.emu_status, "Emulator running" if self.emu.running else "Emulator stopped", self.emu.running)
        self.set_pill(self.rec_status, "Recording" if rec else "Not recording", rec)
        self.set_pill(self.can_status, "CAN active" if not self.can_stop.is_set() else "CAN idle", not self.can_stop.is_set())
        self.root.after(200, self.tick)

    def draw(self):
        c = self.chart; c.delete("all")
        w, h = c.winfo_width(), c.winfo_height()
        if w < 80 or h < 80:
            return
        L, R, T, B = 12, 14, 34, 14
        pw, ph = w - L - R, h - T - B
        for i in range(5):                                   # faint horizontal grid
            y = T + ph * i / 4
            c.create_line(L, y, w - R, y, fill="#26374a", dash=(2, 4))
        series = (("rpm", 6000, SIG_COLOR["rpm"], "RPM"), ("speed", 180, SIG_COLOR["speed"], "Speed"),
                  ("coolant", 130, SIG_COLOR["coolant"], "Coolant"))
        if all(len(self.history[k]) < 2 for k, *_ in series):
            c.create_text(w / 2, h / 2, fill=MUTED, font=(FONT, 10), justify="center",
                          text="Waiting for data...\nStart the emulator, then press Connect and record")
        x = L
        for k, hi, colour, name in series:
            pts = list(self.history[k])
            c.create_oval(x, 12, x + 8, 20, fill=colour, outline="")
            c.create_text(x + 14, 16, anchor="w", fill=FG if pts else MUTED, font=(FONT, 9, "bold"),
                          text="%s  %s" % (name, ("%.0f" % pts[-1]) if pts else "-"))
            x += 130
            if len(pts) > 1:
                step = pw / (self.history[k].maxlen - 1)     # newest sample sits at the right edge
                xy = []
                for i, v in enumerate(pts):
                    xy += [L + pw - (len(pts) - 1 - i) * step, T + ph - min(max(v, 0), hi) / hi * ph]
                c.create_line(*xy, fill=colour, width=2, smooth=True)
                c.create_oval(xy[-2] - 3, xy[-1] - 3, xy[-2] + 3, xy[-1] + 3, fill=colour, outline="")

    def close(self):
        self.stop_replay.set(); self.stop_collect.set(); self.can_stop.set(); self.emu.stop(); self.root.destroy()


if __name__ == "__main__":
    root = tk.Tk()
    root.geometry("1100x%d" % min(850, root.winfo_screenheight() - 80))
    root.minsize(960, 640)
    App(root)
    root.mainloop()