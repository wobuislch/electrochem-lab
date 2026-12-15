"""Experimental CV operators. Arrays in V, A, s; no smoothing or sign changes."""
import math
from statistics import fmean


def _values(data, minimum=1):
    values = tuple(map(float, data))
    if len(values) < minimum or not all(map(math.isfinite, values)):
        raise ValueError("need enough finite observations")
    return values


def segments(potential_v, *, reversal_v, closure_v):
    """Mark reversals by excursion from the running extremum; indices inclusive.

    Paired sweeps count only a return to the starting vertex within closure_v.
    Start the trace at a vertex; unmatched / partial sweeps have no cycle ID.
    """
    e = _values(potential_v, 3)
    if not (0 <= closure_v < reversal_v < math.inf):
        raise ValueError("need finite 0 <= closure_v < reversal_v")
    start, tip, direction, sweeps = 0, 0, 0, []
    for j, x in enumerate(e):
        if not direction:
            if abs(x - e[start]) < reversal_v:
                continue
            direction = 1 if x > e[start] else -1
            tip = j
        step = direction * (x - e[tip])
        if step >= 0:
            tip = j
        elif -step >= reversal_v:
            sweeps.append((start, tip, direction))
            start, tip, direction = tip, j, -direction
    if not direction:
        raise ValueError("no excursion reaches threshold")
    sweeps.append((start, len(e)-1, direction))
    result = [{"start": a, "end": b, "direction": d, "cycle": None}
              for a, b, d in sweeps]
    cycle = 0
    k = 0
    while k + 1 < len(result):
        a, b = result[k:k+2]
        if abs(e[b["end"]] - e[a["start"]]) <= closure_v:
            cycle += 1
            a["cycle"] = b["cycle"] = cycle
            k += 2
        else:
            k += 1
    return result


def _branch(potential_v, current_a, baseline_a):
    e = _values(potential_v, 3)
    i, bg = _values(current_a), _values(baseline_a)
    if not len(e) == len(i) == len(bg):
        raise ValueError("baseline and current must match the selected branch")
    sign = 1 if e[-1] > e[0] else -1
    if e[-1] == e[0] or any(sign*(b-a) < 0 for a, b in zip(e, e[1:])):
        raise ValueError("need one monotone branch; inspect reversals")
    return e, _values(a-b for a, b in zip(i, bg))


def peak(potential_v, current_a, *, baseline_a, polarity, min_height_a):
    """Unique interior maximum on one preselected branch; no implicit pairing."""
    e, i = _branch(potential_v, current_a, baseline_a)
    if polarity not in ("oxidation", "reduction") or not 0 <= min_height_a < math.inf:
        raise ValueError("declare oxidation/reduction, finite minimum height")
    sign = 1 if polarity == "oxidation" else -1
    z = tuple(sign*x for x in i)
    idx = z.index(max(z))
    if (z[idx] <= 0 or z[idx] < min_height_a or idx in (0, len(i)-1)
            or z.count(z[idx]) != 1 or e[idx] in (e[0], e[-1])):
        raise ValueError("wrong sign, insufficient height, clipped or ambiguous peak")
    return dict(index=idx, potential_v=e[idx], current_a=i[idx], polarity=polarity)


def separation(oxidation, reduction, *, same_couple_and_cycle):
    """Return signed Epa - Epc in volts, only for an externally paired couple."""
    if (same_couple_and_cycle is not True or oxidation["polarity"] != "oxidation"
            or reduction["polarity"] != "reduction"):
        raise ValueError("confirm peak pairing, order and cycle first")
    return oxidation["potential_v"] - reduction["potential_v"]


def charge(time_s, potential_v, current_a, *, baseline_a):
    """Over a declared peak interval; signed oriented area is NOT charge."""
    e, i = _branch(potential_v, current_a, baseline_a)
    t = _values(time_s)
    if len(t) != len(i) or any(a >= b for a, b in zip(t, t[1:])):
        raise ValueError("need aligned, strictly increasing time")
    def integrate(x):
        return math.fsum((b-a)*(u/2+v/2) for a,b,u,v in zip(x, x[1:], i, i[1:]))
    return dict(charge_c=integrate(t), oriented_area_av=integrate(e))


def scan_rate(rate_v_s, peak_a):
    """Descriptive two-model comparison with free intercept on matched peaks."""
    v, p = _values(rate_v_s, 3), _values(peak_a)
    if (len(v) != len(p) or min(v) <= 0 or len(set(v)) < 3
            or min(p) <= 0 <= max(p)):
        raise ValueError("three distinct positive rates and same-sign peaks required")
    def line(x):
        cx, cy = fmean(x), fmean(p)
        ss = math.fsum((a-cx)**2 for a in x)
        if not ss:
            raise ValueError("unresolved rate variation")
        slope = math.fsum((a-cx)*(b-cy) for a,b in zip(x,p))/ss
        intercept = cy - slope*cx
        residuals = tuple(b - (slope*a + intercept) for a,b in zip(x,p))
        return dict(slope=slope, intercept_a=intercept, residuals_a=residuals,
                    rmse_a=math.sqrt(fmean(r*r for r in residuals)))
    return {"rate": line(v), "sqrt_rate": line(tuple(map(math.sqrt, v)))}


def ecsa(*, peak_magnitude_a, rate_v_s, electrons, diffusion_cm2_s,
         concentration_mol_cm3, temperature_k, reversible, planar_semi_infinite,
         diffusion_only, baseline_verified):
    """Randles-Sevcik apparent area in cm². Use independent probe evidence."""
    if not all(x is True for x in (reversible, planar_semi_infinite,
                                    diffusion_only, baseline_verified)):
        raise ValueError("ECSA assumptions unverified")
    if (type(electrons) is not int or electrons < 1 or
            min(_values((peak_magnitude_a, rate_v_s, diffusion_cm2_s,
                         concentration_mol_cm3, temperature_k))) <= 0):
        raise ValueError("positive probe quantities and integer n required")
    nf = electrons * 96485.33212331001
    return peak_magnitude_a / (0.4463*nf*concentration_mol_cm3 *
           math.sqrt(nf*diffusion_cm2_s*rate_v_s/(8.31446261815324*temperature_k)))
