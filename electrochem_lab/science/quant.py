"""Small-sample calibration, descriptive checks and *conditional* inference.

Rows must represent the chosen experimental unit, not windows of a trace.
No implicit concentration conversion, clipping, outlier rejection or linearization.
See docs/methods/phase3_quant.md for equations, assumptions and examples.
"""
from math import fsum, isfinite, log, log10, sqrt, ulp
from statistics import NormalDist, mean, stdev

_UNITS = {"M", "mM", "uM", "μM", "µM", "nM", "pM", "mol/L",
          "mmol/L", "umol/L", "μmol/L", "µmol/L", "nmol/L", "pmol/L"}
_UNKNOWN = {"", "unknown", "?", "none", "nan", "na", "n/a", "待核", "未知"}


def _num(v):
    if isinstance(v, (str, bytes, bool, complex)) or v is None:
        raise ValueError("a finite real number is required")
    x = float(v)
    if not isfinite(x):
        raise ValueError("non-finite value; check raw measurement and transform")
    return x


def _vec(values, n=1):
    out = [_num(v) for v in values]
    if len(out) < n:
        raise ValueError(f"at least {n} observations required")
    return out


def _ids(ids, n, independent):
    if type(independent) is not bool:
        raise ValueError("independence must be explicit")
    if ids is None and not independent:
        return None
    if ids is None or isinstance(ids, (str, bytes)):
        raise ValueError("provide one documented experimental-unit ID per row")
    ids = list(ids)
    if len(ids) != n or any(not isinstance(i, str) or i.strip().casefold() in _UNKNOWN
                            for i in ids):
        raise ValueError("missing/unknown experimental-unit ID")
    ids = [s.strip() for s in ids]
    if len(set(ids)) != n:
        raise ValueError("repeated unit: aggregate correctly or use a grouped model")
    return ids


def _level(confidence):
    level = _num(confidence)
    if not 0 < level < 1 or (1 - level) / 2 == 0.5:
        raise ValueError("confidence must be in (0, 1)")
    return level


def _interval(value, se, q):
    return [_num(value - q * se), _num(value + q * se)]


def _metrics(y, fitted, w):
    errors = [_num(a - b) for a, b in zip(y, fitted, strict=True)]
    n = len(y)
    ybar = fsum(v * a for v, a in zip(w, y)) / fsum(w)
    rss = _num(fsum(v * r**2 for v, r in zip(w, errors)))
    tss = _num(fsum(v * (a - ybar)**2 for v, a in zip(w, y)))
    return dict(n=n, fitted=fitted, residuals=errors, weighted_rss=rss,
                r2=None if tss == 0 or min(y) == max(y) else _num(1 - rss / tss),
                rmse=_num(sqrt(fsum(r*r for r in errors) / n)),
                mae=_num(fsum(map(abs, errors)) / n))


