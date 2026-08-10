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

import pandas as pd

from quant.backtest.report import format_report
from quant.data.cn_ashare import (
    cn_daily_codes,
    cn_pit_universe,
    cn_price_panels,
    cn_root,
)
from quant.experiment.harness import run_experiment
from quant.experiment.ledger import LedgerRoot

UNIVERSE = "hs300"
# A-share round-trip cost proxy: ~2.5bps commission/side + 5bps sell-side stamp duty + spread.
FEE_BPS = 15.0
LEDGER = LedgerRoot.canonical()


def _pit_membership() -> pd.DataFrame:
    """Daily HS300 membership mask (rebalance dates forward-filled) -> date x code bool."""
    return cn_pit_universe(UNIVERSE)


def _adjusted_close_panel(codes: list[str]) -> pd.DataFrame:
    """Back-adjusted close (close * factor) for the given codes, date x code, UTC index."""
    # one streaming pass emits both panels; asking for the ``factor`` panel is how the diagnostic
    # range below is computed without a second read (or a dict of every frame) — same live bars,
    # since both panels drop ``paused`` rows together.
    panels = cn_price_panels(codes, fields=("factor",), adjust=("close",))
    factor, panel = panels["factor"], panels["close_adj"]
    fac_lo = min(1.0, float(factor.min().min())) if not factor.empty else 1.0
    fac_hi = max(1.0, float(factor.max().max())) if not factor.empty else 1.0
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
    print(f"archive: {cn_root()}  (price files: {len(cn_daily_codes())})")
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
