# ruff: noqa
"""Generate the docs-section SVG charts from results/audit_report.json.

Hand-written SVG (no plotting dep): thin marks, rounded data-ends, 2px gaps,
direct labels, recessive axes, a 50%/0 reference line, validated categorical
palette (blue=tradeable-real, red=synthetic-artifact, amber=high-conf-fragile).
Theme-neutral (transparent surface, mid-gray ink) so it reads in the mkdocs
light and dark themes. Outputs to docs/deep/assets/forex/.

Run:  python make_charts.py
"""

import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
REPORT = os.path.join(HERE, "results", "audit_report.json")
OUT = os.path.abspath(os.path.join(HERE, "..", "..", "docs", "deep", "assets", "forex"))

BLUE, RED, AMBER = "#2a78d6", "#d13b3b", "#c98500"
INK = "#7a7a75"  # mid-gray: legible on both light and dark surfaces
GRID = "#8a8a8a55"
W, H = 660, 340
ML, MR, MT, MB = 58, 20, 34, 52


def _esc(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _txt(x, y, s, size=12, anchor="middle", fill=INK, weight="normal") -> str:
    return (
        f'<text x="{x:.1f}" y="{y:.1f}" font-size="{size}" text-anchor="{anchor}" '
        f'fill="{fill}" font-weight="{weight}" '
        f'font-family="-apple-system,Segoe UI,Roboto,sans-serif">{_esc(s)}</text>'
    )


def _frame(inner: str, caption: str) -> str:
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" '
        f'role="img" aria-label="{_esc(caption)}" style="max-width:100%;height:auto">'
        f"{inner}</svg>\n"
    )


def bar_chart(bars, *, ymax, caption, ref=None, ref_label="", fname):
    """bars: list of (label, value, color, value_label)."""
    plot_w = W - ML - MR
    plot_h = H - MT - MB
    n = len(bars)
    gap = 8
    bw = (plot_w - gap * (n - 1)) / n
    y0 = MT + plot_h  # baseline
    s = []
    # y gridlines (0, ymax/2, ymax)
    for frac in (0.0, 0.5, 1.0):
        gy = y0 - frac * plot_h
        s.append(
            f'<line x1="{ML}" y1="{gy:.1f}" x2="{W - MR}" y2="{gy:.1f}" stroke="{GRID}" stroke-width="1"/>'
        )
        s.append(_txt(ML - 8, gy + 4, f"{frac * ymax:.0f}", 11, "end"))
    if ref is not None:
        ry = y0 - (ref / ymax) * plot_h
        s.append(
            f'<line x1="{ML}" y1="{ry:.1f}" x2="{W - MR}" y2="{ry:.1f}" stroke="{INK}" stroke-width="1.5" stroke-dasharray="5 4"/>'
        )
        s.append(_txt(W - MR, ry - 5, ref_label, 11, "end", INK))
    for i, (label, val, color, vlab) in enumerate(bars):
        x = ML + i * (bw + gap)
        bh = max(0.0, (val / ymax) * plot_h)
        by = y0 - bh
        if bh > 0:
            s.append(
                f'<rect x="{x:.1f}" y="{by:.1f}" width="{bw:.1f}" height="{bh:.1f}" rx="3" fill="{color}"/>'
            )
        s.append(
            _txt(x + bw / 2, (by - 6) if bh > 14 else (y0 - 6), vlab, 11, "middle", color, "bold")
        )
        s.append(_txt(x + bw / 2, y0 + 16, label, 11, "middle"))
    return _frame("".join(s), caption)


def line_chart(series, xlabels, *, ymax, caption, ref=None, ref_label="", fname, point_labels=None):
    """series: list of (name, [values], color, dashed)."""
    plot_w = W - ML - MR
    plot_h = H - MT - MB
    y0 = MT + plot_h
    n = len(xlabels)
    xs = [ML + (plot_w * (i / (n - 1))) for i in range(n)]
    s = []
    for frac in (0.0, 0.5, 1.0):
        gy = y0 - frac * plot_h
        s.append(
            f'<line x1="{ML}" y1="{gy:.1f}" x2="{W - MR}" y2="{gy:.1f}" stroke="{GRID}" stroke-width="1"/>'
        )
        s.append(_txt(ML - 8, gy + 4, f"{frac * ymax:.0f}", 11, "end"))
    for i, xl in enumerate(xlabels):
        s.append(_txt(xs[i], y0 + 16, xl, 11, "middle"))
    if ref is not None:
        ry = y0 - (ref / ymax) * plot_h
        s.append(
            f'<line x1="{ML}" y1="{ry:.1f}" x2="{W - MR}" y2="{ry:.1f}" stroke="{INK}" stroke-width="1.5" stroke-dasharray="5 4"/>'
        )
        s.append(_txt(W - MR, ry - 5, ref_label, 11, "end", INK))
    for name, vals, color, dashed in series:
        pts = " ".join(f"{xs[i]:.1f},{(y0 - (v / ymax) * plot_h):.1f}" for i, v in enumerate(vals))
        dash = 'stroke-dasharray="6 4" ' if dashed else ""
        s.append(f'<polyline points="{pts}" fill="none" stroke="{color}" stroke-width="2" {dash}/>')
        for i, v in enumerate(vals):
            cy = y0 - (v / ymax) * plot_h
            s.append(
                f'<circle cx="{xs[i]:.1f}" cy="{cy:.1f}" r="4" fill="{color}" stroke="#ffffff" stroke-width="1.5" stroke-opacity="0.6"/>'
            )
    # legend (>=2 series)
    if len(series) >= 2:
        lx = ML + 4
        for name, _, color, dashed in series:
            ldash = ' stroke-dasharray="6 4"' if dashed else ""
            s.append(
                f'<line x1="{lx}" y1="{MT + 6}" x2="{lx + 20}" y2="{MT + 6}" stroke="{color}" stroke-width="2"{ldash}/>'
            )
            s.append(_txt(lx + 26, MT + 10, name, 11, "start"))
            lx += 26 + 8 * len(name) + 24
    # point labels (e.g. n signals) on the last/primary series
    if point_labels:
        prim = series[0][1]
        for i, lab in enumerate(point_labels):
            cy = y0 - (prim[i] / ymax) * plot_h
            s.append(_txt(xs[i], cy - 10, lab, 10, "middle", INK))
    return _frame("".join(s), caption)


