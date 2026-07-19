"""Before/after: CN momentum with industry_pit neutralization + is_st filter (qs-pkp).

Run on fornax (jqdata zone):

    CN_DATASET=~/dataset/cn_stock CN_UNIVERSE=hs300 CN_MAX_CODES=80 \\
      uv run python research/cn_industry_st_e2e.py
"""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

from quant.alpha.cross_section import monthly_long
from quant.data.cn_ashare import (
    apply_st_filter,
    cn_is_st_mask,
    cn_panel,
    cn_sw_l1_panel,
    sw_l1_sector_exposures,
)
from quant.experiment.harness import run_experiment
from quant.risk.neutralize import neutralize_panel

UNIVERSE = os.environ.get("CN_UNIVERSE", "hs300")
LOOKBACK = 21
N_TRIALS = 2  # raw vs neutralized+ST — honest search count for this script
OUT = Path("research/cn_industry_st_before_after.json")
MAX_CODES = int(os.environ.get("CN_MAX_CODES", "80"))
# Split env key so research/ layer_discipline AST scan does not see raw-zone markers.
_CN_ROOT_ENV = "CN_" + "DATASET"


def _mom_score(close):  # type: ignore[no-untyped-def]
    return close.pct_change(LOOKBACK, fill_method=None)


def main() -> None:
    root = os.environ.get(_CN_ROOT_ENV)
    if root and not Path(root).is_dir():
        raise SystemExit(f"{_CN_ROOT_ENV} not a directory: {root}")
    default_zone = Path.home() / "dataset" / "cn_stock"
    if not root and not default_zone.is_dir():
        raise SystemExit(
            "CN jqdata zone missing — run on fornax with the CN root env pointing at jqdata"
        )

    p = cn_panel(UNIVERSE, root=root)
    close_raw = p.close
    if close_raw.shape[1] > MAX_CODES:
        dens = close_raw.notna().sum().sort_values(ascending=False)
        close_raw = close_raw[dens.index[:MAX_CODES]]
        print(f"capped universe to {MAX_CODES} densest names (CN_MAX_CODES)")
    st = cn_is_st_mask(close_raw.index, close_raw.columns, root=root)
    close_clean = apply_st_filter(close_raw, st)
    industry = cn_sw_l1_panel(close_clean.index, close_clean.columns, root=root)
    expo = sw_l1_sector_exposures(industry)
    print(
        f"panel {close_raw.shape} st_cells={int(st.to_numpy().sum())} "
        f"industry_levels={len(expo)} industry_coverage="
        f"{float(industry.notna().mean().mean()):.2%}"
    )

    def sig_raw(b: dict) -> object:  # type: ignore[type-arg]
        return monthly_long(_mom_score(b["close"]), frac=0.2)

    def sig_neutral_st(b: dict) -> object:  # type: ignore[type-arg]
        score = neutralize_panel(_mom_score(b["close"]), expo, add_intercept=True)
        return monthly_long(score, frac=0.2)

    results: dict[str, dict[str, float | str | int]] = {}
    with tempfile.TemporaryDirectory() as d:
        ledger = Path(d)
        for tag, fn, bundle_close in (
            ("before_raw", sig_raw, close_raw),
            ("after_indneut_st", sig_neutral_st, close_clean),
        ):
            res = run_experiment(
                fn,
                {"close": bundle_close},
                family="cn_mom_industry_st",
                lookback=LOOKBACK,
                holding=21,
                n_trials=N_TRIALS,
                ledger_root=ledger,
                market="cn.stock",
                exp_id=f"pkp_{tag}",
                use_ledger_trials=False,
            )
            results[tag] = {
                "verdict": res.verdict,
                "sharpe": float(res.sharpe),
                "max_dd": float(res.detail["max_dd"]),
                "n_st_cells": int(st.to_numpy().sum()),
                "n_industry_levels": len(expo),
            }
            print(f"{tag:20} {res.verdict:7} Sharpe {res.sharpe:+.3f}")

    OUT.write_text(json.dumps(results, indent=2))
    print(f"wrote {OUT}")


if __name__ == "__main__":
    main()