def fit_linear(x, y, *, weights=None, absolute_sigma=False, ids=None,
               independent=False, confidence=.95, x_unit="", y_unit=""):
    """OLS or inverse-variance WLS with intercept. Inference is opt-in.

    x is already on the scale being fit. With absolute_sigma, weights must
    equal 1/Var(y_i); otherwise an unknown common factor is estimated.
    """
    x, y = _vec(x, 2), _vec(y, 2)
    n = len(x)
    ids = _ids(ids, n, independent)
    level = _level(confidence)
    if type(absolute_sigma) is not bool or (absolute_sigma and weights is None):
        raise ValueError("absolute_sigma=True requires known inverse variances")
    w = [1.] * n if weights is None else _vec(weights)
    if len(y) != n or len(w) != n or min(w) <= 0:
        raise ValueError("equal lengths and strictly positive weights required")
    total = _num(fsum(w))
    # Center before multiplying; the uncentered normal equations can cancel.
    def center(v):
        return _num(v[0] + fsum(i * (j - v[0]) for i, j in zip(w, v)) / total)
    xbar, ybar = center(x), center(y)
    dx = [a - xbar for a in x]
    sxx = _num(fsum(v * d**2 for v, d in zip(w, dx)))
    if sxx <= 0 or max(x) - min(x) <= 8 * ulp(max(map(abs, x))):
        raise ValueError("degenerate or numerically indistinguishable x levels")
    slope = _num(fsum(v*d*(b-ybar) for v, d, b in zip(w, dx, y)) / sxx)
    intercept = _num(ybar - slope*xbar)
    metrics = _metrics(y, [_num(ybar+slope*d) for d in dx], w)
    df = n - 2
    warnings = []
    # No t-based inference for unknown repeat structure or perfect residuals.
    s2 = metrics["weighted_rss"] / df if df > 0 else None
    if metrics["rmse"] <= 32 * ulp(max(map(abs, y))):
        s2 = None
        warnings.append("residual_scale_unresolved")
    scale = 1.0 if absolute_sigma else s2
    leverage = [_num(v * (1/total + d*d/sxx)) for v, d in zip(w, dx)]
    cook, standardized = [], []
    for r, h, v in zip(metrics["residuals"], leverage, w):
        if not s2 or 1-h <= 1.e-12:
            cook.append(None)
            standardized.append(None)
        else:
            z = _num(sqrt(v)*r / sqrt(s2*(1-h)))
            standardized.append(z)
            cook.append(_num(z*z*h / (2*(1-h))))
    if any(h >= 1-1.e-12 for h in leverage):
        warnings.append("deletion_may_destroy_rank")
    q = sa = sb = ca = cb = p = None
    if not independent:
        warnings.append("independence_unconfirmed_descriptive_only")
    elif not scale:
        warnings.append("no_estimable_error_variance")
    else:
        if absolute_sigma:
            dist = NormalDist()
            q = -dist.inv_cdf((1-level)/2)
        else:
            from scipy.stats import t
            q = _num(t.isf((1-level)/2, df))
        sb = _num(sqrt(scale/sxx))
        sa = _num(sqrt(scale*(1/total + xbar*xbar/sxx)))
        if sb <= 0 or sa <= 0:
            raise ValueError("variance underflow: rescale units")
        cb, ca = _interval(slope, sb, q), _interval(intercept, sa, q)
        if absolute_sigma:
            from math import erfc
            p = erfc(abs(slope)/sb/sqrt(2))
        else:
            p = _num(2*t.sf(abs(slope)/sb, df))
    return dict(**metrics, method="OLS" if weights is None else "WLS",
                slope=slope, intercept=intercept, x_mean=xbar, y_mean=ybar,
                x_range=[min(x), max(x)], x_unit=x_unit, y_unit=y_unit,
                ids=ids, weights=w, independent=independent, confidence=level,
                absolute_sigma=absolute_sigma, df=df, scale=scale if q else None,
                critical=q, sxx=sxx, slope_se=sb, intercept_se=sa, slope_ci=cb,
                intercept_ci=ca, slope_p_two_sided=p, leverage=leverage,
                standardized_residuals=standardized, cooks_distance=cook,
                warnings=warnings)


def predict(fit, x0, *, new_weight=None):
    """Pointwise response at a coordinate on the FITTED axis, not inverse calibration."""
    if fit["method"] not in {"OLS", "WLS"}:
        raise ValueError("prediction intervals only implemented for OLS/WLS")
    x0 = _num(x0)
    if new_weight is not None and (_num(new_weight) <= 0 or fit["method"] == "OLS"):
        raise ValueError("new_weight must be positive and only used with WLS")
    mu = _num(fit["y_mean"] + fit["slope"]*(x0-fit["x_mean"]))
    lo, hi = fit["x_range"]
    out = dict(mean=mu, mean_ci=None, prediction_interval=None,
               extrapolated=not lo <= x0 <= hi, warnings=list(fit["warnings"]))
    if out["extrapolated"]:
        out["warnings"].append("outside_fit_range")
    if fit["critical"] is None:
        return out
    h = 1/fsum(fit["weights"]) + (x0-fit["x_mean"])**2/fit["sxx"]
    q, s = fit["critical"], fit["scale"]
    out["mean_ci"] = _interval(mu, sqrt(s*h), q)
    if fit["method"] == "OLS":
        new_weight = 1.
    if new_weight is None:
        out["warnings"].append("new_weight_required_for_wls_prediction")
    else:
        out["prediction_interval"] = _interval(mu, sqrt(s*(h+1/new_weight)), q)
    return out


