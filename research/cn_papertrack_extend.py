"""cn_papertrack_extend — thaw the CN clock: jqdata skeleton + AkShare increment -> paper-track.

The jqdata parquet is frozen at 2026-06-26, so the CN market-neutral guidance-PEAD sleeve's
out-of-sample clock cannot tick. This script (idempotent, cron-friendly) reads the SPLICED CN seam
(:func:`quant.data.cn_ashare.cn_spliced_close_panel` / :func:`cn_spliced_guidance` — the one place
the two vendors are chained), recomputes the causal monthly market-neutral weights, and replays the
book through the real ``LiveEngine`` path, extending the paper track's END to the latest AkShare day.

The two CN vendors are invisible here on purpose — this script does no ``concat`` and never opens a
raw file; the seam lives in the data layer (enforced by tests/test_layer_discipline.py). Runs on
fornax (where the jqdata archive lives; cloud routines cannot reach it):

    scripts/fornax 'python research/cn_papertrack_extend.py --max-codes 120'

Writes the three-piece track set under research/paper_track/cn_pead_neutral/ (committable) and a
forward-accumulated spliced-close parquet under $QUANT_CN_EXT_DIR (gitignored, fornax-local).
"""

from __future__ import annotations

import argparse
import os
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd

from quant.data.cn_ashare import (
    cn_jqdata_freeze,
    cn_spliced_close_panel,
    cn_spliced_guidance,
)
from quant.execution.protections import default_live_protections
from quant.papertrack.cn_pead import cn_pead_neutral_book, pead_neutral_weights
from quant.papertrack.track import run_track

EXT_DIR = Path(
    os.environ.get("QUANT_CN_EXT_DIR", str(Path.home() / "workspace/zc/quant_cnext/store"))
)


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description="thaw the CN paper-track clock via the spliced seam")
    p.add_argument("--universe", default="hs300+zz500")
    p.add_argument(
        "--max-codes", type=int, default=0, help="cap universe (0 = all) for a quick run"
    )
    p.add_argument("--frac", type=float, default=0.2, help="top fraction of surprises held long")
    p.add_argument("--out-root", default="research/paper_track")
    args = p.parse_args(argv)

    today = datetime.now(UTC)
    freeze = cn_jqdata_freeze()
    print(f"jqdata freeze: {freeze.date()}  thaw target: {today.date()}")

    close = cn_spliced_close_panel(args.universe, end=today, limit=args.max_codes or None)
    n_oos = int((close.index > freeze).sum())
    print(
        f"spliced close panel: {close.shape}  {close.index.min().date()} -> "
        f"{close.index.max().date()}  (+{n_oos} OOS trading days past the freeze)"
    )

    # synthetic equal-weight INDEX = the IF/IC hedge leg (a shortable market)
    ew_ret = close.pct_change(fill_method=None).mean(axis=1).fillna(0.0)
    close_h = close.copy()
    close_h["INDEX"] = 100.0 * (1 + ew_ret).cumprod()

    guidance = cn_spliced_guidance(freeze=freeze)
    freeze_naive = pd.Timestamp(freeze.date())  # guidance pub_date is tz-naive (splice_guidance)
    n_fresh = int((guidance["pub_date"] > freeze_naive).sum())
    print(f"spliced guidance: {len(guidance)} rows ({n_fresh} announced after the freeze)")

    weights = pead_neutral_weights(close_h, guidance, frac=args.frac, index_col="INDEX")

    EXT_DIR.mkdir(parents=True, exist_ok=True)
    close_h.to_parquet(EXT_DIR / "cn_pead_neutral_close.parquet")  # forward-accumulated, gitignored

    book = cn_pead_neutral_book(weights, universe=tuple(close_h.columns))
    # qs-jl1: production entrypoint (no separate flow wrapper) — same protection
    # default daily_flow's book path now injects.
    res = run_track(
        book,
        panel={"close": close_h},
        out_root=Path(args.out_root),
        manager=default_live_protections(),
    )
    m = res.metrics
    last_ts = res.equity.index[-1][0]
    print(
        f"\ncn_pead_neutral paper-track extended -> END {last_ts.date()} "
        f"(+{n_oos} OOS days past the {freeze.date()} freeze)\n"
        f"  Sharpe {m.sharpe:.2f}  CAGR {m.cagr:+.2%}  MaxDD {m.max_drawdown:.2%}  "
        f"final ${res.equity.iloc[-1]:,.0f}\n"
        f"  reconcile (live vs paper twin): {res.reconcile.summary()}\n"
        f"  three-piece set -> {res.out_dir}"
    )


if __name__ == "__main__":
    main()
