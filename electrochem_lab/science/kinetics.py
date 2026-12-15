"""Descriptive single-acquisition kinetic fits; seconds and signed native signal.

NumPy/SciPy are optional, imported only when an analysis is requested. See
docs/methods/phase3_kinetics.md for contracts, assumptions and limitations.
"""
from __future__ import annotations

import hashlib
import math


NAMES = {
    "single": ("c", "a", "tau_s"),
    "double": ("c", "a_fast", "tau_fast_s", "a_slow", "tau_slow_s"),
    "drift": ("c", "a", "tau_s", "slope_per_s"),
    "power": ("c", "a", "p"),
    "cottrell": ("K",),
}
COTTRELL_REQUIRED = (
    "known_step_origin", "planar_semi_infinite", "mass_transfer_limited",
    "supporting_electrolyte", "no_convection", "background_corrected",
)
DEFAULT_MODELS = ("single", "double", "drift", "power")


def _validate(t_s, y, origin_s, unit):
    import numpy as np
    if not isinstance(unit, str) or unit.replace("μ", "u").replace("µ", "u") not in (
        "V", "mV", "uV", "A", "mA", "uA", "nA", "pA"
    ):
        raise ValueError("specify V, mV, uV or A, mA, uA, nA, pA; time must be seconds")
    if not math.isfinite(origin_s):
        raise ValueError("invalid time origin")
    t, v = np.asarray(t_s, dtype=float), np.asarray(y, dtype=float)
    if t.ndim != 1 or t.shape != v.shape or not len(t):
        raise ValueError("equal nonempty 1D arrays required")
    if not (np.isfinite(t).all() and np.isfinite(v).all() and (np.diff(t) > 0).all()):
        raise ValueError("finite observations in strictly increasing order required")
    x = t - origin_s
    if not np.isfinite(x).all() or x[0] < 0:
        raise ValueError("time must not precede origin")
    return x, v


def _basis(x, model, theta):
    """Return the design and derivatives in public parameter order."""
    import numpy as np
    if model == "cottrell":
        return np.array([1 / np.sqrt(x)]).T, {}
    columns, deriv = [np.ones_like(x)], {}
    if model == "power":
        f = x ** (-theta[0])
        columns.append(f)
        deriv[1] = -np.log(x) * f
    else:
        for i, tau in enumerate(theta, 1):
            u = x / tau
            f = np.exp(-u)
            columns.append(f)
            deriv[i] = f * u / tau
        if model == "drift":
            columns.append(x)
    return np.column_stack(columns), deriv


def _project(x, z, model, theta):
    """Eliminate all linear coefficients at fixed shape by a scaled SVD solve."""
    import numpy as np
    b, deriv = _basis(x, model, theta)
    scale = np.linalg.norm(b, axis=0)
    if not np.isfinite(scale).all() or (scale == 0).any():
        raise FloatingPointError("degenerate basis")
    coef, _, rank, _ = np.linalg.lstsq(b / scale, z, rcond=1e-12)
    coef = coef / scale
    return b @ coef - z, coef, rank, b, deriv


def _fit_shape(x, z, model, limits, starts, max_nfev):
    """Multi-start nonlinear LS on only the shape variables, on log scales."""
    import numpy as np
    from scipy.optimize import least_squares

    def residual(h):
        return _project(x, z, model, np.exp(h))[0]

    if model == "cottrell":
        return (), [{"start": [], "success": True, "nfev": 1, "status": "linear"}]
    records, candidates = [], []
    for start in starts:
        record = {"start": list(start), "success": False}
        records.append(record)
        try:
            fit = least_squares(
                residual, np.log(start), bounds=np.log(limits), method="trf",
                max_nfev=max_nfev, ftol=1e-10, xtol=1e-10, gtol=1e-10,
            )
            theta = sorted(map(float, np.exp(fit.x)))
            record.update(nfev=fit.nfev, status=int(fit.status),
                          success=bool(fit.success and math.isfinite(fit.cost)),
                          shape=theta, cost_scaled=float(fit.cost))
            if record["success"]:
                candidates.append((fit.cost, theta))
        except (FloatingPointError, ValueError, np.linalg.LinAlgError) as exc:
            record["status"] = type(exc).__name__
    return (min(candidates)[1] if candidates else None), records


