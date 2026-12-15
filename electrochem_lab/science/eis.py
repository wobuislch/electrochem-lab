"""Experimental EIS tools; e^(jωt) convention, input Hz and Ω, no relabeling."""
import math


def _finite(values):
    return tuple(float(v) for v in values)


def spectrum(f_hz, real_ohm, imaginary_ohm, *, convention):
    """Read one strictly ordered sweep, retaining frequency order and signed Im."""
    f, re, col = map(_finite, (f_hz, real_ohm, imaginary_ohm))
    if convention not in ("im", "minus_im"):
        raise ValueError("declare 'im' or 'minus_im' explicitly")
    if not f or not len(f) == len(re) == len(col):
        raise ValueError("need aligned nonempty columns")
    if not all(math.isfinite(x) and x > 0 for x in f):
        raise ValueError("positive finite Hz required")
    df = tuple(b-a for a, b in zip(f, f[1:]))
    if df and min(df) <= 0 <= max(df):
        raise ValueError("repeated frequencies or mixed sweeps; do not auto-sort")
    im = col if convention == "im" else tuple(-y for y in col)
    mag = tuple(math.hypot(x, y) for x,y in zip(re, im))
    if not all(math.isfinite(z) and z > 0 for z in mag):
        raise ValueError("nonfinite impedance or undefined phase at zero")
    phase = tuple(math.degrees(math.atan2(y, x)) for x, y in zip(re, im))
    return dict(frequency_hz=f, real_ohm=re, imag_ohm=im, input_convention=convention,
                minus_imag_ohm=tuple(-y for y in im), magnitude_ohm=mag, phase_deg=phase)


def impedance(f_hz, *, rs_ohm, rct_ohm, c_f):
    """Ideal Rs + (Rct || C), not a general electrode model."""
    f = _finite(f_hz)
    if not f or not all(0 < x < math.inf for x in (*f, rs_ohm, rct_ohm, c_f)):
        raise ValueError("frequency, resistances and capacitance must be positive")
    return tuple(rs_ohm + rct_ohm/(1 + 2j*math.pi*x*rct_ohm*c_f) for x in f)


def fit_rc(spec, *, conditions_verified, sigma_ohm=None):
    """Weighted joint fit on real/imaginary parts. No inference of mechanism.

    conditions_verified must explicitly acknowledge a compatible measurement.
    sigma_ohm: known per-frequency SD for each independent quadrature, or None
    for unweighted descriptive fit. Reporting gates are conservative diagnostics.
    """
    if conditions_verified is not True:
        raise ValueError("check provenance, units, bias, small signal and stationarity")
    import numpy as np
    from scipy.optimize import least_squares
    s = spectrum(spec["frequency_hz"], spec["real_ohm"], spec["imag_ohm"], convention="im")
    f, x, y = (np.asarray(s[k]) for k in ("frequency_hz", "real_ohm", "imag_ohm"))
    n = len(f)
    sigma = np.ones(n) if sigma_ohm is None else np.asarray(_finite(sigma_ohm))
    if sigma.shape != f.shape or not np.all(np.isfinite(sigma) & (sigma > 0)):
        raise ValueError("need one positive finite SD per frequency")
    if (n < 7 or x.min() <= 0 or x.max() == x.min() or y.min() >= 0
            or np.argmin(y) in (0,n-1)):
        raise ValueError("need positive Re, impedance variation and interior capacitive apex")
    # Log parameters enforce positivity and remove units from conditioning.
    start = np.array([x.min(), np.ptp(x), 1/(2*np.pi*f[np.argmin(y)]*np.ptp(x))])
    if not np.all(np.isfinite(start) & (start > 0)):
        raise ValueError("ill-scaled input")
    def residual(q):
        rs, rt, c = start*np.exp(q)
        dz = (rs + rt/(1 + 2j*np.pi*f*rt*c) - (x+1j*y))/sigma
        return np.r_[dz.real, dz.imag]
    result = least_squares(residual, np.zeros(3), bounds=(-15,15),
                           x_scale="jac", gtol=1e-12, ftol=1e-12, xtol=1e-12)
    if not result.success or np.any(result.active_mask):
        raise ValueError("RC optimizer failed or touched numerical bounds")
    p = start*np.exp(result.x)
    fc = 1/(2*np.pi*p[1]*p[2])
    _, singular, vt = np.linalg.svd(result.jac, full_matrices=False)
    if (singular[-1] <= singular[0]*1e-6 or min(f) > fc/10 or max(f) < 10*fc):
        raise ValueError("ill-conditioned fit or insufficient coverage around arc")
    # Linearized local SE only for independently supplied known SD.
    se = None
    if sigma_ohm is not None:
        se = tuple(map(float, p*np.sqrt(np.diag((vt.T/singular**2)@vt))))
    errors = result.fun.reshape(2, n)*sigma
    norm = float(np.linalg.norm(errors) / np.linalg.norm(x+1j*y))
    # Normalize a second time by arc diameter: large Rs may hide an inadequate arc.
    arc_error = float(np.linalg.norm(errors)/(np.sqrt(n)*p[1]))
    return dict(rs_ohm=float(p[0]), rct_ohm=float(p[1]), c_f=float(p[2]),
                corner_hz=float(fc), local_se_rs_rct_c=se, residual_re_ohm=errors[0].tolist(),
                residual_im_ohm=errors[1].tolist(), relative_l2=norm, relative_arc_rms=arc_error,
                jacobian_condition=float(singular[0]/singular[-1]),
                weighted_sse=float(2*result.cost), dof=2*n-3,
                weighting="equal" if sigma_ohm is None else "known_quadrature_sd",
                status="experimental_review_residuals_not_mechanism")
