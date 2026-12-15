"""Offline signal primitives. Times are elapsed seconds; no implicit repair or sorting."""
from __future__ import annotations

import hashlib
import inspect
import math
from bisect import bisect_left, bisect_right
from functools import lru_cache
from statistics import fmean, median, stdev
from struct import pack

SAVGOL_MAX_DEGREE = 5


def _number(x):
    if isinstance(x, (bool, str, bytes)) or x is None:
        raise ValueError("a finite numeric value is required")
    try:
        z = float(x)
    except (TypeError, ValueError, OverflowError) as e:
        raise ValueError("invalid numeric value") from e
    if not math.isfinite(z):
        raise ValueError("missing or nonfinite value")
    return z


def _times(t, n=2):
    ts = tuple(map(_number, t))
    if len(ts) < n or any(b <= a or not math.isfinite(b-a) for a, b in zip(ts, ts[1:])):
        raise ValueError(f"need >= {n} distinct, strictly increasing finite times (s)")
    return ts


def _pair(t, y):
    ts, ys = _times(t), tuple(map(_number, y))
    if len(ts) != len(ys):
        raise ValueError("time and signal length mismatch")
    return ts, ys


def time_axis(t, *, expected_hz=None, rtol=1e-6):
    """Return descriptive sample spacing diagnostics; median rate is not a header."""
    ts = _times(t)
    tol = _number(rtol)
    if not 0 <= tol < 1:
        raise ValueError("rtol must be in [0,1)")
    dt = [b-a for a, b in zip(ts, ts[1:])]
    step = median(dt)
    if expected_hz is not None:
        expected_hz = _number(expected_hz)
        if expected_hz <= 0:
            raise ValueError("expected_hz must be positive")
    hz = _number(1 / step)
    dev = max(abs(d-step) for d in dt) / step
    return {"n": len(ts), "start_s": ts[0], "end_s": ts[-1], "dt_s": step,
            "hz": hz, "dt_min_s": min(dt), "dt_max_s": max(dt),
            "max_relative_deviation": dev, "regular": dev <= tol, "rtol": tol,
            "gap_after": [i for i, d in enumerate(dt) if d > 1.5*step],
            "expected_hz": expected_hz, "rate_matches": None if expected_hz is None
            else all(abs(d*expected_hz - 1) <= tol for d in dt)}


def _width(width, n):
    if type(width) is not int or width < 3 or not width % 2 or width > n:
        raise ValueError("width must be an odd integer in [3, n]")


def scan_values(y, *, width=7, threshold=3.5):
    """Local median / MAD screen, not a statistical deletion rule. Indices are zero-based."""
    vals = list(y)
    _width(width, len(vals))
    k = _number(threshold)
    if k <= 0:
        raise ValueError("threshold must be positive")
    missing, flags, flat, unscored = [], [], [], []
    for i, v in enumerate(vals):
        try:
            vals[i] = _number(v)
        except ValueError:
            vals[i] = None
            missing.append(i)
    for i, v in enumerate(vals):
        if v is None:
            continue
        h = width // 2
        w = [z for z in vals[max(0, i-h):i+h+1] if z is not None]
        if len(w) < 3:
            unscored.append(i)
            continue
        center = median(w)
        mad = median(abs(z-center) for z in w)
        if not mad:
            if v != center:
                flat.append(i)
        elif 0.67448975 * abs(v-center) > k*mad:
            flags.append(i)
    return {"missing": missing, "suspect": sorted(flags+flat), "flat_departures": flat,
            "unscored": unscored, "width": width, "threshold": k, "changed": False}


def _bounds(ts, start, end, closed):
    a, b = _number(start), _number(end)
    if closed not in ("both", "right") or a >= b:
        raise ValueError("choose a < b and closed='both' or 'right'")
    # A right-closed acquisition may first sample at one interval after t=0.
    left_missing = a < ts[0] and not (
        closed == "right" and time_axis(ts)["regular"] and
        math.isclose(ts[0]-a, ts[1]-ts[0], rel_tol=1e-6))
    if left_missing or b > ts[-1]:
        raise ValueError("window exceeds observation support; no silent clipping")
    lo = (bisect_left if closed == "both" else bisect_right)(ts, a)
    hi = bisect_right(ts, b)
    if hi <= lo:
        raise ValueError("empty window")
    return lo, hi