def _specify(model, dt, span, tau_bounds_s, p_bounds, initial):
    """Bounds apply only to positive shape variables, not signed signal."""
    import numpy as np
    if model == "cottrell":
        if initial is not None:
            raise ValueError("no shape parameter for Cottrell")
        return (), []
    if model == "power":
        bounds, seeds = p_bounds, [(0.15,), (0.5,), (1.2,)]
    else:
        bounds = (dt / 4, span * 10) if tau_bounds_s is None else tau_bounds_s
        if model == "double":
            seeds = [(dt * 2, span / 8), (span / 40, span / 2),
                     (span / 8, span * 1.5), (dt, span)]
        else:
            seeds = [(dt * 2,), (span / 10,), (span,)]
    lo, hi = map(float, bounds)
    if not (0 < lo < hi and math.isfinite(hi)):
        raise ValueError("finite positive ordered bounds required")
    if initial is not None:
        start = tuple(map(float, initial))
        if len(start) != len(seeds[0]) or not all(lo < v < hi for v in start):
            raise ValueError("initial is a sequence of strictly interior shape parameters")
        if len(start) == 2 and not start[0] < start[1]:
            raise ValueError("fast time constant must be smaller than slow")
        seeds.insert(0, start)
    clipped = [tuple(float(np.clip(v, lo, hi)) for v in s) for s in seeds]
    if model == "double":
        clipped = [s for s in clipped if s[0] < s[1]]
        clipped.append((lo ** 0.75 * hi ** 0.25, lo ** 0.25 * hi ** 0.75))
    return (lo, hi), list(dict.fromkeys(clipped))


def _diagnostics(jac):
    """Column normalization makes rank checks invariant to current scale."""
    import numpy as np
    norms = np.linalg.norm(jac, axis=0)
    norms[norms == 0] = 1.0
    _, s, vt = np.linalg.svd(jac / norms, full_matrices=False)
    rank = int(np.sum(s > s[0] * 1e-10))
    if rank < jac.shape[1]:
        return rank, None, None, None
    inverse = (vt.T / s) / norms[:, None]
    cov = inverse @ inverse.T
    sd = np.sqrt(np.diag(cov))
    corr = cov / np.outer(sd, sd)
    return rank, float(s[0] / s[-1]), cov, corr


def _intervals(result, cov, rss, residual, k, iid, limits):
    """Unknown common variance. No iid inference on correlated time series."""
    import numpy as np
    from scipy.stats import t as student

    n = len(residual)
    warnings = result["warnings"]
    if rss <= 0 or result["rmse"] <= result["scale"] * 1e-10:
        warnings.append("near_exact_fit_no_noise_estimate")
        return
    u, v = residual[:-1], residual[1:]
    lag = None
    if len(u) > 1 and np.std(u) > 0 and np.std(v) > 0:
        lag = float(np.corrcoef(u, v)[0, 1])
    result["residual_lag1"] = lag
    result["durbin_watson"] = float(np.sum(np.diff(residual) ** 2) / rss)
    dependent = lag is None or abs(lag) > 2 / math.sqrt(n)
    if dependent:
        warnings.append("residual_dependence_or_undefined_lag")
    if not iid:
        warnings.append("iid_gaussian_not_asserted")
    if not (iid and result["identifiable"] and not dependent):
        return
    se = np.sqrt(np.diag(cov) * rss / (n - k))
    critical = student.ppf(0.975, n - k)
    intervals = {}
    for (name, val), s in zip(result["params"].items(), se):
        lower, upper = float(val - critical * s), float(val + critical * s)
        if (name.startswith("tau") or name == "p") and not (limits[0] < lower < upper < limits[1]):
            warnings.append("linearized_ci_crosses_bound")
            return
        intervals[name] = [lower, upper]
    result["ci95"] = intervals
    result["se"] = dict(zip(result["params"], map(float, se)))
    # Include residual variance as one estimated parameter.
    d = k + 1
    minus2ll = n * (math.log(2 * math.pi) + 1 + math.log(rss / n))
    result.update(aic=minus2ll + 2*d, bic=minus2ll + d*math.log(n))
    if n > d+1:
        result["aicc"] = result["aic"] + 2*d*(d+1)/(n-d-1)
    else:
        warnings.append("insufficient_n_aicc")


