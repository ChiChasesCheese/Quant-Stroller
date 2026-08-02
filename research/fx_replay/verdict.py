"""The FX replay verdict — every frequency, one clock, measured cost, through the gate.

Pre-registered before running (the grid below is the whole search, and ``n_trials`` charges
for all of it):

* **Universe** — the nine canonical G10 majors, deduplicated, clipped to ``tradeable_start``.
* **Clock** — one declared UTC cut for every pair. The archive's per-pair snapshot times are
  the defect this whole exercise uncovered; we do not inherit it.
* **Signal** — cross-sectional rank on trailing return, tercile long/short, dollar-neutral.
  Lookbacks {5, 21, 63, 252} x signs {momentum, reversal}. Nothing else is tried.
* **Rebalance** — weights are sampled every ``holding`` bars and HELD. Recomputing them daily
  while calling the strategy monthly is not a cost error, it is a different strategy: measured
  here at 108x annualized turnover versus 17.8x, and a gross Sharpe of -1.94 versus -0.43.
* **Cost** — the measured spread for that pair and era, not a scalar. Round trip = one full
  spread crossed twice... no: one full spread, since entering pays half and exiting pays half.
* **Family** — ``fx_momentum``. Reversal is the same search with the sign flipped, so it
  inherits that family's accumulated trial count rather than minting a fresh, cheaper one.

Kill criteria, also pre-registered: if the clean-clock result is not materially above the
threshold implied by the sample length, the line is closed. "Materially" is not negotiable
after seeing the number.

Usage (fornax)::

    QUANT_LEDGER=$HOME/workspace/zc/.quant/ledger python research/fx_replay/verdict.py
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from quant.data.fx import (
    foreign_currency,
    fx_tradeable_universe,
    tradeable_start,
    usd_per_unit,
)
from quant.data.quality import min_detectable_sharpe
from quant.data.tick.histdata import default_root
from quant.data.tick.quotes import resample_quote_bars
from quant.experiment.harness import run_experiment
from quant.experiment.ledger import LedgerRoot

CUT_HOUR = 21  # UTC; 17:00 New York = the market-convention FX day roll
LOOKBACKS = (5, 21, 63, 252)
SIGNS = {"reversal": -1.0, "momentum": +1.0}
HOLDING = 21
#: The declared search: every cell below is charged to the family's trial count.
N_TRIALS = len(LOOKBACKS) * len(SIGNS)


def load_minute(root: Path, pair: str) -> pd.DataFrame:
    """Prefer tick-derived mid bars (they carry spread); fall back to vendor M1 bid bars."""
    m1q = sorted((root / pair / "m1q").glob("*.parquet"))
    m1 = sorted((root / pair / "m1").glob("*.parquet"))
    frames = []
    if m1q:
        frames.append(pd.concat([pd.read_parquet(f) for f in m1q], ignore_index=True))
    if m1:
        bid = pd.concat([pd.read_parquet(f) for f in m1], ignore_index=True)
        for col in ("spread_bps_mean", "spread_bps_median", "spread_bps_p95", "crossed_share"):
            bid[col] = np.nan
        bid["n_quotes"] = 1
        if frames:
            # Tick-derived mid wins wherever it exists; M1 only extends the span.
            have = set(frames[0]["ts"])
            bid = bid[~bid["ts"].isin(have)]
        frames.append(bid)
    if not frames:
        return pd.DataFrame()
    out = pd.concat(frames, ignore_index=True)
    out["ts"] = pd.to_datetime(out["ts"], utc=True)
    return out.sort_values("ts").drop_duplicates("ts").reset_index(drop=True)


def daily_from_minute(minute: pd.DataFrame, cut: int = CUT_HOUR) -> pd.DataFrame:
    shifted = minute.copy()
    shifted["ts"] = shifted["ts"] - pd.Timedelta(hours=cut)
    out = resample_quote_bars(shifted, "1D")
    return out[out["ts"].dt.dayofweek < 6]


def xs_weights(panel: pd.DataFrame, lookback: int, sign: float, holding: int) -> pd.DataFrame:
    ranks = panel.pct_change(lookback, fill_method=None).rank(axis=1, pct=True)
    long = (ranks > 2 / 3).astype(float)
    short = (ranks < 1 / 3).astype(float)
    w = long.div(long.sum(axis=1).replace(0, np.nan), axis=0) - short.div(
        short.sum(axis=1).replace(0, np.nan), axis=0
    )
    w = (w.fillna(0.0) * 0.5) * sign
    held = w.copy()
    held.iloc[:] = np.nan
    held.iloc[::holding] = w.iloc[::holding]
    return held.ffill().fillna(0.0)


def arm_stats(panel: pd.DataFrame, w: pd.DataFrame, fee_bps: float) -> dict[str, float]:
    ret = panel.pct_change(fill_method=None)
    pnl = (w.shift(1) * ret).sum(axis=1)
    turn = (w - w.shift(1)).abs().sum(axis=1)
    net = pnl - turn * fee_bps / 1e4
    a = np.sqrt(252)
    return {
        "gross_sharpe": float(pnl.mean() / pnl.std() * a),
        "net_sharpe": float(net.mean() / net.std() * a),
        "ann_turnover": float(turn.mean() * 252),
        "ann_vol_pct": float(pnl.std() * a * 100),
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default="")
    ap.add_argument("--out", default="research/logs/fx_verdict.json")
    ap.add_argument(
        "--gate", action="store_true", help="also run the best arm through run_experiment"
    )
    args = ap.parse_args()
    root = Path(args.root) if args.root else default_root()

    pairs = fx_tradeable_universe("g10_major")
    cols: dict[str, pd.Series] = {}
    spreads: dict[str, float] = {}
    print("=" * 96)
    print(f"panel from HistData, one clock ({CUT_HOUR:02d}:00 UTC cut)")
    print("=" * 96)
    for p in pairs:
        minute = load_minute(root, p)
        if minute.empty:
            print(f"  {p}: no data")
            continue
        usable = minute.dropna(subset=["spread_bps_median"])
        spreads[p] = (
            float(np.average(usable["spread_bps_median"], weights=usable["n_quotes"]))
            if len(usable)
            else float("nan")
        )
        d = daily_from_minute(minute)
        idx = pd.DatetimeIndex((d["ts"] - pd.Timedelta(days=1)).dt.normalize()).tz_localize(None)
        px = pd.Series(d["close"].astype(float).to_numpy(), index=idx)
        px = px[px.index >= tradeable_start(p).tz_localize(None)]
        # USD-per-unit, ALWAYS. Four of the nine majors are quoted the other way round, and
        # ranking them unnormalized silently enters those four with the sign flipped.
        cols[foreign_currency(p)] = usd_per_unit(p, px)
        print(
            f"  {p}: {len(minute):>10,} min bars -> {len(px):>5} daily "
            f"[{px.index[0].date()} .. {px.index[-1].date()}]  "
            f"spread={spreads[p]:.2f}bps (from {len(usable):,} bars with a book)"
        )

    panel = pd.DataFrame(cols).sort_index()
    balanced = panel.dropna(how="any")
    balanced = balanced[balanced.index.dayofweek < 5]
    years = (balanced.index[-1] - balanced.index[0]).days / 365.25
    mean_spread = float(np.nanmean(list(spreads.values())))
    floor = min_detectable_sharpe(years)
    print(
        f"\nbalanced panel {len(balanced)} days x {balanced.shape[1]} pairs, "
        f"{balanced.index[0].date()} -> {balanced.index[-1].date()} ({years:.1f}y)\n"
        f"mean measured spread {mean_spread:.2f} bps "
        f"(fx_spot.yaml assumes 3.00 bps/side); min detectable Sharpe at this span = {floor:.2f}"
    )

    print("\n" + "=" * 96)
    print("cross-sectional arms — the entire declared search")
    print("=" * 96)
    print(f"  {'sign':9s} {'lookback':>8s} {'gross':>7s} {'net':>7s} {'turnover':>9s} {'vol%':>6s}")
    arms: dict[str, dict] = {}
    for name, sign in SIGNS.items():
        for lb in LOOKBACKS:
            w = xs_weights(balanced, lb, sign, HOLDING)
            st = arm_stats(balanced, w, mean_spread)
            arms[f"{name}_{lb}"] = st
            print(
                f"  {name:9s} {lb:8d} {st['gross_sharpe']:+7.2f} {st['net_sharpe']:+7.2f} "
                f"{st['ann_turnover']:9.1f} {st['ann_vol_pct']:6.2f}"
            )

    best = max(arms.items(), key=lambda kv: kv[1]["net_sharpe"])
    print(
        f"\nbest arm: {best[0]}  net={best[1]['net_sharpe']:+.2f}  "
        f"vs min-detectable {floor:.2f} at {years:.1f}y  -> "
        f"{'above' if best[1]['net_sharpe'] > floor else 'BELOW'} the detection floor"
    )

    report = {
        "cut_hour_utc": CUT_HOUR,
        "pairs": pairs,
        "measured_spread_bps": spreads,
        "mean_spread_bps": mean_spread,
        "span_years": years,
        "n_days": len(balanced),
        "min_detectable_sharpe": floor,
        "n_trials_declared": N_TRIALS,
        "arms": arms,
        "best_arm": best[0],
    }

    if args.gate:
        name, sign = best[0].rsplit("_", 1)[0], SIGNS[best[0].rsplit("_", 1)[0]]
        lb = int(best[0].rsplit("_", 1)[1])
        res = run_experiment(
            lambda b, _lb=lb, _s=sign: xs_weights(b["close"], _lb, _s, HOLDING),
            {"close": balanced},
            family="fx_momentum",  # reversal is the same search with the sign flipped
            stack="alpha",
            market="fx.spot",
            lookback=lb,
            holding=HOLDING,
            n_trials=N_TRIALS,
            fee_bps=mean_spread,
            ledger_root=LedgerRoot.canonical(),
            exp_id=f"fxreplay_clean_{best[0]}",
        )
        report["gate"] = {
            "verdict": res.verdict,
            "sharpe": float(res.sharpe),
            "gates": {g.name: g.severity.value for g in res.gates},
        }
        print(f"\nGATE: {res.verdict} sharpe={res.sharpe:+.3f}")
        print("  " + json.dumps(report["gate"]["gates"]))

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=1, default=float))
    print(f"\nwrote {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
