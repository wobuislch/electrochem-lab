"""Offline audit graphic. All samples, linear axes, no smoothing or resampling."""

from html import escape


def curve_svg(cfg, times, values, metrics):
    unit = metrics["unit"].replace("uA", "µA")
    color = "#08766f" if cfg["project"] == "LIG" else "#2454ab"
    w = metrics["window"]
    a, b = w["window_s"]
    label = ("[" if w["closed"] == "both" else "(") + f"{a:g}, {b:g}] s"
    svg = ['<svg xmlns="http://www.w3.org/2000/svg" width="1120" height="460" viewBox="0 0 1120 460">',
           '<rect width="1120" height="460" fill="#ffffff"/>',
           '<g font-family="Segoe UI, sans-serif" fill="#132940" font-size="14">',
           f'<text x="32" y="38" font-size="22" font-weight="600">{escape(cfg["experiment_id"])}  ·  {cfg["method"]}</text>',
           f'<text x="32" y="64">Raw sign · {len(times)} points · {unit}   /   Reference window {label} · n = {w["n"]} · mean = {w["mean"]:.7g} {unit} · SD = {w["sd"]:.7g} {unit}</text>']

    def panel(xs, ys, left, width, title, shade=False):
        lo, hi = min(ys), max(ys)
        pad = (hi-lo)*.06 or max(abs(lo)*.05, 1e-6)
        lo, hi = lo-pad, hi+pad
        def x(t):
            return left + width*(t-xs[0])/(xs[-1]-xs[0])

        def y(v):
            return 375 - 253*(v-lo)/(hi-lo)

        svg.append(f'<text x="{left}" y="102" font-weight="600">{title} · {unit}</text>')
        if shade:
            x0 = x(max(a, xs[0]))
            svg.append(f'<rect x="{x0:.3f}" y="122" width="{x(b)-x0:.3f}" height="253" fill="#e4f3f5"/>')
        for i in range(5):
            t = xs[0]+(xs[-1]-xs[0])*i/4
            v = lo+(hi-lo)*i/4
            svg.extend([f'<path d="M {left} {y(v):.2f} h {width}" stroke="#dfe6ee"/>',
                        f'<text x="{left-9}" y="{y(v)+5:.2f}" text-anchor="end">{v:.5g}</text>',
                        f'<text x="{x(t):.2f}" y="400" text-anchor="middle">{t:.5g}</text>'])
        svg.append(f'<text x="{left+width/2}" y="434" text-anchor="middle">Time (s)</text>')
        pts = " ".join(f"{x(t):.3f},{y(v):.3f}" for t, v in zip(xs, ys))
        svg.append(f'<polyline fill="none" stroke="{color}" stroke-width="1.35" points="{pts}"/>')

    panel(times, values, 104, 525, "Full trace", True)
    pairs = [(t, v) for t, v in zip(times, values)
             if (a < t or (w["closed"] == "both" and t == a)) and t <= b]
    panel(*zip(*pairs), 752, 325, "Reference window · independent scale")
    return ("\n".join(svg) + "\n</g>\n</svg>\n").encode("utf-8")
