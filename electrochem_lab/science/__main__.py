"""Auditable single-input Phase 3 entry point; never edits input or registry."""
import argparse
import csv
import hashlib
import io
import json
import platform
import sys
from pathlib import Path
from datetime import datetime, timezone
from math import isfinite
from uuid import uuid4


def digest(data):
    return hashlib.sha256(data).hexdigest()


def json_bytes(data):
    return (json.dumps(data, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False) + "\n").encode("utf-8")


def read_trace(data):
    """Only canonical CSV time_s,value. This does not recognize vendor files."""
    r = csv.reader(io.StringIO(data.decode("utf-8-sig"), newline=""), strict=True)
    if next(r, None) != ["time_s", "value"]:
        raise ValueError("expected explicit UTF-8 time_s,value header; no vendor/units guessing")
    t, y = [], []
    for lineno, row in enumerate(r, 2):
        if len(row) != 2:
            raise ValueError(f"line {lineno}: expected two fields")
        a, b = map(float, row)
        if not isfinite(a) or not isfinite(b):
            raise ValueError(f"line {lineno}: observed series must be finite; audit missingness separately")
        if t and a <= t[-1]:
            raise ValueError(f"line {lineno}: timestamps must be strictly increasing; no sorting")
        t.append(a)
        y.append(b)
    if len(t) < 3:
        raise ValueError("at least three observations required")
    return t, y


def fingerprint():
    here = Path(__file__).resolve().parent
    return {p.name: digest(p.read_bytes()) for p in sorted(here.glob("*.py"))}


