"""A-share (cn_stock) smoke test — proves the fornax remote can run the framework's
gated research harness on the local ~/dataset A-share parquet.

This is an ARCHITECTURE smoke, not a strategy delivery: read HS300 point-in-time members
from ~/dataset/cn_stock (jqdata), build an adjusted, survivorship-free close panel, run two
cross-sectional factors (short-term reversal, 12-1 momentum) through run_experiment's four
gates, and print the report. Full cn.stock DataSource/Symbol integration is the next step.

    # on fornax (data lives there), zc env:
    ~/miniconda3/bin/conda run -n zc python research/cn_ashare_smoke_e2e.py
    # or from local:  scripts/fornax 'python research/cn_ashare_smoke_e2e.py'
"""

from __future__ import annotations

import os
from pathlib import Path

import pandas as pd

from quant.backtest.report import format_report
from quant.experiment.harness import run_experiment
from quant.experiment.ledger import LedgerRoot

DATASET = Path(os.environ.get("CN_DATASET", str(Path.home() / "dataset" / "cn_stock")))
PRICE_DIR = DATASET / "daily" / "price"
HS300 = DATASET / "index" / "components_hs300.parquet"
# A-share round-trip cost proxy: ~2.5bps commission/side + 5bps sell-side stamp duty + spread.
FEE_BPS = 15.0
LEDGER = LedgerRoot.canonical()


def _pit_membership() -> pd.DataFrame:
    """Daily HS300 membership mask (rebalance dates forward-filled) -> date x code bool."""
    comp = pd.read_parquet(HS300)  # columns: date, code
    comp["date"] = pd.to_datetime(comp["date"], utc=True)
    wide = (
        comp.assign(member=True)
        .pivot_table(index="date", columns="code", values="member", fill_value=False)
        .sort_index()
        .astype(bool)
    )
    return wide


def _adjusted_close_panel(codes: list[str]) -> pd.DataFrame:
    """Back-adjusted close (close * factor) for the given codes, date x code, UTC index."""
    cols: dict[str, pd.Series] = {}
    fac_lo, fac_hi = 1.0, 1.0
    for code in codes:
        fp = PRICE_DIR / f"{code}.parquet"
        if not fp.exists():
            continue
        df = pd.read_parquet(fp, columns=["date", "close", "factor", "paused"])
        df = df[df["paused"] == 0.0]  # drop suspended days (no real trading)
        if df.empty:
            continue
        ts = pd.to_datetime(df["date"], utc=True)
        adj = (df["close"] * df["factor"]).to_numpy()
        cols[code] = pd.Series(adj, index=ts)
        fac_lo, fac_hi = (
            min(fac_lo, float(df["factor"].min())),
            max(fac_hi, float(df["factor"].max())),
        )
    panel = pd.DataFrame(cols).sort_index()
    print(f"  adj factor range across names: [{fac_lo:.3f}, {fac_hi:.3f}]  (1.0 == raw/unadjusted)")
    return panel


def xs_reversal(
    bundle: dict[str, pd.DataFrame], *, lookback: int = 5, frac: float = 0.2
) -> pd.DataFrame:
    """Short-term cross-sectional reversal: short recent winners, long recent losers."""
    score = bundle["close"].pct_change(lookback, fill_method=None)  # causal trailing return
    valid = score.notna()
    k = max(1, int(valid.sum(axis=1).max() * frac))
    win = (score.rank(axis=1, ascending=False) <= k).astype(float)  # recent winners -> short
    los = (score.rank(axis=1, ascending=True) <= k).astype(float)  # recent losers  -> long
    return (los / k - win / k).where(valid.any(axis=1), 0.0).fillna(0.0)


def xs_momentum(
    bundle: dict[str, pd.DataFrame], *, lookback: int = 240, frac: float = 0.2
) -> pd.DataFrame:
    """12-1 cross-sectional momentum (skip the most recent month to avoid 1m reversal)."""
    px = bundle["close"]
    score = px.shift(20).pct_change(lookback - 20, fill_method=None)  # 12m return skipping last 1m
    valid = score.notna()
    k = max(1, int(valid.sum(axis=1).max() * frac))
    top = (score.rank(axis=1, ascending=False) <= k).astype(float)
    bot = (score.rank(axis=1, ascending=True) <= k).astype(float)
    return (top / k - bot / k).where(valid.any(axis=1), 0.0).fillna(0.0)


def main() -> None:
    print(f"dataset: {DATASET}  (price files: {len(list(PRICE_DIR.glob('*.parquet')))})")
    member = _pit_membership()
    ever = list(member.columns)
    print(
        f"HS300 PIT: {len(ever)} names ever-member, {member.index.min().date()} -> {member.index.max().date()}"
    )

    close = _adjusted_close_panel(ever)
    # align PIT membership to the daily price grid (forward-fill between rebalances) and mask
    mask = (
        member.reindex(close.index, method="ffill")
        .reindex(columns=close.columns, fill_value=False)
        .fillna(False)
        .astype(bool)
    )
    close = close.where(mask)  # non-member cells -> NaN (survivorship-free, liquidate on exit)
    close = close.dropna(how="all", axis=1).dropna(how="all", axis=0)
    print(
        f"PIT-masked close panel: {close.shape}  {close.index.min().date()} -> {close.index.max().date()}"
    )

    for name, fn, lb, hold in [
        ("cn_xs_reversal", xs_reversal, 5, 5),
        ("cn_xs_momentum", xs_momentum, 240, 20),
    ]:
        print(f"\n{'=' * 70}\n[{name}]  lookback={lb} holding={hold} fee={FEE_BPS}bps")
        res = run_experiment(
            fn,
            {"close": close},
            family=name,
            lookback=lb,
            holding=hold,
            n_trials=2,
            fee_bps=FEE_BPS,
            periods_per_year=252,
            ledger_root=LEDGER,
            exp_id=name,
        )
        print(format_report(res))


if __name__ == "__main__":
    main()
