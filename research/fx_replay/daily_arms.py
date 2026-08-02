"""Daily FX replay — what the new gates say about the data every prior FX verdict used,
and what a zero-search linear control arm earns on it once repaired.

Three things happen here, in this order, because the order is the argument:

1. **Adjudicate the data.** Run ``audit_bars(weight_bearing=True)`` over the nine canonical
   G10 majors straight from the EODHD archive. This is the first time the ``quote_bounce``
   check has ever seen the series that produced the FX Perceiver's headline.
2. **Repair what can be repaired.** Clip each pair to ``tradeable_start`` (both legs exist
   and float), drop weekend prints (a 24x5 instrument that prints on Sunday is being filled,
   not quoted), and normalize every pair to USD-per-unit so a cross-sectional rank means one
   thing rather than four things and their opposites.
3. **Run the control arm.** The linear, zero-search predictor for the SAME label the
   Perceiver was trained on: 21-day cross-sectional momentum, held one month, non-
   overlapping. This is the number the transformer has to beat before "transformer" is part
   of the explanation for anything.

Family names are deliberately the EXISTING ones (``fx_momentum``, ``fx_carry``): this is a
re-measurement of those families on repaired data, so it must inherit their accumulated
trial count. Minting a fresh family here would silently reset the deflated-Sharpe charge —
which is precisely the bookkeeping failure ADR-0009 exists to prevent.

Usage (fornax)::

    QUANT_LEDGER=$HOME/workspace/zc/.quant/ledger python research/fx_replay/daily_arms.py
"""

from __future__ import annotations

import argparse
import json
import os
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
from quant.data.quality import Severity, audit_bars
from quant.data.raw import raw_root
from quant.experiment.harness import run_experiment
from quant.experiment.ledger import LedgerRoot


def _archive_dir() -> Path:
    """EODHD FX archive location — asked of the data layer, never spelled out here."""
    override = os.environ.get("FX_ARCHIVE")
    return Path(override) if override else raw_root() / "raw" / "eodhd" / "eod" / "FOREX"


def load_pair(pair: str) -> pd.DataFrame:
    df = pd.read_parquet(_archive_dir() / f"{pair}.parquet")
    df["ts"] = pd.to_datetime(df["date"], utc=True)
    df = df.sort_values("ts").drop_duplicates("ts")
    return df.loc[:, ["ts", "open", "high", "low", "close", "volume"]].reset_index(drop=True)


def adjudicate(pairs: list[str]) -> dict[str, dict]:
    """Stage 1 — what the data-quality gate says about the archive, per pair."""
    out: dict[str, dict] = {}
    print("=" * 92)
    print("STAGE 1 — data adjudication (weight_bearing=True, i.e. book-grade)")
    print("=" * 92)
    for p in pairs:
        raw = load_pair(p)
        rep = audit_bars(raw, timeframe="1d", weight_bearing=True)
        bounce = next(c for c in rep.checks if c.name == "quote_bounce")
        fails = [c.name for c in rep.checks if c.severity is Severity.FAIL]
        warns = [c.name for c in rep.checks if c.severity is Severity.WARN]
        out[p] = {
            "n": len(raw),
            "worst": rep.worst.value,
            "fails": fails,
            "warns": warns,
            "bounce": bounce.detail,
            "bounce_severity": bounce.severity.value,
        }
        print(
            f"{p}  n={len(raw):6d}  worst={rep.worst.value.upper():5s} "
            f"lag1={bounce.detail.get('lag1_autocorr')}  "
            f"wknd={bounce.detail.get('weekend_row_share')}  "
            f"FAIL={fails or '-'}"
        )
    return out


