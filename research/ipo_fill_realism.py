"""Fill realism for the post-IPO cohort — can you actually get in where the backtest says?

Rounds 1 and 2 decide at the **close of event age 2** and are filled at that close (a
market-on-close order). Neither ever touches an opening print — this axis has no day-0 bar
at all — so the exposure is not "buy the IPO pop at the open". But a closing auction in a
stock that has traded for two days is still an optimistic place to assume a fill: the
auction is thin, LULD halts are common in small new listings, and the spread priced by
Corwin-Schultz (~130bp one-way) is an average, not a guarantee of depth at the touch.

This script measures the exposure rather than arguing about it. Four questions, all
answered from the archived bars, none of them requiring a re-run of the gates:

1. **How big is the overnight gap you eat if the auction fill misses?** Distribution of
   ``open(age 3) / close(age 2) - 1``.
2. **How much of the first-month drift is overnight vs intraday?** If the drift is mostly
   overnight, a close-to-close backtest is claiming returns that open-to-open trading
   cannot reach, and vice versa.
3. **Is there enough volume to fill a propshop clip?** At $0.5M over 10 slots a position is
   ~$50k; the standard desk rule of thumb is to stay under ~1-10% of a day's dollar volume.
4. **What does a one-day implementation lag cost?** Entry at age 3's close instead of age
   2's — the conservative version of "we could not get the print we wanted".

    uv run python research/ipo_fill_realism.py
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))

from ipo_first_month_e2e import ENTRY_AGE, EXIT_AGE, SLOTS, load_cohort

from quant.config import PROJECT_ROOT

AUM = 5e5
CLIP = AUM / SLOTS  # dollars per position
PARTICIPATION = (0.01, 0.10)  # desk rule of thumb: 1-10% of a day's dollar volume


def open_panel(root: Path, close: pd.DataFrame) -> pd.DataFrame:
    """The open panel, rescaled onto the SAME cleaned price path as ``close``.

    ``load_cohort`` rebuilds close (and scales high/low with it) after capping single-day
    returns at +-100%, because a halted name printing +400% is not a fill. Reading a RAW
    open against that cleaned close would compare two different price paths: the capped
    move reappears in full as an overnight gap, manufacturing exactly the fake overnight
    alpha this repo has been burned by before. So the open is scaled by the same
    cleaned/raw ratio, per name and per date.
    """
    bars = pd.read_parquet(root / "ipo_bars.parquet")
    raw_open = bars.pivot(index="ts", columns="symbol", values="open")
    raw_close = bars.pivot(index="ts", columns="symbol", values="close")
    raw_open = raw_open.reindex(index=close.index, columns=close.columns)
    raw_close = raw_close.reindex(index=close.index, columns=close.columns)
    ratio = (close / raw_close).replace([np.inf, -np.inf], np.nan)
    return raw_open * ratio


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--root", type=Path, default=PROJECT_ROOT / "data" / "ipo")
    args = ap.parse_args()

    bundle, meta = load_cohort(args.root)
    close, age, volume = bundle["close"], bundle["age"], bundle["volume"]
    opens = open_panel(args.root, close).where(age.notna())
    print(f"cohort {meta['cohort']} names, {meta['dates'][0]} -> {meta['dates'][1]}\n")

    # ---- 1. the gap between the close you assume and the next print you might get ----
    entry_close = close.where(age == float(ENTRY_AGE))
    next_open = opens.where(age == float(ENTRY_AGE + 1))
    gap = (next_open.shift(-1) / entry_close - 1.0).stack().dropna()
    print("== 1. overnight gap, entry close (age 2) -> next open (age 3) ==")
    print(
        f"  n={len(gap)}  mean {gap.mean() * 100:+.2f}%  median {gap.median() * 100:+.2f}%  "
        f"sd {gap.std() * 100:.2f}%"
    )
    for q in (0.05, 0.25, 0.75, 0.95):
        print(f"    p{int(q * 100):02d} {gap.quantile(q) * 100:+7.2f}%")
    print(
        f"  |gap| > 2%: {(gap.abs() > 0.02).mean():.1%} of entries — a MOC fill that misses "
        f"by one session is not a rounding error\n"
    )

    # ---- 2. where does the first-month drift actually happen? ----
    window = (age >= float(ENTRY_AGE)) & (age <= float(EXIT_AGE))
    prev_close = close.shift(1)
    overnight = (opens / prev_close - 1.0).where(window)
    intraday = (close / opens - 1.0).where(window)
    on_mean = float(np.nanmean(overnight.to_numpy()))
    id_mean = float(np.nanmean(intraday.to_numpy()))
    print("== 2. decomposition of the daily cohort return inside the event window ==")
    print(f"  overnight (prev close -> open): {on_mean * 100:+.4f}% per day")
    print(f"  intraday  (open -> close)     : {id_mean * 100:+.4f}% per day")
    print(f"  total                          : {(on_mean + id_mean) * 100:+.4f}% per day")
    share = on_mean / (on_mean + id_mean) if (on_mean + id_mean) else float("nan")
    print(f"  overnight share of the drift   : {share:.0%}\n")

    # ---- 3. can a $50k clip actually be filled? ----
    dollar = (close * volume).where(age == float(ENTRY_AGE)).stack().dropna()
    print(f"== 3. day-2 dollar volume vs a ${CLIP:,.0f} clip (AUM ${AUM:,.0f} / {SLOTS} slots) ==")
    for q in (0.05, 0.25, 0.50, 0.75):
        print(f"    p{int(q * 100):02d} ${dollar.quantile(q):>14,.0f}")
    for part in PARTICIPATION:
        need = CLIP / part
        print(
            f"  entries where the clip exceeds {part:.0%} of the day's volume "
            f"(i.e. ADV < ${need:,.0f}): {(dollar < need).mean():.1%}"
        )
    print()

    # ---- 4. what does a one-day implementation lag cost the cohort? ----
    print("== 4. cohort cumulative return under three entry assumptions ==")
    for label, entry_age, price in (
        ("age-2 close (what rounds 1-2 assume)", ENTRY_AGE, close),
        ("age-3 open  (auction missed, buy next open)", ENTRY_AGE + 1, opens),
        ("age-3 close (full one-day implementation lag)", ENTRY_AGE + 1, close),
    ):
        held = _path_return(close, age, entry_age, price)
        print(f"  {label:46s} {held * 100:+6.2f}%")
    print(
        "\n  A REJECT can only get worse under a stricter fill assumption, so rounds 1-2's\n"
        "  verdict is safe. The reverse is what this table exists to prevent: any future\n"
        "  PASS on this axis must be re-read at the age-3 rows before it is believed."
    )


def _path_return(
    close: pd.DataFrame, age: pd.DataFrame, entry_age: int, entry_price: pd.DataFrame
) -> float:
    """Mean cumulative return from ``entry_price`` at ``entry_age`` to the close at EXIT_AGE."""
    entry = entry_price.where(age == float(entry_age)).stack().dropna()
    exit_ = close.where(age == float(EXIT_AGE)).stack().dropna()
    entry.index = entry.index.droplevel(0)
    exit_.index = exit_.index.droplevel(0)
    common = entry.index.intersection(exit_.index)
    if common.empty:
        return float("nan")
    return float((exit_.loc[common] / entry.loc[common] - 1.0).mean())


if __name__ == "__main__":
    main()