def fit_kinetics(t_s, y, model="single", *, unit, origin_s=0.0, iid=False,
                 tau_bounds_s=None, p_bounds=(0.02, 2.0), initial=None,
                 cottrell_evidence=None, max_nfev=120):
    """Fit one window without editing it. See the method note for all flags.

    initial: optional sequence of shape values (tau(s) or exponent); linear
    coefficients are solved directly. iid=True asserts iid Gaussian errors.
    cottrell_evidence: mapping from each COTTRELL_REQUIRED key to a source
    description. No assumption is inferred from a file name or model score.
    """
    import numpy as np
    if model not in NAMES or not isinstance(iid, bool):
        raise ValueError("unknown model or invalid iid flag")
    if not isinstance(max_nfev, int) or max_nfev < 1:
        raise ValueError("max_nfev must be positive")
    x, v = _validate(t_s, y, origin_s, unit)
    n, k = len(v), len(NAMES[model])
    result = dict(model=model, n=n, unit=unit, origin_s=float(origin_s), iid=iid,
                  ok=False, identifiable=False, params={}, rmse=None, mae=None,
                  residual_lag1=None, durbin_watson=None, asymptote=None,
                  ci95=None, se=None, aic=None, aicc=None, bic=None, warnings=[],
                  correlation=None, rank=None, condition=None, starts=[],
                  window_s=[float(t_s[0]), float(t_s[-1])],
                  sample_sha256=hashlib.sha256(
                      np.column_stack((x, v)).astype("<f8").tobytes()
                  ).hexdigest())
    warnings = result["warnings"]
    if n <= k:
        warnings.append("insufficient_observations")
    if model in ("power", "cottrell") and x[0] <= 0:
        warnings.append("requires_positive_elapsed_time")
    if model == "cottrell":
        sources = cottrell_evidence or {}
        if not unit.endswith("A") or not all(
            isinstance(sources.get(key), str) and sources[key].strip()
            for key in COTTRELL_REQUIRED
        ):
            warnings.append("cottrell_assumptions_unverified")
        else:
            result["cottrell_evidence"] = {key: sources[key] for key in COTTRELL_REQUIRED}
    if warnings:
        return result
    dt, span = float(np.median(np.diff(x))), float(x[-1] - x[0])
    limits, seeds = _specify(model, dt, span, tau_bounds_s, p_bounds, initial)
    result["shape_bounds"] = list(limits)
    offset = 0.0 if model == "cottrell" else float(np.median(v))
    scale = float(np.max(np.abs(v - offset)))
    result["scale"] = scale
    if scale <= np.finfo(float).eps * 16 * np.max(np.abs(v)):
        warnings.append("zero_or_unresolved_dynamic_range")
        return result
    try:
        with np.errstate(over="raise", invalid="raise", divide="raise"):
            z = (v - offset) / scale
            theta, result["starts"] = _fit_shape(x, z, model, limits, seeds, max_nfev)
            if theta is None:
                warnings.append("no_converged_start")
                return result
            r, b, rank, basis, deriv = _project(x, z, model, theta)
            b *= scale
            b[0] += offset
            residual = -r * scale
            values, columns = [], []
            for j, coefficient in enumerate(b):
                values.append(float(coefficient))
                columns.append(basis[:, j])
                if j in deriv:
                    values.append(theta[j-1])
                    columns.append(deriv[j] * coefficient)
            jrank, cond, cov, corr = _diagnostics(np.column_stack(columns))
            rss = float(np.sum(residual ** 2))
            if not all(map(math.isfinite, [*values, rss])):
                raise FloatingPointError
            result.update(ok=True, params=dict(zip(NAMES[model], values)),
                          rmse=math.sqrt(rss / n), mae=float(np.mean(np.abs(residual))),
                          rank=jrank, condition=cond,
                          correlation=None if corr is None else corr.tolist())
            if rank < len(b) or jrank < k or cond is None or cond > 1e6:
                warnings.append("rank_or_condition")
            if corr is not None and np.max(np.abs(corr - np.eye(k))) > 0.995:
                warnings.append("strong_parameter_correlation")
            if theta:
                if any(min(t / limits[0], limits[1] / t) <= 1.001 for t in theta):
                    warnings.append("near_shape_bound")
                if model != "power" and (theta[0] < dt or theta[-1] > span):
                    warnings.append("time_scale_not_resolved")
                if model == "double" and theta[1] < 1.1 * theta[0]:
                    warnings.append("coincident_time_constants")
                for j in deriv:
                    if abs(b[j]) * np.ptp(basis[:, j]) < max(1e-7 * scale, result["rmse"]):
                        warnings.append("weak_component")
                        break
            result["identifiable"] = not warnings
            if result["identifiable"] and model not in ("drift", "cottrell"):
                result["asymptote"] = values[0]
            if model == "drift":
                warnings.append("drift_no_finite_asymptote")
            if model == "cottrell":
                warnings.append("valid_only_on_supported_interval")
            _intervals(result, cov, rss, residual, k, iid, limits)
    except (FloatingPointError, OverflowError, np.linalg.LinAlgError):
        warnings.append("numerical_failure")
        result.update(ok=False, identifiable=False, asymptote=None, ci95=None,
                      se=None, correlation=None, aic=None, aicc=None, bic=None)
    return result


