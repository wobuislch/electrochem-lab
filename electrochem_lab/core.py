"""Strict CHI exports and small pure calculations. No file I/O here."""

import csv
import math
import re
from datetime import date
from decimal import Decimal
from pathlib import Path
from statistics import fmean, median, stdev

METHOD = {
    "OCP": ("Open Circuit Potential - Time", "Potential", "mV"),
    "i-t": ("Amperometric i-t Curve", "Current", "uA"),
}
SCALES = {
    "s": ("time", 1.), "sec": ("time", 1.), "ms": ("time", .001),
    "V": ("voltage", 1.), "mV": ("voltage", .001),
    "A": ("current", 1.), "mA": ("current", .001),
    "uA": ("current", 1e-6), "nA": ("current", 1e-9),
    "M": ("concentration", 1.), "mM": ("concentration", .001),
    "uM": ("concentration", 1e-6), "nM": ("concentration", 1e-9),
}
FIELDS = ("purpose electrode_type preparation analyte concentration working_potential "
          "scan_rate experiment_date batch_id replicate_id").split()
UNITS = {"concentration": ("M", "mM", "uM", "nM"),
         "working_potential": ("V", "mV"), "scan_rate": ("V/s", "mV/s")}
TIME_TOL = 1e-7  # seconds; compare grid, not arbitrary window rounding


def require(test, message):
    if not test:
        raise ValueError(message)


def finite(value):
    require(type(value) in (int, float) and math.isfinite(value), "finite number required")
    return value


def text(value):
    require(isinstance(value, str) and value.strip(), "non-empty string required")
    return value


def keys(obj, fields):
    require(isinstance(obj, dict) and set(obj) == set(fields), "expected fields: " + str(fields))


def check_location(spec, extra=()):
    keys(spec, ["path", "sha256", *extra])
    path = Path(text(spec["path"]))
    require(path.is_absolute() and ".." not in path.parts
            and not str(path).startswith(("\\\\", "//"))
            and ":" not in str(path)[len(path.drive):], "expected absolute local path")
    require(re.fullmatch("[0-9a-f]{64}", text(spec["sha256"])), "bad SHA-256")


def validate(cfg):
    fields = "schema_version project experiment_id source method window_s window_closed metadata".split()
    if isinstance(cfg, dict) and "reference" in cfg:
        fields.append("reference")
    keys(cfg, fields)
    p = cfg["project"]
    require(cfg["schema_version"] == "1.0" and p in ("LIG", "MIP"), "schema/project")
    require(re.fullmatch(p + r"-[A-Za-z0-9_-]+", text(cfg["experiment_id"])), "project/ID mismatch")
    check_location(cfg["source"], ["encoding"])
    require(cfg["source"]["encoding"] in ("utf-8", "utf-8-sig", "gb18030"), "encoding")
    require(text(cfg["method"]) in METHOD, "unknown method")
    window = cfg["window_s"]
    require(isinstance(window, list) and len(window) == 2
            and 0 <= finite(window[0]) < finite(window[1]), "window bounds")
    require(cfg["window_closed"] in ("both", "right"), "window closure")
    meta = cfg["metadata"]
    keys(meta, FIELDS)
    for name, item in meta.items():
        keys(item, ["value", "unit", "status", "evidence"])
        status, value, unit = item["status"], item["value"], item["unit"]
        if status == "unknown":
            require(unit is None and value is None, name + ": unknown must be null")
            if item["evidence"] is not None:
                text(item["evidence"])
            continue
        require(status in ("confirmed", "inferred"), "evidence status")
        text(item["evidence"])
        if name in UNITS:
            require(unit in UNITS[name], name + ": unit")
            finite(value)
            if name == "concentration":
                require(value >= 0, "negative concentration")
            if name == "scan_rate":
                require(value > 0, "invalid scan rate")
        else:
            require(unit is None, name + ": unexpected unit")
            text(value)
            if name == "experiment_date":
                require(date.fromisoformat(value).isoformat() == value, "date must be YYYY-MM-DD")
    if "reference" in cfg:
        ref = cfg["reference"]
        check_location(ref, ["record_id", "inventory"])
        check_location(ref["inventory"])
        text(ref["record_id"])


def convert(value, source, target):
    def scale(symbol):
        symbol = text(symbol).replace("μ", "u").replace("µ", "u")
        require(symbol in SCALES, "unsupported unit: " + symbol)
        return SCALES[symbol]
    a, x = scale(source)
    b, y = scale(target)
    require(a == b, "incompatible units")
    # A binary scale product such as 350 * .001 must not flip a window boundary.
    return finite(float(Decimal(str(finite(value))) * Decimal(str(x)) / Decimal(str(y))))


