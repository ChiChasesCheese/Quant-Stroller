"""Rebuild the Perceiver's training set from CLEAN data, using THEIR pipeline unmodified.

The point of this file is to change exactly one thing. Their feature recipe, their window
length, their ATR labelling rule, their split logic — all reused verbatim by importing the
functions out of the committed ``provenance/generate_samples.py``. What changes is the input:

* **universe** — 9 canonical G10 majors instead of 934 series, 657 of which are synthetic
  crosses and 9 of which are the same instruments quoted backwards;
* **clock** — every pair cut at one declared UTC hour, instead of the archive's two;
* **construction** — bars built from bid/ask quote ticks, so no vendor snapshot convention
  is inherited;
* **density** — a real trading calendar, instead of a matrix that was dense by fill (the
  original ``forex_merged_data.npz`` is 938x7121 with a NaN share of exactly 0.000, which
  for a pair that starts in 2002 on an axis starting in 1999 can only mean filled).

Their module executes analysis code at import time, so the function definitions are lifted
out by AST and exec'd in isolation — the bytes of every function are theirs, unchanged.

Usage (fornax, zc env)::

    python research/fx_replay/build_clean_dataset.py --out ~/workspace/zc/bscratch/clean_fx.npz
"""

from __future__ import annotations

import argparse
import ast
import sys
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from quant.data.fx import (
    fx_tradeable_universe,
    tradeable_start,
)
from quant.data.tick.histdata import default_root
from quant.data.tick.quotes import resample_quote_bars

PROVENANCE = (
    Path(__file__).resolve().parents[1] / "forex_xch_audit" / "provenance" / "generate_samples.py"
)
CUT_HOUR = 21  # UTC — 17:00 New York, the market-convention FX day roll
WINDOW = 128  # their sampling window
KEEP_LAST = 96  # their model's seq_size
ATR_MULT = 0.35  # their label threshold


def load_their_functions() -> dict[str, Any]:
    """Exec only the ``def`` blocks of their generator — no module-level side effects.

    Reusing their code rather than reimplementing it is the whole point: if the clean-data
    result differs from the original, the difference cannot be attributed to us having
    written a subtly different feature."""
    tree = ast.parse(PROVENANCE.read_text(encoding="utf-8"))
    fns = [n for n in tree.body if isinstance(n, ast.FunctionDef)]
    module = ast.Module(body=fns, type_ignores=[])
    ns: dict[str, Any] = {"np": np, "Optional": Any, "List": list, "Tuple": tuple, "Dict": dict}
    exec(compile(module, str(PROVENANCE), "exec"), ns)
    return ns