def repaired_panel(pairs: list[str]) -> tuple[pd.DataFrame, dict[str, dict]]:
    """Stage 2 — clip to tradeable history, drop weekend prints, normalize convention."""
    cols: dict[str, pd.Series] = {}
    notes: dict[str, dict] = {}
    print("\n" + "=" * 92)
    print("STAGE 2 — repair (tradeable_start clip + weekday-only + USD-per-unit)")
    print("=" * 92)
    for p in pairs:
        raw = load_pair(p).set_index("ts")
        n0 = len(raw)
        raw = raw[raw.index >= tradeable_start(p)]
        n1 = len(raw)
        raw = raw[raw.index.dayofweek < 5]
        n2 = len(raw)
        px = usd_per_unit(p, raw["close"].astype(float))
        lag1 = float(px.pct_change(fill_method=None).autocorr(1))
        cols[foreign_currency(p)] = px
        notes[p] = {
            "rows_raw": n0,
            "after_tradeable_start": n1,
            "after_weekday_filter": n2,
            "first": str(px.index[0].date()),
            "lag1_after_repair": round(lag1, 4),
        }
        print(
            f"{p}  {n0:6d} → {n1:6d} (float) → {n2:6d} (weekday)  "
            f"from {px.index[0].date()}  lag1_after={lag1:+.4f}"
        )
    panel = pd.DataFrame(cols).sort_index()
    return panel, notes


def xs_momentum(lookback: int):
    """Dollar-neutral cross-sectional momentum: long top tercile, short bottom, gross 1.0."""

    def signal(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
        close = bundle["close"]
        mom = close.pct_change(lookback)
        ranks = mom.rank(axis=1, pct=True)
        n = ranks.notna().sum(axis=1)
        long = (ranks > 2 / 3).astype(float)
        short = (ranks < 1 / 3).astype(float)
        w = long.div(long.sum(axis=1).replace(0, np.nan), axis=0) - short.div(
            short.sum(axis=1).replace(0, np.nan), axis=0
        )
        return w.where(n >= 4).fillna(0.0) * 0.5  # gross 1.0, net 0.0

    return signal


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="research/logs/fx_daily_arms.json")
    ap.add_argument("--fee-bps", type=float, default=3.0)
    args = ap.parse_args()

    pairs = fx_tradeable_universe("g10_major")
    report: dict[str, object] = {"pairs": pairs, "fee_bps": args.fee_bps}
    report["stage1_adjudication"] = adjudicate(pairs)
    panel, notes = repaired_panel(pairs)
    report["stage2_repair"] = notes

    common = panel.dropna(how="any")
    print(
        f"\nbalanced panel: {len(common)} rows x {common.shape[1]} pairs "
        f"({common.index[0].date()} → {common.index[-1].date()}, "
        f"{(common.index[-1] - common.index[0]).days / 365.25:.1f}y) "
        f"— limited by the shortest series (EUR/GBP start 2002 in this archive)"
    )
    report["balanced_span_years"] = (common.index[-1] - common.index[0]).days / 365.25

    print("\n" + "=" * 92)
    print("STAGE 3 — linear control arm through the gate (family=fx_momentum)")
    print("=" * 92)
    bundle = {"close": common}
    arms: dict[str, dict] = {}
    for lookback, holding in [(21, 21), (63, 21), (252, 21)]:
        res = run_experiment(
            xs_momentum(lookback),
            bundle,
            family="fx_momentum",
            stack="alpha",
            market="fx.spot",
            lookback=lookback,
            holding=holding,
            n_trials=3,  # the three lookbacks declared here, charged honestly
            fee_bps=args.fee_bps,
            ledger_root=LedgerRoot.canonical(),
            exp_id=f"fxreplay_xsmom_{lookback}_{holding}",
        )
        keep = {
            "dsr_prob", "n_trials_effective", "ts_beta", "ts_alpha_sharpe",
            "ts_information_ratio", "ts_beta_dominated", "periods_per_year",
            "financing_source", "trade_win_rate", "trade_n_trades",
        }  # fmt: skip
        arms[f"xs_mom_{lookback}"] = {
            "verdict": res.verdict,
            "sharpe": float(res.sharpe),
            "gates": {g.name: g.severity.value for g in res.gates},
            **{k: v for k, v in res.detail.items() if k in keep},
        }
        print(f"  lookback={lookback:3d}: verdict={res.verdict} sharpe={res.sharpe:+.3f}")
        print(f"      {arms[f'xs_mom_{lookback}']}")
    report["stage3_control_arm"] = arms

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=1, default=str))
    print(f"\nwrote {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