def describe(values):
    require(len(values) >= 2, "need at least two points for sample SD")
    xs = [finite(v) for v in values]
    return {"n": len(xs), "mean": finite(fmean(xs)), "sd": finite(stdev(xs)),
            "min": min(xs), "max": max(xs)}


def select(times, values, start, stop, closed):
    require(closed in ("both", "right") and 0 <= finite(start) < finite(stop), "invalid window")
    require(len(times) == len(values) and len(times) > 1, "axis shape")
    require(all(finite(b) > finite(a) for a, b in zip(times, times[1:])), "axis not increasing")
    require(stop <= times[-1] and (start >= times[0] or start == 0), "window outside trace")
    out = [finite(v) for t, v in zip(times, values)
           if (start < t or (closed == "both" and start == t)) and t <= stop]
    require(out, "empty window")
    return out


def number(s):
    require(re.fullmatch(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[Ee][+-]?\d+)?", s),
            "bad numeric field")
    return finite(float(s))


def parse_chi(blob, encoding, method):
    """Single-channel, uniformly sampled, explicit time and signal column units."""
    require(method in METHOD, "unknown method")
    declaration, quantity, out_unit = METHOD[method]
    lines = [line.strip() for line in blob.decode(encoding, errors="strict").splitlines()]
    idx = [i for i, s in enumerate(lines) if s.startswith("Time/")]
    require(len(idx) == 1, "one time header required")
    head = lines[:idx[0]]
    require(len(head) >= 2 and head[1] == declaration, "method/header mismatch")
    col = re.fullmatch(r"Time/(\w+)\s*,\s*" + quantity + r"/(\w+)", lines[idx[0]])
    require(col, "expected explicit time and " + quantity + " units")
    t_unit, y_unit = col.groups()
    times, values, warnings = [], [], []
    for i, line in enumerate(lines[idx[0]+1:], idx[0]+2):
        if not line:
            continue
        fields = [s.strip() for s in next(csv.reader([line], strict=True))]
        require(len(fields) == 2, f"row {i}: expected exactly two numbers")
        times.append(convert(number(fields[0]), t_unit, "s"))
        values.append(convert(number(fields[1]), y_unit, out_unit))
    require(len(times) >= 2 and times[0] >= 0, "bad or empty axis")
    deltas = [b-a for a, b in zip(times, times[1:])]
    step = median(deltas)
    require(min(deltas) > 0 and step > TIME_TOL * 2, "duplicate, reversed or unresolved time")
    require(all(abs(d-step) <= TIME_TOL for d in deltas), "irregular grid or missing sample")
    require(min(abs(times[0]), abs(times[0]-step)) <= TIME_TOL, "late start")
    require(all(abs(t-times[0]-i*step) <= TIME_TOL for i, t in enumerate(times)), "grid drift")

    def one(prefix, required=True):
        matches = [s for s in head if s.startswith(prefix)]
        require(len(matches) <= 1 and (matches or not required), "missing/duplicate " + prefix)
        return matches[0] if matches else None

    def setting(prefix, required=True):
        field = one(prefix, required)
        return number(field[len(prefix):].strip()) if field else None

    declared = setting("Run Time (sec) =")
    require(abs(times[-1]-declared) <= TIME_TOL, "truncated or extended run")
    interval = one("Sample Interval")
    if interval.startswith("Sample Interval (s) ="):
        require(abs(setting("Sample Interval (s) =")-step) <= TIME_TOL, "interval mismatch")
    elif method == "OCP" and interval.startswith("Sample Interval (V) ="):
        # CHI OCP exports can print a voltage dimension here. Never treat it as seconds.
        warnings.append("interval_header_not_time; sampling_from_axis_only")
    else:
        raise ValueError("unsupported interval header")
    if min(values) == max(values):
        warnings.append("constant_signal")
    acq = {"instrument": one("Instrument Model:").partition(":")[2].strip(),
           "method_header": declaration, "date_header": lines[0],
           "interval_header": interval, "run_time_s": declared,
           "init_V": setting("Init E (V) =", required=False),
           "time_unit": t_unit, "signal_unit": y_unit,
           "sampling_hz_observed": (len(times)-1)/(times[-1]-times[0])}
    text(acq['instrument'])
    text(acq['date_header'])
    return times, values, acq, warnings