def run(config_path, root=None):
    from .chrono import analyze, _units
    from .signal import smooth

    root = Path(root or Path(__file__).resolve().parents[2]).resolve(strict=True)
    cfg_path = Path(config_path).resolve(strict=True)
    cfg_bytes = cfg_path.read_bytes()
    cfg = json.loads(cfg_bytes)
    allowed = {"project", "acquisition_id", "method", "unit", "source", "source_sha256",
               "analysis", "smooth", "kinetics", "plot"}
    if not isinstance(cfg, dict) or set(cfg) - allowed:
        raise ValueError("unrecognized Phase 3 config keys")
    if "plot" in cfg and type(cfg["plot"]) is not bool:
        raise ValueError("plot must be a JSON boolean")
    if cfg["project"] not in {"LIG", "MIP", "SYNTHETIC"}:
        raise ValueError("project must be LIG, MIP or SYNTHETIC")
    if not isinstance(cfg["acquisition_id"], str) or not cfg["acquisition_id"].strip():
        raise ValueError("source acquisition ID is required")
    unit, method = cfg["unit"], cfg["method"]
    _units(method, unit)
    src = Path(cfg["source"])
    if not src.is_absolute():
        src = cfg_path.parent / src
    src = src.resolve(strict=True)
    data = src.read_bytes()
    if digest(data) != cfg["source_sha256"]:
        raise ValueError("source SHA-256 does not match config")
    t, y = read_trace(data)
    calc = dict(cfg["analysis"])
    input_kind = calc.pop("input_kind", "unspecified")
    metrics = {"input_series": analyze(t, y, unit=unit, method=method, input_kind=input_kind, **calc)}
    processed = None
    if "smooth" in cfg:
        processed = smooth(t, y, **cfg["smooth"])
        metrics["derived_smooth"] = analyze(t, processed, unit=unit, method=method, input_kind="derived", **calc)
        metrics["derived_smooth"]["usage"] = "offline comparison only; centered filtering uses future samples"
    if "kinetics" in cfg:
        from .kinetics import compare_models
        k = cfg["kinetics"]
        if not isinstance(k, dict) or set(k) != {"interval_s", "models", "origin_s"}:
            raise ValueError("kinetics requires interval_s, models, and origin_s only")
        lo, hi = k["interval_s"]
        if not isfinite(lo) or not isfinite(hi) or not t[0] <= lo < hi <= t[-1]:
            raise ValueError("kinetics interval outside observed domain")
        time, resp = zip(*[(a, b) for a, b in zip(t, y) if lo <= a <= hi])
        metrics["kinetics"] = compare_models(time, resp, unit=unit, models=k["models"],
                                           origin_s=k["origin_s"], iid=False)
    if src.read_bytes() != data:
        raise ValueError("source changed while reading")
    base = root / "local" / "phase3" / "runs" / cfg["project"]
    if not base.resolve().is_relative_to(root):
        raise ValueError("output directory redirects outside project")
    base.mkdir(parents=True, exist_ok=True)
    out = base / (datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid4().hex[:10])
    out.mkdir()
    (out / "config.json").write_bytes(cfg_bytes)
    (out / "metrics.json").write_bytes(json_bytes(metrics))
    with (out / "series.csv").open("x", encoding="utf-8", newline="") as fp:
        writer = csv.writer(fp)
        if processed is None:
            writer.writerow(("time_s", "input_value"))
            writer.writerows(zip(t, y))
        else:
            writer.writerow(("time_s", "input_value", "derived_smooth"))
            writer.writerows(zip(t, y, processed))
    figure = None
    if cfg.get("plot", False):
        from .plot import export_plot
        series = [{"x": t, "y": y, "label": "Input (declared " + input_kind + ")" if input_kind != "unspecified" else "Input"}]
        if processed is not None:
            series.append({"x": t, "y": processed, "label": "Smoothed (derived)", "kind": "dashed"})
        figure = export_plot(out / "trace", xlabel="Time (s)",
                             ylabel=f'{"Potential" if method == "OCP" else "Current"} ({unit})',
                             series=series)
    manifest = {
        "schema": 1, "project": cfg["project"], "acquisition_id": cfg["acquisition_id"],
        "identity_basis": "caller declaration; does not promote Phase 2 registry evidence",
        "source": str(src), "source_sha256": digest(data), "method": method, "value_unit": unit,
        "code": fingerprint(), "python": platform.python_version(), "figure": figure,
        "libraries": {k: sys.modules[k].__version__ for k in ("numpy", "scipy", "matplotlib") if k in sys.modules},
        "products": {p.name: digest(p.read_bytes()) for p in sorted(out.iterdir())},
    }
    if digest(src.read_bytes()) != manifest["source_sha256"]:
        raise ValueError("source changed during output; incomplete run")
    (out / "manifest.json").write_bytes(json_bytes(manifest))
    return out


def verify(run_dir):
    """Verify bytes and current environment; does not confer scientific validity."""
    r = Path(run_dir).resolve(strict=True)
    m = json.loads((r / "manifest.json").read_bytes())
    product_files = {p.name for p in r.iterdir()} - {"manifest.json"}
    if product_files != set(m["products"]):
        raise ValueError("product file set changed")
    if not {"config.json", "metrics.json", "series.csv"} <= product_files:
        raise ValueError("incomplete run")
    for name, sha in m["products"].items():
        if not (r / name).is_file() or (r / name).is_symlink() or digest((r / name).read_bytes()) != sha:
            raise ValueError(f"bad output hash: {name}")
    if digest(Path(m["source"]).read_bytes()) != m["source_sha256"]:
        raise ValueError("source hash changed")
    return {"hashes_ok": True, "current_code": m["code"] == fingerprint(),
            "current_python": m["python"] == platform.python_version(),
            "scope": "byte consistency, not computation replay or authenticity"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    sub.add_parser("run").add_argument("config")
    sub.add_parser("verify").add_argument("run_dir")
    args = parser.parse_args()
    try:
        result = {"run": str(run(args.config))} if args.action == "run" else verify(args.run_dir)
        print(json.dumps(result, ensure_ascii=False))
    except (ValueError, TypeError, KeyError, OSError, ImportError, ArithmeticError, csv.Error) as exc:
        parser.exit(2, f"Phase 3: {exc}\n")


if __name__ == "__main__":
    main()
