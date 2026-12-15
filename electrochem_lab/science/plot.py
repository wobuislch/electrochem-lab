"""Local scientific figures. Importing this module does not import Matplotlib."""
from dataclasses import dataclass, asdict
from math import isfinite
from pathlib import Path


@dataclass(frozen=True)
class PlotStyle:
    width_in: float = 5.2
    height_in: float = 3.25
    font_pt: float = 9
    dpi: int = 300


def export_plot(stem, *, xlabel, ylabel, series, bands=(), xlog=False, ylog=False,
                style=PlotStyle(), formats=("svg", "pdf", "png")):
    """Draw one panel, preserving signed values and input order.

    Series: dict with x, y, label, optional kind='line'/'points'/'dashed'.
    Bands: dict with x, low, high, label; ascending x, explicit interval convention.
    Returns rendering configuration, not raw data. Never overwrite an existing figure.
    """
    import matplotlib as mpl
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.figure import Figure

    stem = Path(stem)
    formats = tuple(formats)
    if not formats or len(set(formats)) != len(formats) or set(formats) - {"svg", "pdf", "png"}:
        raise ValueError("formats must be a distinct, nonempty subset of SVG, PDF, PNG")
    if not xlabel or not ylabel:
        raise ValueError("axis labels must declare quantity and unit")
    if (not all(isfinite(x) and 0 < x < 40 for x in (style.width_in, style.height_in, style.font_pt))
            or type(style.dpi) is not int or not 72 <= style.dpi <= 1200):
        raise ValueError("invalid plot dimensions, font size or dpi")
    paths = [stem.with_name(stem.name + "." + f) for f in formats]
    if any(p.exists() or p.is_symlink() for p in paths):
        raise FileExistsError("refusing to overwrite an existing figure")
    series, bands = tuple(series), tuple(bands)
    if not series:
        raise ValueError("requires at least one series")
    palette = ("#286475", "#9C593A", "#6A6081", "#4D7655", "#727986")
    params = {"font.family": ["DejaVu Sans"], "font.size": style.font_pt, "axes.linewidth": .8,
              "axes.spines.right": False, "axes.spines.top": False, "pdf.fonttype": 42,
              "svg.fonttype": "none", "svg.hashsalt": "electrochem-lab-phase3",
              "axes.labelcolor": "#20262C", "text.color": "#20262C"}
    def numbers(z, positive=False):
        z = tuple(float(v) for v in z)
        if not z or any(not isfinite(v) or (positive and v <= 0) for v in z):
            raise ValueError("missing/nonfinite coordinates or nonpositive logarithmic axis")
        return z

    with mpl.rc_context(params):
        fig = Figure(figsize=(style.width_in, style.height_in), layout="constrained")
        FigureCanvasAgg(fig)
        ax = fig.subplots()
        for j, band in enumerate(bands):
            x, low, high = numbers(band["x"], xlog), numbers(band["low"], ylog), numbers(band["high"], ylog)
            if (len(x) != len(low) or len(x) != len(high)
                    or any(a >= b for a, b in zip(x, x[1:])) or any(a > b for a, b in zip(low, high))):
                raise ValueError("interval must have aligned, ordered vertices")
            ax.fill_between(x, low, high, color=palette[j % len(palette)], alpha=.14,
                            label=band["label"], linewidth=0)
        for j, line in enumerate(series):
            x, y = numbers(line["x"], xlog), numbers(line["y"], ylog)
            if len(x) != len(y):
                raise ValueError("mismatched coordinates")
            kind = line.get("kind", "line")
            styles = {"line": ("-", ""), "points": ("", "o"), "dashed": ("--", "")}
            if kind not in styles:
                raise ValueError("unsupported plot series kind")
            ls, mark = styles[kind]
            ax.plot(x, y, color=palette[j % len(palette)], label=line["label"],
                    ls=ls, marker=mark, linewidth=1.3, markersize=3)
        ax.set(xlabel=xlabel, ylabel=ylabel, xscale="log" if xlog else "linear",
               yscale="log" if ylog else "linear")
        if any(s["label"] for s in (*series, *bands)):
            ax.legend(frameon=False, loc="best")
        for path, fmt in zip(paths, formats):
            metadata = {"Creator": "ElectroChem Lab"}
            if fmt == "svg":
                metadata["Date"] = None
            if fmt == "pdf":
                metadata.update(CreationDate=None, ModDate=None)
            with path.open("xb") as stream:
                fig.savefig(stream, format=fmt, dpi=style.dpi, metadata=metadata)
    return {"style": asdict(style), "palette": list(palette), "xlabel": xlabel, "ylabel": ylabel,
            "xlog": xlog, "ylog": ylog, "formats": list(formats), "matplotlib": mpl.__version__,
            "series": [{"label": s["label"], "kind": s.get("kind", "line")} for s in series],
            "bands": [b["label"] for b in bands]}

def calibration_plots(directory, x, y, fit, *, xlabel, ylabel, grid, new_weight=None,
                      style=PlotStyle(), formats=("svg", "pdf", "png")):
    """Export calibration and residual figures on the fitted x scale.

    The caller must supply a sorted in-domain grid; use an already-transformed
    log10(c/c0) coordinate and label (never both this and a logarithmic axis).
    Intervals are shown only if predict() supplies them for every grid point.
    """
    from .quant import predict
    x, y, grid = tuple(x), tuple(y), tuple(grid)
    if not x or len(x) != len(y) or len(fit["residuals"]) != len(y) or len(grid) < 2:
        raise ValueError("calibration and residual rows or grid length do not match")
    if any(a >= b for a, b in zip(grid, grid[1:])) or grid[0] < min(x) or grid[-1] > max(x):
        raise ValueError("calibration grid must be ascending and in domain")
    rows = [predict(fit, p, new_weight=new_weight) for p in grid]
    bands = []
    for key, label in (("prediction_interval", "Pointwise prediction interval"),
                       ("mean_ci", "Pointwise mean confidence interval")):
        if all(row[key] is not None for row in rows):
            low, high = zip(*(row[key] for row in rows))
            bands.append({"x": grid, "low": low, "high": high, "label": label})
    directory = Path(directory)
    common = {"xlabel": xlabel, "style": style, "formats": formats}
    curve = export_plot(directory / "calibration", ylabel=ylabel, bands=bands, series=(
        {"x": x, "y": y, "label": "Input responses", "kind": "points"},
        {"x": grid, "y": [r["mean"] for r in rows], "label": "Fitted response"},
    ), **common)
    resid = export_plot(directory / "residuals", ylabel=f"Observed minus fitted: {ylabel}", series=(
        {"x": x, "y": fit["residuals"], "label": "Residual", "kind": "points"},
        {"x": (min(x), max(x)), "y": (0, 0), "label": "", "kind": "dashed"},
    ), **common)
    return {"calibration": curve, "residuals": resid}


def kinetics_plot(stem, t_s, y, fits, *, unit, style=PlotStyle(), formats=("svg", "pdf", "png")):
    """Show observations with converged fitted curves only on measured time grid."""
    from .kinetics import predict
    t_s, y = tuple(t_s), tuple(y)
    curves = [{"x": t_s, "y": y, "label": "Observed"}]
    for fit in fits:
        if not fit["ok"] or not fit["identifiable"]:
            continue
        curves.append({"x": t_s, "y": predict(fit, t_s), "label": str(fit["model"]), "kind": "dashed"})
    return export_plot(stem, xlabel="Time (s)", ylabel=f"Response ({unit})",
                       series=curves, style=style, formats=formats)