def clean_daily_panel(root: Path) -> tuple[np.ndarray, list[str], np.ndarray]:
    """(n_pairs, 4, n_days) OHLC + pair names + day index, one clock, real calendar."""
    frames: dict[str, pd.DataFrame] = {}
    for pair in fx_tradeable_universe("g10_major"):
        m1q = sorted((root / pair / "m1q").glob("*.parquet"))
        m1 = sorted((root / pair / "m1").glob("*.parquet"))
        parts = []
        if m1q:
            parts.append(pd.concat([pd.read_parquet(f) for f in m1q], ignore_index=True))
        if m1:
            bid = pd.concat([pd.read_parquet(f) for f in m1], ignore_index=True)
            for col in ("spread_bps_mean", "spread_bps_median", "spread_bps_p95", "crossed_share"):
                bid[col] = np.nan
            bid["n_quotes"] = 1
            if parts:
                bid = bid[~bid["ts"].isin(set(parts[0]["ts"]))]
            parts.append(bid)
        if not parts:
            continue
        minute = pd.concat(parts, ignore_index=True)
        minute["ts"] = pd.to_datetime(minute["ts"], utc=True)
        minute = minute.sort_values("ts").drop_duplicates("ts")
        minute["ts"] = minute["ts"] - pd.Timedelta(hours=CUT_HOUR)
        day = resample_quote_bars(minute, "1D")
        day = day[day["ts"].dt.dayofweek < 6]
        idx = pd.DatetimeIndex((day["ts"] - pd.Timedelta(days=1)).dt.normalize()).tz_localize(None)
        frame = pd.DataFrame(
            {c: day[c].astype(float).to_numpy() for c in ("open", "high", "low", "close")},
            index=idx,
        )
        frame = frame[frame.index >= tradeable_start(pair).tz_localize(None)]
        frames[pair] = frame[frame.index.dayofweek < 5]
        print(f"  {pair}: {len(frames[pair])} daily bars", flush=True)

    common = None
    for f in frames.values():
        common = f.index if common is None else common.intersection(f.index)
    assert common is not None
    common = common.sort_values()
    pairs = list(frames)
    merged = np.stack(
        [frames[p].loc[common, ["open", "high", "low", "close"]].to_numpy().T for p in pairs]
    ).astype(np.float32)
    print(f"\nmerged {merged.shape} on {len(common)} common days "
          f"{common[0].date()} -> {common[-1].date()}")  # fmt: skip
    return merged, pairs, common.to_numpy()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default="")
    ap.add_argument("--out", default="clean_fx.npz")
    args = ap.parse_args()
    root = Path(args.root) if args.root else default_root()

    theirs = load_their_functions()
    print("their functions:", sorted(k for k in theirs if not k.startswith("_"))[:12])

    merged, pairs, days = clean_daily_panel(root)
    feats = theirs["create_full_features_before_sampling"](merged)
    print(f"features {feats.shape} (OHLC + MACD/signal/hist/RSI/BBwidth/logret)")

    out = theirs["create_qualified_forex_samples"](
        merged=feats,
        pairs=pairs,
        window_size=WINDOW,
        macd_zero_check_len=5,
        sample_time_axis=days,
        verbose=True,
    )
    samples, _pair_idx, pair_names, targets, _start, _tgt_idx, sample_times = out[:7]
    labels = theirs["create_atr_labels"](
        samples, targets, atr_multiplier=ATR_MULT, atr_period=128, verbose=True
    )

    # (N, feat, win) -> (N, win, feat), keep the last 96 steps: their model's input shape.
    x = np.transpose(samples, (0, 2, 1))[:, -KEEP_LAST:, :].astype(np.float32)
    times = pd.to_datetime(pd.Series(sample_times))
    # Temporal split with an embargo of one window, so no test sample's 96-day input
    # overlaps a training sample's label. Proportions follow theirs (~60/20/20).
    q1, q2 = times.quantile(0.60), times.quantile(0.80)
    gap = pd.Timedelta(days=KEEP_LAST + 5)
    train = (times <= q1 - gap).to_numpy()
    val = ((times > q1) & (times <= q2 - gap)).to_numpy()
    test = (times > q2).to_numpy()
    print(
        f"\nsplit: train {train.sum():,} [{times[train].min().date()}..{times[train].max().date()}] "
        f"val {val.sum():,} test {test.sum():,} "
        f"[{times[test].min().date()}..{times[test].max().date()}]"
    )
    assert times[train].max() < times[test].min(), "temporal split violated"

    np.savez_compressed(
        args.out,
        X_train=x[train], y_train=labels[train].astype(np.int32), targets_train=targets[train],
        X_val=x[val], y_val=labels[val].astype(np.int32), targets_val=targets[val],
        X_test=x[test], y_test=labels[test].astype(np.int32), targets_test=targets[test],
        pair_names_train=pair_names[train], pair_names_val=pair_names[val],
        pair_names_test=pair_names[test],
        timestamp_train=times[train].astype(str).to_numpy(),
        timestamp_val=times[val].astype(str).to_numpy(),
        timestamp_test=times[test].astype(str).to_numpy(),
        pairs=np.array(pairs),
    )  # fmt: skip
    for split, mask in (("train", train), ("val", val), ("test", test)):
        lab = labels[mask]
        share = np.bincount(lab, minlength=3) / max(len(lab), 1)
        print(f"  {split}: n={mask.sum():,} label share down/flat/up = "
              f"{share[0]:.3f}/{share[1]:.3f}/{share[2]:.3f} "
              f"(majority-class accuracy = {share.max():.3f})")  # fmt: skip
    print(f"\nwrote {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
