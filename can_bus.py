"""CAN side of the pipeline (python-can + cantools).

VehicleModel : turns the 9 OBD-style values (plus optional extra CSV columns) into ~36 CAN
               signals that OBD-II normally does NOT give you: per-wheel speeds, brake pressure,
               gear, oil temperature/pressure, transmission temperature, battery current,
               per-tyre pressure and temperature, MIL/DTC count, odometer, engine hours.
CanSimulator : sends those signals as periodic frames on a *virtual* bus, each message at its own
               rate (50 Hz for engine/wheels/chassis, 10 Hz thermal/power/body, 1 Hz tyres/odometer).
               It refuses to run on any real interface.
CanLogger    : RECEIVE-ONLY. Reads a bus, decodes with a DBC, writes can_decoded_*.csv (1 row/s,
               one column per signal) and optionally can_raw_*.csv (every frame).

Data sources for a signal, in this order:
  1. a CSV column with exactly the DBC signal name (e.g. OilPressure) - your real data wins;
  2. otherwise the synthetic model below.
Everything here is SYNTHETIC. A real car's IDs and layouts are manufacturer-specific.
"""
import csv, datetime, math, random, threading, time
import can, cantools

PERIODS = {"ENGINE_1": 0.02, "WHEELS_1": 0.02, "CHASSIS_1": 0.02,       # seconds between frames
           "THERMAL_1": 0.1, "POWER_1": 0.1, "BODY_1": 0.1, "TPMS_1": 1.0, "ODO_1": 1.0}
clamp = lambda v, lo, hi: max(lo, min(hi, v))
unit_text = lambda u: {"degC": "\u00b0C"}.get(u, u or "")


def open_bus(iface, channel, bitrate):
    kw = {"interface": iface, "channel": channel}
    if iface != "virtual":
        kw["bitrate"] = int(bitrate)
    try:
        return can.Bus(**kw)
    except TypeError:                                   # python-can older than 4.2 used 'bustype'
        kw["bustype"] = kw.pop("interface")
        return can.Bus(**kw)


class VehicleModel:
    """Physics-lite model. Input: dict with rpm, speed, coolant, load, throttle, intake, maf, fuel,
    voltage (+ optional fault_soon). Output: {DBC signal name: value}."""

    def __init__(self):
        self.t, self.spd, self.rpm = 0.0, None, None
        self.odo, self.hours = 84250.0, 2310.0
        self.oil = self.trans = None
        self.tt, self.leak = [28.0] * 4, 0.0

    def step(self, v, dt):
        g, dt = random.gauss, max(dt, 1e-3)
        self.t += dt
        speed, rpm, cool = v.get("speed", 0), v.get("rpm", 800), v.get("coolant", 90)
        load, thr = v.get("load", 20), v.get("throttle", 12)
        if self.spd is None:
            self.spd, self.rpm, self.oil, self.trans = speed, rpm, cool, cool - 5
        prev = self.spd
        self.spd += (speed - self.spd) * min(1.0, dt / 0.6)      # smooth the 1 Hz dataset steps
        self.rpm += (rpm - self.rpm) * min(1.0, dt / 0.25)
        accel = (self.spd - prev) / dt                           # km/h per second
        fault = v.get("fault_soon", 0) > 0.5 or cool > 105       # simulated cooling problem

        # thermal: oil and transmission follow coolant slowly; a fault heats the oil further
        self.oil += (cool + 6 + load * 0.08 + (12 if fault else 0) - self.oil) * min(1.0, dt / 120)
        self.trans += (cool - 4 + self.spd * 0.05 - self.trans) * min(1.0, dt / 200)
        oil_p = 90 + self.rpm * 0.09 - max(0, cool - 98) * 7 - max(0, self.oil - 105) * 2 + g(0, 3)

        # chassis: wheel speeds differ slightly in corners; brake pressure follows deceleration
        turn = 0.012 * math.sin(self.t / 6.0)
        s, decel = self.spd, -accel
        pedal = decel > 1.2
        gear = 0 if s < 2 else min(6, 1 + int(s / 20))

        # tyres: temperature follows speed, pressure follows temperature; rear-right leaks in a fault
        if fault:
            self.leak += 0.05 * dt
        tire_t, tire_p = [], []
        for i, off in enumerate((0.0, 0.8, -0.6, 1.2)):
            self.tt[i] += (28 + min(s, 130) * 0.22 + off - self.tt[i]) * min(1.0, dt / 180)
            tire_t.append(self.tt[i])
            tire_p.append(230 * (1 + (self.tt[i] - 28) * 0.0034) - (self.leak if i == 3 else 0) + g(0, 0.5))

        self.odo += s / 3600 * dt
        self.hours += dt / 3600 if self.rpm > 300 else 0
        out = {
            "EngineRPM": self.rpm + g(0, 6), "ThrottlePos": thr + g(0, 0.3), "EngineLoad": load + g(0, 0.3),
            "EngineTorque": load * 0.9 + g(0, 0.5),
            "WheelSpeedFL": s * (1 - turn) + g(0, 0.03), "WheelSpeedFR": s * (1 + turn) + g(0, 0.03),
            "WheelSpeedRL": s * (1 - turn * 0.9) + g(0, 0.03), "WheelSpeedRR": s * (1 + turn * 0.9) + g(0, 0.03),
            "BrakePedal": int(pedal), "ABS_Active": int(decel > 14), "Gear": gear,
            "BrakePressure": clamp(decel * 5.0, 0, 150) if pedal else 0.0, "VehicleSpeed": s,
            "CoolantTemp": cool, "OilTemp": self.oil, "TransTemp": self.trans, "IntakeTemp": v.get("intake", 30),
            "MAF": v.get("maf", 3),
            "OilPressure": oil_p, "BatteryVoltage": v.get("voltage", 14.0) + g(0, 0.02),
            "BatteryCurrent": (v.get("voltage", 14.0) - 12.8) * 18 - 9 + g(0, 1.5),
            "IgnitionState": 2 if self.rpm > 300 else 1, "MIL_On": int(fault), "DTC_Count": int(fault),
            "FuelLevel": v.get("fuel", 60), "AmbientTemp": 28 + g(0, 0.1),
            "Odometer": self.odo, "EngineHours": self.hours,
        }
        for name, i in zip(("FL", "FR", "RL", "RR"), range(4)):
            out["TirePress" + name], out["TireTemp" + name] = tire_p[i], tire_t[i]
        return out