def cut(t, y, start, end, *, closed="both"):
    """Extract observations, never interpolations. No floating tolerance for membership."""
    ts, ys = _pair(t, y)
    lo, hi = _bounds(ts, start, end, closed)
    return ts[lo:hi], ys[lo:hi]


def observed_at(t, y, time_s):
    """Return the signed measurement, or None when the exact timestamp is absent."""
    ts, ys = _pair(t, y)
    target = _number(time_s)
    i = bisect_left(ts, target)
    return ys[i] if i < len(ts) and ts[i] == target else None


def window_stats(t, y, start, end, *, closed="both"):
    """Sample statistics and local linear baseline, drift and residual scatter (n-2)."""
    ts, ys = cut(t, y, start, end, closed=closed)
    n = len(ts)
    if n < 2:
        raise ValueError("need >= 2 observations for window statistics")
    dt = [v-ts[0] for v in ts]
    mt, my = fmean(dt), fmean(ys)
    ss = math.fsum((x-mt)**2 for x in dt)
    if not ss or not math.isfinite(ss):
        raise ValueError("unresolvable time variance")
    slope = math.fsum((x-mt)*(v-my) for x, v in zip(dt, ys))/ss
    rss = math.fsum(((v-my) - slope*(x-mt))**2 for x, v in zip(dt, ys))
    return {"start_s": ts[0], "end_s": ts[-1], "bounds_s": [float(start), float(end)],
            "closed": closed, "n": n, "first": ys[0], "last": ys[-1], "mean": my,
            "median": median(ys), "sd": stdev(ys), "slope": slope,
            "drift": slope*dt[-1], "baseline_at_first": my-slope*mt,
            "noise_sd": math.sqrt(rss/(n-2)) if n > 2 else None,
            "regular": time_axis(ts)["regular"]}


def snr(amplitude, noise_sd):
    """Absolute amplitude / RMS-equivalent SD; not a blank estimate or detection limit."""
    a, sd = abs(_number(amplitude)), _number(noise_sd)
    if sd < 0:
        raise ValueError("negative noise SD")
    if not sd or not a:
        return {"ratio": None if not sd else 0.0, "db": None,
                "reason": "zero_noise" if not sd else "zero_signal"}
    return {"ratio": _number(a/sd), "db": 20*(math.log10(a)-math.log10(sd)), "reason": None}


@lru_cache(maxsize=32)
def _basis(width, degree):
    """Columns of Q for a scaled Vandermonde matrix; two orthogonalization passes."""
    h = width // 2
    cols = []
    for k in range(degree+1):
        v = [((i-h)/h)**k for i in range(width)]
        for _ in range(2):
            for q in cols:
                coef = math.fsum(a*b for a, b in zip(v, q))
                v = [a-coef*b for a, b in zip(v, q)]
        norm = math.hypot(*v)
        if norm < 1e-12:
            raise ValueError("ill-conditioned local polynomial")
        cols.append(tuple(x/norm for x in v))
    return tuple(cols)


def smooth(t, y, *, method="savgol", width=11, degree=2):
    """Offline, centered. Mean/median shrink at edges; SG fits the nearest full window."""
    ts, ys = _pair(t, y)
    _width(width, len(ts))
    if not time_axis(ts)["regular"]:
        raise ValueError("smoothing requires regular spacing; resample explicitly")
    h = width//2
    if method in ("mean", "median"):
        fn = fmean if method == "mean" else median
        return tuple(fn(ys[max(0, i-h):i+h+1]) for i in range(len(ys)))
    if (method != "savgol" or type(degree) is not int
            or not 0 <= degree < min(SAVGOL_MAX_DEGREE + 1, width)):
        raise ValueError("use mean, median or savgol (0 <= degree <= 5 and < width)")
    q = _basis(width, degree)
    weights = {}
    out = []
    for i in range(len(ts)):
        j = min(max(i-h, 0), len(ts)-width)
        row = i-j
        if row not in weights:
            weights[row] = [math.fsum(c[row]*c[k] for c in q) for k in range(width)]
        # Center the amplitudes to preserve a constant exactly, including at the edges.
        out.append(_number(ys[i]+math.fsum(w*(v-ys[i])
                           for w, v in zip(weights[row], ys[j:j+width]))))
    return tuple(out)


