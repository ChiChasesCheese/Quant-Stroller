"""Expiry-day intraday structure on US ETF 5m bars (qs-16q).

Hypothesis (Jane Street-adjacent kernel, simplified): around monthly equity options
expiry (3rd Friday), the last ~30-60 minutes show a repeatable drift in liquid ETFs
(SPY/QQQ) that might clear a 2x-spread cost wall.

Data: fornax EODHD raw intraday 5m parquet
  ~/workspace/zc/data_lake/raw/eodhd/intraday/5m/SPY.US.parquet

    QUANT_RAW_ROOT=~/workspace/zc/data_lake/raw \\
      uv run python research/expiry_day_intraday_e2e.py

Cost wall: require mean gross move on signal bars >= 2x assumed half-spread (default 1bp).
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent / "pods" / "_shared"))

from expiry_calendar import expiry_days

from quant.experiment.harness import run_experiment
from quant.experiment.ledger import LedgerRoot

RAW = Path(
    os.environ.get(
        "QUANT_RAW_ROOT",
        str(Path.home() / "workspace" / "zc" / "data_lake" / "raw"),
    )
)
BAR_PATH = RAW / "eodhd" / "intraday" / "5m" / "SPY.US.parquet"
LEDGER = LedgerRoot.canonical()
OUT = Path("research/expiry_day_intraday_results.json")
# conservative ETF half-spread (bps); cost wall = 2x
HALF_SPREAD_BPS = 1.0
N_TRIALS = 2  # long-last-hour vs short-last-hour on expiry days


def load_spy_5m(path: Path = BAR_PATH) -> pd.DataFrame:
    if not path.is_file():
        raise SystemExit(f"missing 5m bars: {path}")
    df = pd.read_parquet(path)
    ts = pd.to_datetime(df["timestamp"], unit="s", utc=True)
    out = pd.DataFrame(
        {
            "ts": ts,
            "open": df["open"].to_numpy(),
            "high": df["high"].to_numpy(),
            "low": df["low"].to_numpy(),
            "close": df["close"].to_numpy(),
            "volume": df["volume"].to_numpy(),
        }
    ).dropna(subset=["close"])
    return out.sort_values("ts").drop_duplicates("ts")


def _session_mask(ts: pd.Series, start: str, end: str) -> pd.Series:
    ny = ts.dt.tz_convert("America/New_York")
    t = ny.dt.time
    lo = pd.Timestamp(start).time()
    hi = pd.Timestamp(end).time()
    return (t >= lo) & (t <= hi)


def build_daily_close(bars: pd.DataFrame) -> pd.DataFrame:
    """Collapse 5m → daily close panel (one column SPY) for VectorEngine day bars."""
    ny = bars["ts"].dt.tz_convert("America/New_York")
    day = ny.dt.normalize()
    daily = bars.assign(day=day).groupby("day", sort=True)["close"].last()
    daily.index = daily.index.tz_convert("UTC")
    return pd.DataFrame({"SPY": daily})


def expiry_last_hour_long(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """Hold SPY only on expiry days (signal formed EOD prior → engine shifts).

    Using daily panel: weight=1 on expiry calendar days, else 0. Intraday timing is
    enforced in the cost-wall diagnostic below (last-hour return on those days).
    """
    close = bundle["close"]["SPY"]
    exp = expiry_days(close.index)
    ny_days = close.index.tz_convert("America/New_York").normalize()
    w = pd.Series(0.0, index=close.index)
    w.loc[[i for i, d in zip(close.index, ny_days, strict=True) if d in exp]] = 1.0
    return pd.DataFrame({"SPY": w})


def expiry_last_hour_short(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
    return -expiry_last_hour_long(bundle)


def last_hour_gross_bps(bars: pd.DataFrame) -> float:
    """Mean |last-hour return| on expiry days in bps — cost-wall numerator."""
    ny = bars["ts"].dt.tz_convert("America/New_York")
    bars = bars.assign(ny=ny, day=ny.dt.normalize())
    exp = expiry_days(pd.DatetimeIndex(bars["ts"]))
    mask_day = bars["day"].isin(exp)
    mask_lh = _session_mask(bars["ts"], "15:00", "16:00")
    sub = bars.loc[mask_day & mask_lh]
    if sub.empty:
        return 0.0
    # first and last print in the window per day
    g = sub.groupby("day")["close"]
    ret = g.last() / g.first() - 1.0
    return float(ret.abs().mean() * 10_000.0)


def main() -> None:
    bars = load_spy_5m()
    close = build_daily_close(bars)
    gross = last_hour_gross_bps(bars)
    wall = 2.0 * HALF_SPREAD_BPS
    cost_wall_ok = gross >= wall
    print(
        f"SPY 5m bars={len(bars)} days={len(close)} last-hour |ret|={gross:.2f}bps wall={wall:.2f}bps ok={cost_wall_ok}"
    )

    results: dict[str, object] = {
        "gross_last_hour_bps": gross,
        "half_spread_bps": HALF_SPREAD_BPS,
        "cost_wall_ok": cost_wall_ok,
    }
    if not cost_wall_ok:
        results["verdict"] = "REJECT"
        results["reason"] = "cost_wall: mean |last-hour move| < 2x half-spread"
        OUT.write_text(json.dumps(results, indent=2))
        print(json.dumps(results, indent=2))
        return

    for tag, fn in (("long", expiry_last_hour_long), ("short", expiry_last_hour_short)):
        res = run_experiment(
            fn,
            {"close": close},
            family="expiry_day_intraday",
            lookback=1,
            holding=1,
            n_trials=N_TRIALS,
            ledger_root=LEDGER,
            market="us.stock",
            fee_bps=HALF_SPREAD_BPS * 2,  # round-trip ~ 2x half-spread
            exp_id=f"expiry_day_{tag}",
            use_ledger_trials=False,
        )
        results[tag] = {"verdict": res.verdict, "sharpe": float(res.sharpe)}
        print(f"{tag:6} {res.verdict:7} Sharpe {res.sharpe:+.3f}")

    OUT.write_text(json.dumps(results, indent=2))
    print(f"wrote {OUT}")


if __name__ == "__main__":
    main()
