"""Display-only previews. Source arrays and their sampling order are never changed."""
from __future__ import annotations

from bisect import bisect_left, bisect_right
from itertools import pairwise
from math import nan

_TARGET = 2500


def _indices(y, start, stop, target):
    """Retain local extrema and both sides of every gap, even across bins."""
    n = stop - start
    if n <= target:
        return range(start, stop)
    bins = max(1, target // 4)
    step = (n + bins - 1) // bins
    ids = {start, stop - 1}
    for lo in range(start, stop, step):
        hi = min(stop, lo + step)
        active = [i for i in range(lo, hi) if y[i] is not None]
        if active:
            ids.update((active[0], active[-1], min(active, key=y.__getitem__),
                        max(active, key=y.__getitem__)))
        for i in range(max(start + 1, lo), hi):
            if (y[i] is None) != (y[i-1] is None):
                ids.update((i-1, i))
    return sorted(ids)


def preview_series(lines, target=_TARGET):
    out, reduced = [], False
    for line in lines:
        x, y = line["x"], line["y"]
        n = len(x)
        # Only ordered axes can be cropped by bisection. Don't sort sweeps,
        # interpolate missing coordinates, or join separate branches of a CV.
        if (n <= target or len(y) != n or line.get("kind") != "line"
                or line.get("marker") not in ("", None, "none", "无")
                or not all(a is not None and b is not None and a <= b for a, b in pairwise(x))):
            out.append(line)
            continue
        seq = _indices(y, 0, n, target)
        if len(seq) == n:
            out.append(line)
        else:
            out.append(dict(line, x=[x[i] for i in seq], y=[y[i] for i in seq]))
            reduced = True
    return out, reduced


def _window(x, y, left, right, target):
    """Keep every visible sample up to target, plus one neighbor per edge.

    Neighbors preserve lines crossing the frame and never skip a missing point.
    The budget is soft: preserving an actual break takes priority.
    """
    lo, hi = bisect_left(x, left), bisect_right(x, right)
    ids = list(_indices(y, lo, hi, target))
    if lo:
        ids.insert(0, lo - 1)
    if hi < len(x):
        ids.append(hi)
    return [x[i] for i in ids], [nan if y[i] is None else y[i] for i in ids]


class _ViewRefresh:
    def __init__(self, ax, entries, target):
        self.entries, self.target = entries, target
        self.callbacks = ax.callbacks
        self._refresh(ax)  # Resolve initial autoscale or an explicit style range first.
        self.cid = self.callbacks.connect("xlim_changed", self._refresh)

    def _refresh(self, ax):
        # Wheel, toolbar and manual limits share this path. No draw, relim or
        # set_xlim here: navigation owns the limits and the subsequent draw.
        left, right = sorted(ax.get_xlim())
        for artist, x, y, overview in self.entries:
            data = (overview if left <= x[0] and right >= x[-1]
                    else _window(x, y, left, right, self.target))
            artist.set_data(*data)
            artist.get_path().should_simplify = False

    def disconnect(self):
        self.callbacks.disconnect(self.cid)
        self.entries.clear()


def bind_view(ax, lines, target=_TARGET):
    """Bind immediately after exporter.draw, before adding cursor/selection lines.

    The GUI keeps this handle alive and disconnects it before clearing the axes.
    Match only ordinary line artists; scatter and bar plots do not add lines.
    """
    visible = [s for s in lines if s.get("visible", True)]
    plotted = [s for s in visible if s.get("kind") not in ("scatter", "points", "bar", "bars")]
    entries = []
    if len(ax.lines) == len(plotted):
        for artist, line in zip(ax.lines, plotted):
            if line.get("kind") == "line" and len(artist.get_xdata()) < len(line["x"]):
                entries.append((artist, line["x"], line["y"], artist.get_data()))
    return _ViewRefresh(ax, entries, target)