def fit_calibration(concentrations, y, *, unit, model="linear", **kw):
    """Numeric concentration values are all expressed in the one declared unit."""
    c = _vec(concentrations, 2)
    if unit not in _UNITS or model not in {"linear", "log10"} or min(c) < 0:
        raise ValueError("use a supported molar unit, nonnegative levels and known model")
    if model == "log10" and min(c) <= 0:
        raise ValueError("log10 of zero is undefined; never replace a blank by epsilon")
    log_axis = model == "log10"
    fit = fit_linear([log10(v) for v in c] if log_axis else c, y,
                     x_unit=f"log10(c / 1 {unit})" if log_axis else unit, **kw)
    fit.update(model=model, concentration_unit=unit,
               sensitivity_axis="per_decade" if log_axis else "per_concentration_unit")
    return fit


def fit_nernst(activity, potential_mv, *, charge, temperature_k, **kw):
    """Use *dimensionless activities* and potential in mV, indicator minus reference."""
    a = _vec(activity, 2)
    T = _num(temperature_k)
    if min(a) <= 0 or T <= 0 or type(charge) is not int or not charge:
        raise ValueError("positive activities, positive kelvin and signed nonzero integer z required")
    fit = fit_linear([log10(v) for v in a], potential_mv, x_unit="log10(activity)",
                     y_unit="mV", **kw)
    expected = 1000 * log(10) * 8.31446261815324 * T / (96485.33212331002*charge)
    fit.update(model="activity", ideal_mv_per_decade=expected, charge=charge,
               temperature_k=T, sensitivity_axis="per_decade")
    fit["warnings"].append("ideal_comparator_requires_equilibrium_selectivity_constant_reference")
    return fit


def fit_huber(x, y, *, delta, ids=None, x_unit="", y_unit=""):
    """Huber M-estimate with threshold delta in the unit of y; no OLS CIs."""
    import numpy as np
    from scipy.optimize import least_squares
    init = fit_linear(x := _vec(x, 3), y := _vec(y, 3), ids=ids)
    delta = _num(delta)
    if delta <= 0:
        raise ValueError("specify a positive Huber threshold in response units")
    # Standardize x, start at the y median. This is robust to y, not leverage.
    center = init["x_mean"]
    span = max(x) - min(x)
    z = (np.asarray(x)-center)/span
    f = least_squares(lambda p: p[0]+p[1]*z-y, [np.median(y), 0.],
                      loss="huber", f_scale=delta, x_scale="jac", max_nfev=2000)
    if not f.success:
        raise ValueError(f"Huber fit did not converge: {f.message}")
    slope = _num(f.x[1]/span)
    fitted = [_num(v) for v in f.x[0]+f.x[1]*z]
    m = _metrics(y, fitted, [1.]*len(y))
    influence_weights = [1. if abs(e) <= delta else delta/abs(e) for e in m["residuals"]]
    return dict(**m, method="Huber", slope=slope, intercept=_num(f.x[0]-slope*center),
                ids=init["ids"], delta=delta, influence_weights=influence_weights,
                x_unit=x_unit, y_unit=y_unit, slope_ci=None, intercept_ci=None,
                warnings=["descriptive_only_not_robust_to_high_leverage"])