def derivative(t, y, *, order=1):
    """Differentiate the local 3-point quadratic; one-sided at both ends."""
    ts, ys = _pair(t, y)
    if type(order) is not int or order not in (1, 2) or len(ts) < 3:
        raise ValueError("need >= 3 points, order 1 or 2")
    if time_axis(ts)["gap_after"]:
        raise ValueError("large time gap: split into segments before differentiating")
    out = []
    for i, ti in enumerate(ts):
        j = min(max(i-1, 0), len(ts)-3)
        a, b, c = ts[j:j+3]
        u, v, w = ys[j:j+3]
        ab, bc = (v-u)/(b-a), (w-v)/(c-b)
        d2 = 2*(bc-ab)/(c-a)
        out.append(_number(d2 if order == 2 else ab+0.5*d2*((ti-a)+(ti-b))))
    return tuple(out)


def resample(t, y, target_s, *, max_gap_s=None):
    """Linear interpolation only, never extrapolate; no anti-aliasing filter."""
    ts, ys = _pair(t, y)
    out = []
    cap = 1.5*time_axis(ts)["dt_s"] if max_gap_s is None else _number(max_gap_s)
    if cap <= 0:
        raise ValueError("max_gap_s must be positive")
    for x in _times(target_s, n=1):
        j = bisect_left(ts, x)
        if j < len(ts) and ts[j] == x:
            out.append(ys[j])
            continue
        if not j or j == len(ts):
            raise ValueError("no extrapolation")
        span = ts[j]-ts[j-1]
        if span > cap:
            raise ValueError("gap exceeds interpolation limit")
        alpha = (x-ts[j-1])/span
        out.append(_number((1-alpha)*ys[j-1]+alpha*ys[j]))
    return tuple(out)


def _digest(t, y):
    h = hashlib.sha256()
    for x, v in zip(t, y):
        h.update(pack(">dd", x, v))
    return h.hexdigest()


def process(t, y, steps, *, unit, source_id):
    """Apply explicit transforms, retaining the original and a serializable audit trail."""
    ts, ys = _pair(t, y)
    if not all(isinstance(x, str) and x.strip() for x in (unit, source_id)):
        raise ValueError("unit and source_id must be supplied")
    raw = {"t": ts, "y": ys, "unit": unit, "sha256": _digest(ts, ys)}
    history = []
    digest = raw["sha256"]
    for step in steps:
        options = dict(step)
        op = options.pop("op")
        fn = {"cut": cut, "smooth": smooth, "derivative": derivative, "resample": resample}.get(op)
        if fn is None:
            raise ValueError("unsupported transform")
        if op == "resample":
            options["target_s"] = _times(options["target_s"])
        bound = inspect.signature(fn).bind(ts, ys, **options)
        bound.apply_defaults()
        params = {k: v for k, v in bound.arguments.items() if k not in ("t", "y")}
        result = fn(ts, ys, **options)
        if op == "cut":
            ts, ys = result
        elif op == "resample":
            ts, ys = options["target_s"], result
        else:
            ys = result
            if op == "derivative":
                unit += "/s" if params["order"] == 1 else "/s²"
        before, digest = digest, _digest(ts, ys)
        history.append({"op": op, "parameters": params, "input_sha256": before,
                        "output_sha256": digest, "unit": unit, "n": len(ys)})
    return {"source_id": source_id, "raw": raw, "history": history, "t": ts, "y": ys,
            "unit": unit, "kind": "derived" if history else "input", "sha256": digest}


def compare_methods(t, y, *, width=11, degree=2):
    """Paired signed and absolute differences against input, not errors vs. ground truth."""
    ts, ys = _pair(t, y)
    comparison = {}
    for method in ("mean", "median", "savgol"):
        filtered = smooth(ts, ys, method=method, width=width, degree=degree)
        diff = [b-a for a, b in zip(ys, filtered)]
        comparison[method] = {"width": width, "degree": degree if method == "savgol" else None,
                              "end_shift": diff[-1], "mean_shift": fmean(diff),
                              "mae": fmean(map(abs, diff)), "max_abs": max(map(abs, diff))}
    return comparison