class CanSimulator(threading.Thread):
    def __init__(self, db, channel, values, out_q):
        super().__init__(daemon=True)
        self.db, self.values, self.q = db, values, out_q
        self.model, self.stop_evt = VehicleModel(), threading.Event()
        self.bus = open_bus("virtual", channel, 0)

    def signals(self, modelled):
        lower = {k.lower(): v for k, v in self.values.items()}   # CSV columns named like a signal override the model
        return {s.name: lower.get(s.name.lower(), modelled.get(s.name, 0))
                for m in self.db.messages for s in m.signals}

    def frame_data(self, msg, sig):
        vals = {}
        for s in msg.signals:
            lo = s.minimum if s.minimum is not None else -1e12
            hi = s.maximum if s.maximum is not None else 1e12
            vals[s.name] = clamp(sig[s.name], lo, hi)
        return msg.encode(vals, strict=False)

    def run(self):
        msgs, t0 = self.db.messages, time.time()
        due = {m.name: t0 + 0.003 * i for i, m in enumerate(msgs)}       # small start offsets
        last, sig = t0, {}
        try:
            while not self.stop_evt.is_set():
                now = time.time()
                if not sig or now - last >= 0.02:                         # model runs at 50 Hz
                    sig = self.signals(self.model.step(self.values, now - last)); last = now
                for m in msgs:
                    if now >= due[m.name]:
                        self.bus.send(can.Message(arbitration_id=m.frame_id, is_extended_id=m.is_extended_frame,
                                                  data=self.frame_data(m, sig)))
                        due[m.name] += PERIODS.get(m.name, 0.1)
                        if due[m.name] < now - 1:                          # fell far behind: don't burst
                            due[m.name] = now
                time.sleep(max(0.001, min(min(due.values()) - time.time(), 0.005)))
        except Exception as e:
            self.q.put(("canout", "CAN simulator error: %r" % e)); self.q.put(("log", "CAN simulator error: %r" % e))
        finally:
            self.bus.shutdown()


