"""International within-country equity cross-section — does any classic factor survive abroad?

The death map so far is US (mega-cap + SP500 PIT) and CN (A-share zz1000): static cross-sectional
factors are dead in both. But factor premia genuinely vary by country (momentum is famously weak
in Japan, value strong in some markets), so "US/CN cross-section is dead" does NOT prove the same
abroad. This runs the two most-studied factors — 12-1 momentum and low-volatility — cross-
sectionally WITHIN each of several non-US markets, on the fornax global .npz matrices.

CAVEAT (qs-5kkj): those matrices are severely survivor-biased — the ticker list is the vendor's
currently-listed snapshot back-filled through history. The measurement behind that (no delisting
anywhere in 64 years, 6 distinct last-observation years all >= 2021) was run on the `us` dir ONLY;
the non-US dirs this file actually uses come off the same vendor pipeline, so assume the same
until someone measures them — an unmeasured market is not a clean one. The bias inflates results,
so a REJECT here is if anything understated and stands; any PASS would NOT be admissible without
re-running on a delisting-inclusive universe.

The n_trials count is deliberately the FULL sweep (2 factors x N countries), because searching many
countries for a survivor IS multiple testing — the deflated-Sharpe gate must charge for the search,
or "it worked in Korea" is just the luckiest of eight draws.

    # data lives on fornax:
    scripts/fornax 'python research/intl_cross_section_e2e.py'
"""

from __future__ import annotations

import os
import tempfile
import warnings
from pathlib import Path

import pandas as pd

from quant.alpha.cross_section import monthly_long
from quant.data.sources.npz_matrix_src import NpzMatrixSource
from quant.experiment.harness import run_experiment

DATASET = Path(os.environ.get("DATASET", str(Path.home() / "dataset"))) / "stock_data"
COUNTRIES = ["uk", "de", "hk", "kr"]  # large non-US developed / semi-developed markets
TOP_N = 1000  # most-liquid names per country
MIN_DAYS = 750  # ~3y of history to be included
FORM, GAP, VOL = 252, 21, 63  # 12-1 momentum; 3M vol window
FRAC = 0.2  # quintile legs
FEE_BPS = 10.0  # international developed single-stock, per side (wider than US)


def _ls(score: pd.DataFrame) -> pd.DataFrame:
    """Dollar-neutral L/S from a cross-sectional score (developed markets allow shorting)."""
    return (monthly_long(score, frac=FRAC) - monthly_long(score, frac=FRAC, ascending=True)) / 2.0


def momentum(close: pd.DataFrame) -> pd.DataFrame:
    return _ls(close.shift(GAP) / close.shift(FORM) - 1.0)


def low_vol(close: pd.DataFrame) -> pd.DataFrame:
    # long low-volatility names: score = -trailing vol so the smallest-vol names rank highest
    vol = close.pct_change(fill_method=None).rolling(VOL).std()
    return _ls(-vol)


def main() -> None:
    warnings.filterwarnings("ignore")
    panels: dict[str, pd.DataFrame] = {}
    for c in COUNTRIES:
        root = DATASET / c
        if not root.is_dir():
            print(f"[skip] {c}: no data at {root}")
            continue
        panel = NpzMatrixSource(root, market_full=f"{c}.stock").close_panel(
            top_n=TOP_N, min_days=MIN_DAYS
        )
        if not panel.empty:
            panels[c] = panel

    factors = {"momentum 12-1": momentum, "low_vol 3M": low_vol}
    n_trials = len(factors) * len(panels)  # the full cross-country search is the trial count

    hdr = (
        f"{'country':>8} {'names':>6} {'factor':16} {'OOS Sharpe':>11} {'verdict':>9} {'DSR P':>7}"
    )
    print(hdr)
    print("-" * len(hdr))
    with tempfile.TemporaryDirectory() as d:
        for c, close in panels.items():
            for fname, fn in factors.items():
                res = run_experiment(
                    lambda b, _fn=fn: _fn(b["close"]).reindex(b["close"].index),
                    {"close": close},
                    family=f"intl_{c}_{fname.split()[0]}",
                    lookback=FORM,
                    holding=GAP,
                    n_trials=n_trials,
                    ledger_root=Path(d),
                    fee_bps=FEE_BPS,
                    use_ledger_trials=False,
                    exp_id=f"intl_{c}_{fname.split()[0]}",
                )
                dsr = next(
                    (
                        g.detail.get("prob", float("nan"))
                        for g in res.gates
                        if g.name == "deflated_sharpe"
                    ),
                    float("nan"),
                )
                print(
                    f"{c:>8} {close.shape[1]:>6} {fname:16} {res.sharpe:>+11.2f} "
                    f"{res.verdict:>9} {dsr:>7.2f}"
                )
        print()

    print(
        f"n_trials={n_trials} (2 factors x {len(panels)} countries) — the DSR gate is charged for "
        "the whole cross-country search, so a lone survivor must beat that bar, not just 252 days "
        "of luck. A clean sweep of REJECTs extends the death map to non-US developed equities; a "
        "survivor is a genuinely new lead worth a forward-OOS confirm."
    )


if __name__ == "__main__":
    main()