def predict(fit, t_s):
    """Signed descriptive fitted response; extrapolation is not equilibrium."""
    import numpy as np
    if not fit["ok"]:
        raise ValueError("cannot predict from a failed fit")
    model, p = fit["model"], fit["params"]
    x = np.asarray(t_s, dtype=float) - fit["origin_s"]
    if x.ndim != 1 or not np.isfinite(x).all() or (x < 0).any():
        raise ValueError("finite 1D time array at or after origin required")
    if model in ("power", "cottrell") and (x <= 0).any():
        raise ValueError("positive elapsed time required")
    if model == "cottrell":
        lo, hi = fit["window_s"]
        if (np.asarray(t_s) < lo).any() or (np.asarray(t_s) > hi).any():
            raise ValueError("Cottrell outside documented fit interval")
    shape = [p[k] for k in NAMES[model] if k.startswith("tau") or k == "p"]
    coef = [p[k] for k in NAMES[model] if not k.startswith("tau") and k != "p"]
    with np.errstate(over="raise", invalid="raise", divide="raise"):
        values = _basis(x, model, shape)[0] @ coef
        if not np.isfinite(values).all():
            raise FloatingPointError("nonfinite prediction")
    return values.tolist()


def compare_models(t_s, y, *, unit, models=DEFAULT_MODELS, origin_s=0.0, iid=False,
                   **kwargs):
    """Same observations for every candidate; no automatic model selection."""
    return [fit_kinetics(t_s, y, m, unit=unit, origin_s=origin_s, iid=iid, **kwargs)
            for m in models]


def truncation_study(t_s, y, cutoffs_s, *, unit, target_s=None,
                     models=DEFAULT_MODELS, origin_s=0.0, **kwargs):
    """Nested windows ending at inclusive cutoffs; no cross-window IC ranking."""
    import numpy as np
    _validate(t_s, y, origin_s, unit)
    rows = []
    for cutoff in cutoffs_s:
        if not math.isfinite(cutoff) or cutoff < t_s[0] or cutoff > t_s[-1]:
            raise ValueError("cutoff must lie inside observed range")
        if target_s is not None and (not math.isfinite(target_s) or target_s < cutoff):
            raise ValueError("target must not precede cutoff")
        n = int(np.searchsorted(t_s, np.nextafter(float(cutoff), np.inf), side="right"))
        for fit in compare_models(t_s[:n], y[:n], unit=unit, models=models,
                                  origin_s=origin_s, **kwargs):
            fit.update(cutoff_s=float(cutoff), target_s=target_s, target_prediction=None)
            if target_s is not None and fit["identifiable"] and fit["model"] != "cottrell":
                fit["target_prediction"] = predict(fit, [target_s])[0]
            rows.append(fit)
    return rows