def fit_nonlinear(x, y, function, *, initial, bounds, ids=None, independent=False,
                  confidence=.95, x_unit="", y_unit="", max_nfev=2000):
    """Fit y = function(x, *parameters) on raw y; finite bounds required."""
    import numpy as np
    from scipy.optimize import least_squares
    from scipy.stats import t
    x, y, p = _vec(x), _vec(y), _vec(initial)
    n, k = len(y), len(p)
    ids, level = _ids(ids, n, independent), _level(confidence)
    lb, ub = map(_vec, bounds)
    if len(x) != n or n <= k or len(lb) != k or len(ub) != k:
        raise ValueError("check dimensions and residual degrees of freedom")
    if not all(a < v < b for a, v, b in zip(lb, p, ub)):
        raise ValueError("initial parameters must lie strictly within bounds")

    def model(par):
        v = np.asarray(function(np.asarray(x), *par))
        if v.shape != (n,) or np.iscomplexobj(v) or not np.isfinite(v).all():
            raise ValueError("invalid model shape or non-real/non-finite response")
        return v.astype(float)

    fit = least_squares(lambda par: model(par)-y, p, bounds=(lb, ub),
                        jac="3-point", x_scale="jac", max_nfev=max_nfev)
    if not fit.success:
        raise ValueError(f"nonlinear fit did not converge: {fit.message}")
    m = _metrics(y, model(fit.x).tolist(), [1.]*n)
    warnings = ["local_solution_only"]
    # SVD of column-normalized Jacobian; map covariance back to physical units.
    scale = np.linalg.norm(fit.jac, axis=0)
    _, s, vt = np.linalg.svd(fit.jac/np.where(scale > 0, scale, 1), full_matrices=False)
    cond = _num(s[0]/s[-1]) if s[-1] > 0 and s[-1] > s[0]*1e-15 else None
    if cond is None or cond > 1e8:
        warnings.append("ill_conditioned_jacobian")
    if fit.active_mask.any() or np.any(np.minimum(fit.x-lb, ub-fit.x) <=
                                       1.e-7 * (np.asarray(ub)-lb)):
        warnings.append("near_parameter_bound")
    if not independent:
        warnings.append("independence_unconfirmed_descriptive_only")
    if m["rmse"] <= 32*ulp(max(map(abs, y))):
        warnings.append("residual_scale_unresolved")
    se = ci = None
    if len(warnings) == 1:
        cov0 = (vt.T / s**2) @ vt / np.outer(scale, scale)
        se = [_num(v) for v in np.sqrt(np.diag(cov0)*m["weighted_rss"]/(n-k))]
        q = _num(t.isf((1-level)/2, n-k))
        ci = [_interval(v, e, q) for v, e in zip(fit.x, se)]
        if any(l <= a or h >= b for (l, h), a, b in zip(ci, lb, ub)):
            warnings.append("local_interval_crosses_bounds")
            se = ci = None
    return dict(**m, method="nonlinear_least_squares", parameters=fit.x.tolist(),
                converged=True, ids=ids, independent=independent, initial=p,
                bounds=[lb, ub], confidence=level, parameter_se=se, parameter_ci=ci,
                scaled_condition=cond, x_unit=x_unit, y_unit=y_unit, warnings=warnings)


def fit_langmuir(concentrations, y, *, unit, initial, bounds, **kw):
    """Empirical offset + amplitude*c/(K+c); K and c in the same unit."""
    c = _vec(concentrations)
    if unit not in _UNITS or min(c) < 0 or len(set(c)) < 3:
        raise ValueError("need molar unit and three distinct nonnegative levels")
    if len(initial) != 3 or len(bounds[0]) != 3 or bounds[0][2] < 0:
        raise ValueError("use offset, amplitude, K with nonnegative lower K bound")
    out = fit_nonlinear(c, y, lambda x, a, b, k: a+b*x/(k+x), initial=initial,
                        bounds=bounds, x_unit=unit, **kw)
    out.update(model="langmuir_shape", concentration_unit=unit)
    out["warnings"].append("empirical_shape_not_proof_of_binding")
    return out


def describe(y, *, mean_floor=0.):
    """Sample SD and magnitude-denominator RSD, not an independent sample claim."""
    y = _vec(y, 2)
    floor = _num(mean_floor)
    if floor < 0:
        raise ValueError("mean_floor must be nonnegative in response units")
    m, sd = mean(y), stdev(y)
    unresolved = abs(m) <= max(floor, 32*ulp(max(map(abs, y))))
    return dict(n=len(y), mean=m, sd=sd, mean_floor=floor,
                rsd_percent=None if unresolved else _num(100*sd/abs(m)),
                warnings=["mean_near_zero"] if unresolved else [])


def repeatability(y, *, ids, independent=False, mean_floor, unit):
    """Provide a documented independent unit per repeat under like conditions."""
    y = _vec(y, 2)
    ids = _ids(ids, len(y), independent)
    if not independent or not unit.strip():
        raise ValueError("independent repeats under the same conditions and unit required")
    return dict(**describe(y, mean_floor=mean_floor), ids=ids, unit=unit)