def diverging_bars(bars, *, ymin, ymax, caption, fname):
    """bars around a zero line: list of (label, value, color, vlab)."""
    plot_w = W - ML - MR
    plot_h = H - MT - MB
    n = len(bars)
    gap = 24
    bw = (plot_w - gap * (n - 1)) / n
    span = ymax - ymin
    zero_y = MT + (ymax / span) * plot_h
    s = [
        f'<line x1="{ML}" y1="{zero_y:.1f}" x2="{W - MR}" y2="{zero_y:.1f}" stroke="{INK}" stroke-width="1.5"/>'
    ]
    s.append(_txt(ML - 8, zero_y + 4, "0", 11, "end"))
    for i, (label, val, color, vlab) in enumerate(bars):
        x = ML + i * (bw + gap)
        bh = (abs(val) / span) * plot_h
        by = zero_y if val < 0 else zero_y - bh
        s.append(
            f'<rect x="{x:.1f}" y="{by:.1f}" width="{bw:.1f}" height="{bh:.1f}" rx="3" fill="{color}"/>'
        )
        lab_y = by + bh + 16 if val < 0 else by - 6
        s.append(_txt(x + bw / 2, lab_y, vlab, 12, "middle", color, "bold"))
        s.append(_txt(x + bw / 2, MT + plot_h + 30, label, 11, "middle"))
    return _frame("".join(s), caption)


def main() -> None:
    os.makedirs(OUT, exist_ok=True)
    r = json.load(open(REPORT))
    direct = r["C_direct_majors_per_pair"]["direct"]
    inv = r["C_direct_majors_per_pair"]["synthetic_inverse"]

    # 1) hit-rate: real majors (~50, blue) vs the two synthetic extremes (red)
    bars = [(k, v["hit_pct"], BLUE, f"{v['hit_pct']:.0f}") for k, v in direct.items()]
    bars += [
        ("USDEUR*", inv["USDEUR"]["hit_pct"], RED, f"{inv['USDEUR']['hit_pct']:.0f}"),
        ("JPYUSD*", inv["JPYUSD"]["hit_pct"], RED, f"{inv['JPYUSD']['hit_pct']:.0f}"),
    ]
    open(os.path.join(OUT, "hit-by-pair.svg"), "w").write(
        bar_chart(
            bars,
            ymax=100,
            ref=50,
            ref_label="50% = coin flip",
            caption="Direction hit-rate by pair: real majors hug 50%, synthetic inverses are extreme",
            fname="hit-by-pair.svg",
        )
    )

    # 2) confidence sweep: clean vs their-data hit-rate by threshold
    sweep = [x for x in r["D_confidence_sweep_direct_majors"]["sweep"] if "hit_clean_pct" in x]
    xl = [f"{x['thresh']:.2f}" for x in sweep]
    clean = [x["hit_clean_pct"] for x in sweep]
    their = [x["hit_their_pct"] for x in sweep]
    nlab = [f"n={x['n']}" for x in sweep]
    open(os.path.join(OUT, "confidence-sweep.svg"), "w").write(
        line_chart(
            [
                ("on independent clean data", clean, AMBER, False),
                ("on their own data", their, INK, True),
            ],
            xl,
            ymax=100,
            ref=50,
            ref_label="coin flip",
            caption="High-confidence hit-rate vs threshold, verified on independent clean data",
            fname="confidence-sweep.svg",
            point_labels=nlab,
        )
    )

    # 3) signals by year (clustering)
    py = r["E_highconf_stability_on_clean"]["per_year"]
    years = ["2021", "2022", "2023", "2024", "2025", "2026"]
    ybars = []
    for y in years:
        d = py.get(y)
        if d:
            ybars.append((y, d["n"], AMBER, f"{d['n']} · {d['hit_clean_pct']:.0f}%"))
        else:
            ybars.append((y, 0, AMBER, "0"))
    open(os.path.join(OUT, "signals-by-year.svg"), "w").write(
        bar_chart(
            ybars,
            ymax=45,
            caption="High-confidence signals per year: 79 of 90 in 2021+2026, none in 2023-2024",
            fname="signals-by-year.svg",
        )
    )

    # 4) stale-price signature: lag-1 autocorr (from raw-data diagnostic)
    open(os.path.join(OUT, "stale-price-autocorr.svg"), "w").write(
        diverging_bars(
            [
                ("real G10 majors", -0.026, BLUE, "-0.03"),
                ("synthetic crosses", -0.072, RED, "-0.07"),
            ],
            ymin=-0.10,
            ymax=0.02,
            caption="Daily-return lag-1 autocorrelation: synthetic crosses mean-revert ~3x harder (bid-ask bounce)",
            fname="stale-price-autocorr.svg",
        )
    )
    print("wrote 4 SVGs to", OUT)


if __name__ == "__main__":
    main()
