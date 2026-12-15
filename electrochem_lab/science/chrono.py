"""Signed OCP / i–t readouts. Measured windows are not steady-state certificates."""
from __future__ import annotations

import math
from bisect import bisect_left, bisect_right
from decimal import Decimal

from . import signal as sig


def _units(method, unit):
    channel = {"OCP": "V", "i-t": "A", "i–t": "A"}.get(method)
    if not channel or unit not in {p+channel for p in ("", "m", "u", "μ", "µ", "n", "p")}:
        raise ValueError("supply voltage for OCP and current for i-t; no scale is guessed")


def _stability(stats, regular, max_abs_slope, max_noise_sd, min_duration_s):
    thresholds = {"max_abs_slope": max_abs_slope, "max_noise_sd": max_noise_sd,
                  "min_duration_s": min_duration_s}
    duration = float(Decimal(str(stats["end_s"])) - Decimal(str(stats["start_s"])))
    out = {"status": "not_assessed", "passes": None, "duration_s": duration,
           "limits": thresholds, "reason": "no_predeclared_limits"}
    if all(v is None for v in thresholds.values()):
        return out
    if any(v is None or sig._number(v) < 0 for v in thresholds.values()) or min_duration_s == 0:
        raise ValueError("set both nonnegative limits and a positive minimum duration")
    if not regular or stats["noise_sd"] is None or duration < min_duration_s:
        out["reason"] = "irregular_time_or_insufficient_coverage"
        return out
    passed = abs(stats["slope"]) <= max_abs_slope and stats["noise_sd"] <= max_noise_sd
    out.update({"status": "within_limits" if passed else "outside_limits",
                "passes": passed, "reason": None})
    return out


def analyze(t, y, *, unit, method, initial, reference, read_times=(), closed="both",
            max_abs_slope=None, max_noise_sd=None, min_duration_s=None,
            segments=(), expected_hz=None, input_kind="unspecified"):
    """Compare exact timestamp observations against a window on this same trace.

    Each segment is a (start, end) pair, in seconds and with the same closure.
    Results are descriptive; the caller must supply a separate trigger/step for t90.
    """
    _units(method, unit)
    if input_kind not in ("unspecified", "raw", "derived"):
        raise ValueError("state raw or derived, or leave input_kind unspecified")
    ts, ys = sig._pair(t, y)
    axis = sig.time_axis(ts, expected_hz=expected_hz)
    initial_stats = sig.window_stats(ts, ys, *initial, closed=closed)
    ref = sig.window_stats(ts, ys, *reference, closed=closed)
    if initial_stats["end_s"] >= ref["start_s"]:
        raise ValueError("initial and reference samples must be disjoint and ordered")
    warnings = ["reference_is_not_confirmed_steady_state", "windows_not_independent_replicates"]
    if not axis["regular"]:
        warnings.append("irregular_time_point_weighted_statistics")
    if axis["rate_matches"] is False:
        warnings.append("sampling_rate_mismatch")
    if input_kind != "raw":
        warnings.append("not_declared_raw")
    readings = []
    for time in read_times:
        target = sig._number(time)
        j = bisect_left(ts, target)
        value = ys[j] if j < len(ts) and ts[j] == target else None
        error = value-ref["mean"] if value is not None else None
        if value is None and "unmeasured_time" not in warnings:
            warnings.append("unmeasured_time")
        readings.append({"time_s": target, "value": value, "error": error,
                         "abs_error": abs(error) if error is not None else None,
                         "before_reference": target < ref["start_s"]})
    stable = _stability(ref, axis["regular"] and axis["rate_matches"] is not False,
                        max_abs_slope, max_noise_sd, min_duration_s)
    delta = ref["mean"]-initial_stats["mean"]
    return {"unit": unit, "method": method, "time_unit": "s", "input_kind": input_kind,
            "axis": axis, "initial": initial_stats, "reference": ref, "delta": delta,
            "segments": [sig.window_stats(ts, ys, *bounds, closed=closed) for bounds in segments],
            "readings": readings, "stability": stable, "warnings": warnings,
            "contrast_snr": sig.snr(delta, ref["noise_sd"]) if ref["noise_sd"] is not None else None}


def transition_time(t, y, *, step_s=None, baseline=None, target=None, reference_verified=False,
                    dwell_s=None, fraction=0.9, hysteresis=0.0, min_amplitude=0.0,
                    kind="response"):
    """First sampled sustained fractional crossing after a documented step, not an asymptote.

    For recovery use the pre-return level as baseline and the verified restored level
    as target. Supply a positive dwell in seconds. The target is never inferred from t[-1].
    """
    if kind not in ("response", "recovery"):
        raise ValueError("kind must be response or recovery")
    f, h, minimum = map(sig._number, (fraction, hysteresis, min_amplitude))
    if not 0 < f < 1 or not 0 <= h < f or minimum < 0:
        raise ValueError("need 0 <= hysteresis < fraction < 1 and min_amplitude >= 0")
    out = {"kind": kind, "status": "not_computable", "elapsed_s": None, "reason": None,
           "fraction": f, "hysteresis": h, "min_amplitude": minimum}

    def unavailable(reason):
        return {**out, "reason": reason}

    if reference_verified is not True or any(z is None for z in (baseline, target, step_s, dwell_s)):
        return unavailable("missing_step_baseline_verified_target_or_dwell")
    try:
        ts, ys = sig._pair(t, y)
        step, start, final, dwell = map(sig._number, (step_s, baseline, target, dwell_s))
        axis = sig.time_axis(ts)
    except ValueError:
        return unavailable("invalid_observations_or_conditions")
    delta = final-start
    out.update(step_s=step, baseline=start, target=final, dwell_s=dwell)
    if dwell <= 0 or not axis["regular"]:
        return unavailable("nonpositive_dwell_or_irregular_time")
    if not math.isfinite(delta) or abs(delta) <= minimum:
        return unavailable("change_unresolved")
    if not ts[0] <= step < ts[-1]:
        return unavailable("step_outside_record")
    origin = bisect_right(ts, step)-1
    # Compare decimal instrument readings directly: (-1.1 + 2) / 1 rounds below 0.9.
    a, b, frac, band, hold = (Decimal(str(v)) for v in (start, final, f, h, dwell))
    direction = 1 if b > a else -1
    threshold = a+frac*(b-a)
    release = a+(frac-band)*(b-a)
    if direction*Decimal(str(ys[origin])) >= direction*threshold:
        return unavailable("left_censored_or_already_crossed")
    # Require a new upward crossing in normalized progress. After entry allow
    # hysteresis only within the prescribed hold interval, never across gaps.
    entered = None
    for j in range(origin+1, len(ts)):
        obs = direction*Decimal(str(ys[j]))
        if obs < direction*release:
            entered = None
        elif entered is None and obs >= direction*threshold:
            entered = j
        if entered is not None and Decimal(str(ts[j]))-Decimal(str(ts[entered])) >= hold:
            lo = max(ts[entered-1], step)-step
            return {**out, "status": "observed", "direction": "up" if delta > 0 else "down",
                    "elapsed_s": ts[entered]-step, "crossing_bracket_s": [lo, ts[entered]-step],
                    "confirmed_at_s": ts[j], "threshold": float(threshold)}
    return unavailable("right_censored_or_no_sustained_crossing")