def recovery(found, unspiked, added, *, unit):
    """Matched spike recovery; all inputs on a common concentration/volume basis."""
    if unit not in _UNITS or _num(added) <= 0:
        raise ValueError("a positive concentration spike and known molar unit required")
    return _num(100*(_num(found)-_num(unspiked))/_num(added))


def detection_limits(calibration, blanks, *, blank_ids, response_unit, evidence,
                     independent=False, convention="3.3/10"):
    """Blank-SD estimates ONLY; never validation or a substitute for matrix evidence."""
    f = calibration
    if f.get("model") != "linear" or f.get("method") not in {"OLS", "WLS"}:
        raise ValueError("requires linear concentration calibration, not log/kinetic slope")
    if not f["independent"] or not f["slope_ci"] or f["slope_ci"][0] <= 0 <= f["slope_ci"][1]:
        raise ValueError("independently supported nonzero sensitivity required")
    if not independent or not isinstance(evidence, str) or evidence.strip().casefold() in _UNKNOWN:
        raise ValueError("document representative blanks, linearity near zero and independent units")
    if not response_unit or response_unit != f["y_unit"]:
        raise ValueError("blank response unit must match calibration")
    y = _vec(blanks, 3)
    names = _ids(blank_ids, len(y), independent)
    if set(names).intersection(f["ids"]):
        raise ValueError("blank IDs reused from calibration")
    if convention not in {"3/10", "3.3/10"}:
        raise ValueError("choose 3/10 or 3.3/10, both based on independent blank SD")
    sd = stdev(y)
    if sd <= 32*ulp(max(map(abs, y))):
        raise ValueError("no resolved blank dispersion")
    k = 3.3 if convention == "3.3/10" else 3.
    factor = _num(sd/abs(f["slope"]))
    if factor == 0:
        raise ValueError("underflow: rescale units")
    lod, loq = _num(k*factor), _num(10*factor)
    warnings = ["estimate_only_verify_low_level_precision_and_bias"]
    if len(y) < 10:
        warnings.append("few_blank_repeats")
    if not f["x_range"][0] <= lod < loq <= f["x_range"][1]:
        warnings.append("outside_calibration_range")
    return dict(lod=lod, loq=loq, unit=f["concentration_unit"], convention=convention,
                blank_sd=sd, blank_mean=mean(y), response_unit=response_unit,
                blank_ids=names, evidence=evidence, warnings=warnings)


def mean_test(y, null, *, ids, independent=False, confidence=.95):
    """Two-sided one-sample t-test; use paired differences for matched designs."""
    from scipy.stats import t
    y = _vec(y, 2)
    ids = _ids(ids, len(y), independent)
    if not independent or stdev(y) <= 32*ulp(max(map(abs, y))):
        raise ValueError("independent units and resolved variance required")
    level, m, df = _level(confidence), mean(y), len(y)-1
    se = stdev(y)/sqrt(len(y))
    stat = _num((m-_num(null))/se)
    return dict(t=stat, df=df, ids=ids, mean=m, confidence=level, null=_num(null),
                p_two_sided=_num(2*t.sf(abs(stat), df)),
                mean_ci=_interval(m, se, _num(t.isf((1-level)/2, df))))


def propagated_sd(gradient, covariance):
    """First-order standard uncertainty of a scalar output, including correlations."""
    import numpy as np
    g = np.asarray(_vec(gradient))
    c = np.asarray([_vec(row) for row in covariance])
    if (c.shape != (g.size, g.size) or not np.allclose(c, c.T, rtol=1e-12, atol=0)
            or np.any(c.diagonal() < 0)):
        raise ValueError("expected symmetric covariance matrix with nonnegative diagonal")
    sd = np.sqrt(c.diagonal())
    if np.any(c[sd == 0] != 0):
        raise ValueError("zero-variance components cannot covary")
    scale = np.where(sd > 0, sd, 1)
    corr = c / scale[:, None] / scale[None, :]
    if not np.isfinite(corr).all() or np.linalg.eigvalsh(corr)[0] < -1e-12:
        raise ValueError("covariance must be positive semidefinite")
    return sqrt(max(0., _num(g @ c @ g)))
