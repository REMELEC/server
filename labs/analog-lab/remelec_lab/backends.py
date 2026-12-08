"""What answers the instruments: a real station through the adapter, or the simulator. Same interface.

apply() reconciles the station with a new validated breadboard, in the order of T4.2 (internal API, PUT /circuit):
sources off if the connections change while they are on, circuit.apply, ranges, sources.
"""
from analog_lab import simulator

from .adapter_client import AdapterError


class StationError(Exception):
    def __init__(self, code, message, detail=None):
        super().__init__(message)
        self.code, self.message, self.detail = code, message, detail or {}


def _src(doc, name):
    return (doc or {}).get("sources", {}).get(name, {"enabled": False})


def _rng(doc, ch):
    return (doc or {}).get("ranges", {}).get(ch, "high")


class SimBackend:
    mode = "sim"

    def __init__(self, library):
        self.library = library

    def apply(self, sid, state, outcome):
        return []

    def clear(self, sid, state):
        return []

    def measure_voltage(self, sid, state, channel):
        nl = state.get("netlist")
        if not nl:
            return {"channel": channel, "voltage": 0.0, "range": "high", "overload": False}
        return simulator.measure_voltage(nl, self.library, channel, _rng(nl, f"ch{channel}"))

    def measure_current(self, sid, state, rng):
        nl = state.get("netlist")
        if not nl:
            return {"current_ma": 0.0, "range": "high", "overload": False}
        out = simulator.measure_current(nl, self.library, rng, state.get("ammeter_range", "high"))
        state["ammeter_range"] = out["range"]
        return out

    def psu_reading(self, sid, state):
        nl = state.get("netlist")
        return simulator.psu_reading(nl, self.library) if nl else {"voltage": 0.0, "current_ma": 0.0, "limited": False, "on": False}

    def scope(self, sid, state, params):
        nl = state.get("netlist")
        ranges = {"ch1": _rng(nl, "ch1"), "ch2": _rng(nl, "ch2")}
        if not nl:
            n = params["samples"]
            return {"sample_rate": params["sample_rate"], "samples": n, "trigger_index": -1, "range": list(ranges.values()),
                    "ch1": [0.0] * n, "ch2": [0.0] * n, "simulated": True}
        return simulator.scope_capture(nl, self.library, params["sample_rate"], params["samples"],
                                       params.get("trigger_channel", 0), params.get("trigger_level_v", 0.0),
                                       params.get("trigger_edge", "rising"), params.get("pretrigger", 0), ranges)

    def events(self, sid, state):
        return []

    def heartbeat(self, sid):
        return None


class StationBackend:
    mode = "real"

    def __init__(self, adapter):
        self.adapter = adapter

    def _cmd(self, sid, op, params=None, wait=10):
        try:
            rec = self.adapter.command(sid, op, params or {}, wait=wait)
        except AdapterError as err:
            raise StationError("adapter", err.message, {"status": err.status}) from err
        state = rec.get("state")
        if state == "completed":
            return rec.get("result", {}).get("result") or {}
        result = rec.get("result") or {}
        error = result.get("error") or {}
        raise StationError(error.get("code", state or "timeout"), error.get("message", f"command {op} {state}"), error.get("detail"))

    def apply(self, sid, state, outcome):
        prev, new = state.get("plan") or {}, outcome.plan
        done = []
        conn_changed = set(prev.get("connections", [])) != set(new["connections"])
        psu0, afg0 = _src(prev, "psu"), _src(prev, "afg")
        psu1, afg1 = _src(new, "psu"), _src(new, "afg")
        try:
            if conn_changed and psu0.get("enabled"):
                self._cmd(sid, "psu.off"); done.append("psu.off"); psu0 = {"enabled": False}
            if conn_changed and afg0.get("enabled"):
                self._cmd(sid, "afg.off"); done.append("afg.off"); afg0 = {"enabled": False}
            if conn_changed:
                done.append(("circuit.apply", self._cmd(sid, "circuit.apply", {"connections": new["connections"]})))
            for n, ch in ((1, "ch1"), (2, "ch2")):
                if _rng(prev, ch) != _rng(new, ch) or not prev:
                    self._cmd(sid, "channel.range", {"channel": n, "range": _rng(new, ch)})
            if psu1.get("enabled") and psu1 != psu0:
                done.append(("psu.set", self._cmd(sid, "psu.set", {"voltage": psu1["voltage"], "current_limit_ma": psu1["current_limit_ma"]})))
            elif not psu1.get("enabled") and psu0.get("enabled"):
                self._cmd(sid, "psu.off"); done.append("psu.off")
            if afg1.get("enabled") and afg1 != afg0:
                params = {k: afg1[k] for k in ("waveform", "frequency_hz", "amplitude_vpp", "offset_v")}
                done.append(("afg.set", self._cmd(sid, "afg.set", params)))
            elif not afg1.get("enabled") and afg0.get("enabled"):
                self._cmd(sid, "afg.off"); done.append("afg.off")
        except StationError:
            for op in ("psu.off", "afg.off"):
                try:
                    self._cmd(sid, op, wait=5)
                except StationError:
                    pass
            raise
        return done

    def clear(self, sid, state):
        for op in ("psu.off", "afg.off", "circuit.clear"):
            self._cmd(sid, op)
        return ["psu.off", "afg.off", "circuit.clear"]

    def measure_voltage(self, sid, state, channel):
        return self._cmd(sid, "meter.voltage", {"channel": channel})

    def measure_current(self, sid, state, rng):
        return self._cmd(sid, "meter.current", {"range": rng})

    def psu_reading(self, sid, state):
        return self._cmd(sid, "psu.measure")

    def scope(self, sid, state, params):
        meta = self._cmd(sid, "scope.capture", params, wait=15)
        try:
            data = self.adapter.capture(sid, meta["capture_id"])
        except AdapterError as err:
            raise StationError("capture", err.message) from err
        out = {"sample_rate": meta["sample_rate"], "samples": meta["samples"], "trigger_index": meta["trigger_index"],
               "range": meta["range"], "simulated": False}
        for k, ch in enumerate(("ch1", "ch2")):
            vpc, off = meta["volts_per_code"][k], meta["offset_v"][k]
            out[ch] = [round(code * vpc + off, 5) for code in data[ch]]
        return out

    def events(self, sid, state):
        try:
            return self.adapter.events(sid, state.get("event_cursor", 0)).get("events", [])
        except AdapterError:
            return []

    def heartbeat(self, sid):
        try:
            return self.adapter.heartbeat(sid)
        except AdapterError as err:
            raise StationError("adapter", err.message) from err
