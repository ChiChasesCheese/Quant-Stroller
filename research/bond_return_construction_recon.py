"""Validate the yield -> bond-return construction BEFORE any signal touches it (qs-sq7x).

    uv run python research/bond_return_construction_recon.py     # needs a populated bars cache
                                                                 # + GBOND yields (see below)

The model under test, for a constant-maturity bond quoted as a yield ``y`` (in percent):

    r_t = y_{t-1}/(100*252)  -  D * (y_t - y_{t-1})/100      (total return)

``D`` is the modified duration. GBOND stores yields, not prices, so **every** bond study in this
repo has to go through some version of this transform — which makes it the single most dangerous
line in a bond carry study, and therefore the one to validate first and alone. If the constructed
long-Treasury return does not track TLT's ACTUAL total return (adjusted close, distributions
included) over their overlap, nothing built on it means anything.

Pre-declared acceptance (fixed before running): ``corr >= 0.95`` full-sample AND
``0.9 <= vol_ratio <= 1.1``.

RESULT — NOT VALIDATED (2026-07-29). Best fit ``D = 16.0`` gives **corr 0.9232**, vol_ratio 0.955,
annualized mean difference -0.58%. Two candidate explanations were tested and BOTH rejected:

* **timestamp misalignment** — no: shifting the constructed series by +/-1 day collapses corr to
  ~0.00, so the alignment at shift 0 is already correct (this repo has a history of vendor
  timestamp bugs, so it was the first suspect);
* **convexity** (the linear duration term dropping the second-order effect) — no, and in fact the
  opposite: corr is **0.9499 on the largest 10% of yield moves** and only **0.6913 on the smallest
  50%**. Convexity error grows with move size, so it cannot be the cause.

The consistent explanation is the benchmark, not the model: TLT is a *basket* of 20+ year bonds
with drifting composition and duration, not a single constant-maturity 30Y point. On big rate days
duration dominates and the two agree; on quiet days the basket/ETF idiosyncratic noise is most of
a small number.

Reading it honestly: the transform is duration-correct and adequate to measure whether a duration
premium EXISTS, but the reconciliation shows it is **not a tradable-P&L proxy**. A carry study
built on it can therefore only ever produce the same shape of answer the 53-year trend study did
("the premium is real") and never "we can harvest it" — which is worth knowing BEFORE spending the
trials, not after. The gate was pre-declared and it is not being lowered to let the study proceed.

Yields come from the fornax raw zone (``GBOND``); this script reads a small local CSV export so
the reconciliation can be re-run off-host:

    scripts/fornax 'PYTHONPATH=src python -c "from quant.data.raw import raw_bars; import pandas as pd; \
      pd.DataFrame({c: raw_bars(\'GBOND\', c).set_index(\'ts\')[\'close\'] for c in (\'US30Y\',\'US10Y\',\'US3M\')}) \
      .sort_index().to_csv(\'/tmp/us_yields.csv\')"'
    rsync chi-chenheng:/tmp/us_yields.csv research/data_cache/
"""

import os
from pathlib import Path

import pandas as pd

from quant.data.provision import baseline_close_panel

YIELDS_CSV = Path(os.environ.get("US_YIELDS_CSV", "research/data_cache/us_yields.csv"))
if not YIELDS_CSV.exists():
    raise SystemExit(f"{YIELDS_CSV} missing — export it from fornax (see module docstring)")
y = pd.read_csv(YIELDS_CSV, index_col=0, parse_dates=True)
y.index = pd.to_datetime(y.index, utc=True)

panel = baseline_close_panel(provision=False)
tlt = panel["TLT"].dropna()
tlt.index = pd.to_datetime(tlt.index, utc=True)
tlt_ret = tlt.pct_change(fill_method=None).dropna()


def constructed(yield_series: pd.Series, duration: float) -> pd.Series:
    ys = yield_series.dropna()
    carry = ys.shift(1) / (100.0 * 252.0)
    dur = -duration * ys.diff() / 100.0
    return (carry + dur).dropna()


print(f"{'D':>6s} {'corr':>7s} {'ann_diff':>9s} {'vol_ratio':>10s} {'n':>6s}")
best = None
for D in (14.0, 15.0, 16.0, 17.0, 17.5, 18.0, 19.0):
    c = constructed(y["US30Y"], D)
    j = pd.concat({"c": c, "t": tlt_ret}, axis=1, join="inner").dropna()
    corr = float(j["c"].corr(j["t"]))
    ann_diff = float((j["c"].mean() - j["t"].mean()) * 252)
    vr = float(j["c"].std() / j["t"].std())
    print(f"{D:6.1f} {corr:7.4f} {ann_diff:+9.4f} {vr:10.3f} {len(j):6d}")
    if best is None or corr > best[1]:
        best = (D, corr, ann_diff, vr)
print(
    f"\nbest D={best[0]:.1f}  corr={best[1]:.4f}  ann_diff={best[2]:+.4f}  vol_ratio={best[3]:.3f}"
)
print("\nVERDICT: construction is usable iff corr >= 0.95 and 0.9 <= vol_ratio <= 1.1")
ok = best[1] >= 0.95 and 0.9 <= best[3] <= 1.1
print("  ->", "VALIDATED" if ok else "NOT VALIDATED — do not build a carry study on this")
