"""Desktop unit catalogue. Conversions are explicit; magnitudes are never unit evidence."""
from decimal import Decimal
from math import isfinite

# Phase 1 provenance includes core.py; never mutate its global scales.
from ..core import SCALES as _CORE

SCALES = dict(_CORE, min=("time", 60.), h=("time", 3600.),
              uV=("voltage", 1e-6), nV=("voltage", 1e-9), pV=("voltage", 1e-12),
              pA=("current", 1e-12), pM=("concentration", 1e-12))
_ALIASES = {"sec": "s", **{prefix+"mol/L": prefix+"M" for prefix in ("", "m", "u", "n", "p")}}


def normalize_method(value):
    """Normalize recognized chrono-method spellings only; leave custom methods intact."""
    token = str(value or "").strip()
    key = token.casefold().replace("–", "-").replace("−", "-").replace("‑", "-")
    return {"i-t": "i-t", "ocp": "OCP"}.get(key, token)


def normalize(symbol):
    """Canonical spelling only. Case matters: M and m are not interchangeable."""
    token = str(symbol or "").strip().replace("µ", "u").replace("μ", "u")
    return _ALIASES.get(token, token)


def dimension(symbol):
    return SCALES.get(normalize(symbol), (None,))[0]


def convert(value, source, target):
    """Convert only known physical dimensions, preserving decimal boundaries."""
    a, b = normalize(source), normalize(target)
    if a not in SCALES or b not in SCALES or SCALES[a][0] != SCALES[b][0]:
        raise ValueError(f"单位不明或量纲冲突：{a} → {b}")
    if isinstance(value, bool):
        raise ValueError("布尔值不能作为实验数值。")
    try:
        numeric = float(value)
    except (TypeError, OverflowError, ValueError) as exc:
        raise ValueError("单位转换需要有限实数。") from exc
    if not isfinite(numeric):
        raise ValueError("单位转换需要有限实数。")
    # 350 * 0.001 is not necessarily equal to the float literal 0.35.
    result = float(Decimal(str(numeric)) * Decimal(str(SCALES[a][1])) /
                   Decimal(str(SCALES[b][1])))
    if not isfinite(result) or (numeric != 0 and result == 0):
        raise ValueError("单位转换溢出或下溢，请调整尺度。")
    return result