class CanLogger(threading.Thread):
    def __init__(self, db, iface, channel, bitrate, vehicle, log_raw, out_q, stop_evt):
        super().__init__(daemon=True)
        self.db, self.iface, self.channel, self.bitrate = db, iface, channel, bitrate
        self.vehicle, self.log_raw, self.q, self.stop_evt = vehicle, log_raw, out_q, stop_evt

    def run(self):
        try:
            bus = open_bus(self.iface, self.channel, self.bitrate)
        except Exception as e:
            msg = "CAN: could not open %s / %s: %s" % (self.iface, self.channel, e)
            self.q.put(("canout", msg)); self.q.put(("log", msg))
            self.stop_evt.set()                          # lets you fix the settings and press Start CAN again
            return
        try:
            bitrate = int(self.bitrate)
        except ValueError:
            bitrate = 500000
        stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        dec_path, raw_path = "can_decoded_%s_%s.csv" % (self.vehicle, stamp), "can_raw_%s_%s.csv" % (self.vehicle, stamp)
        sigs = [s for m in self.db.messages for s in m.signals]
        owner = {s.name: m.name for m in self.db.messages for s in m.signals}
        units = {s.name: unit_text(s.unit) for s in sigs}
        latest, counts, last, bits, hz = {}, {}, {}, 0.0, {}
        self.q.put(("canout", "CAN recording to %s%s" % (dec_path, " and " + raw_path if self.log_raw else "")))
        fd = open(dec_path, "w", newline=""); fr = open(raw_path, "w", newline="") if self.log_raw else None
        wd = csv.writer(fd); wd.writerow(["timestamp", "vehicle_id"] + [s.name for s in sigs])
        wr = csv.writer(fr) if fr else None
        if wr:
            wr.writerow(["time_s", "id", "dlc", "data"])
        t_dec = t_snap = t_hz = time.time()
        try:
            while not self.stop_evt.is_set():
                m = bus.recv(timeout=0.1)
                now = time.time()
                if m is not None:
                    aid = m.arbitration_id
                    counts[aid] = counts.get(aid, 0) + 1
                    bits += (47 + 8 * m.dlc) * 1.2        # rough on-wire size incl. bit stuffing
                    data = m.data.hex(" ").upper()
                    if wr:
                        wr.writerow(["%.6f" % (m.timestamp or now), "0x%03X" % aid, m.dlc, data])
                    try:
                        latest.update(self.db.decode_message(aid, m.data, decode_choices=False))
                    except Exception:
                        pass                              # ID not in the DBC: still shown and logged raw
                    last[aid] = (m.dlc, data)
                if now - t_dec >= 1.0:
                    wd.writerow([datetime.datetime.now().isoformat(timespec="seconds"), self.vehicle] +
                                [("%.3f" % latest[s.name]) if s.name in latest else "" for s in sigs])
                    fd.flush(); t_dec = now
                    if fr: fr.flush()
                if now - t_hz >= 2.0:                 # frame rates measured over 2 s windows (1 Hz frames need that)
                    span = now - t_hz
                    hz = {a: c / span for a, c in counts.items()}
                    stat = "%.0f frames/s  |  ~%.1f%% bus load at %d kbit/s  |  %d signals decoded" % (
                        sum(counts.values()) / span, bits / span / bitrate * 100, bitrate // 1000, len(latest))
                    self.q.put(("canstat", stat)); counts.clear(); bits = 0.0; t_hz = now
                if now - t_snap >= 0.5:
                    frames = []
                    for aid, (dlc, data) in sorted(last.items()):
                        try:
                            name = self.db.get_message_by_frame_id(aid).name
                        except KeyError:
                            name = "(not in DBC)"
                        frames.append(("0x%03X" % aid, name, dlc, data, "%.0f" % hz.get(aid, 0)))
                    fmt = lambda x: "%.1f" % x if abs(x) >= 1000 else "%.2f" % x
                    rows = [(s.name, fmt(latest[s.name]), units[s.name], owner[s.name]) for s in sigs if s.name in latest]
                    self.q.put(("can", frames)); self.q.put(("cansig", rows)); t_snap = now
        except Exception as e:
            self.q.put(("canout", "CAN logger error: %r" % e)); self.q.put(("log", "CAN logger error: %r" % e))
        else:
            self.q.put(("canout", "CAN stopped. Saved %s" % dec_path))
        finally:
            fd.close(); fr and fr.close(); bus.shutdown()