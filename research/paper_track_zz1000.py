"""PaperTrack — zz1000 microcap sleeve (the ONE confirmed A-share edge), fornax-resident.

Thin wrapper over ``quant.papertrack``: the sleeve's enforced daily weight panel (monthly
zz1000 microcap ranks, MarketStructure T+1 / price-limit / no-short applied causally) is
built here from fornax data, and the framework replays it through the FULL execution path
(LiveEngine → PaperBroker at realistic central A-share cost) and reconciles against the
vectorized stream at the SAME central cost — so the standard reconcile isolates what the
execution MECHANICS (sizing off live equity, min-trade bands, daily drift) cost on top of
the cost model. The extra reconcile below then answers the promotion-honesty question:
what does realistic central cost (~21bps) take off the sleeve as confirmed at 10bps?

Runs on fornax where the A-share data lives (local machines can import this module but
``build()`` needs the jqdata panel + the cached score parquet):

    scripts/fornax 'python research/paper_track_zz1000.py'
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path

import numpy as np
import pandas as pd

from quant.core.cost_model import cost_bps
from quant.core.market_structure import MarketStructure
from quant.data.cn_ashare import cn_panel
from quant.execution.protections import default_live_protections
from quant.experiment.reconcile import reconcile
from quant.papertrack import BookSpec, Schedule, run_track

BOOK = "zz1000_microcap"
OUT = Path("research/paper_track") / BOOK
HOLD, FRAC = 21, 0.1
INITIAL_CASH = 400_000.0  # propshop scale (AUM < $0.5M) — small AUM fits microcap capacity
GROSS = 0.95
CENTRAL = cost_bps("cn.stock", "central")  # ~21 bps one-way
MIN_TRADE = 300.0


def build() -> tuple[pd.DataFrame, pd.DataFrame, pd.Series]:
    """Return (enforced daily weight panel, close panel, equal-weight benchmark return)."""
    score = pd.read_parquet(Path("research/data_cache") / "cn_zoo_score_zz1000.parquet")
    score.index = pd.DatetimeIndex(score.index).tz_localize(None)
    close = cn_panel("zz1000").close
    close.index = pd.DatetimeIndex(close.index).tz_localize(None)
    score = score.reindex(index=close.index, columns=close.columns).where(close.notna())
    ret = close.pct_change(fill_method=None)
    ms = MarketStructure.from_market("cn.stock")
    keep = pd.Series(np.arange(len(score)) % HOLD == 0, index=score.index)
    n = score.notna().sum(axis=1)
    k = (n * FRAC).clip(lower=1).astype(int)
    w = score.rank(axis=1, ascending=False).le(k, axis=0).astype(float)
    w = w.div(w.sum(axis=1).replace(0, np.nan), axis=0).fillna(0.0) * GROSS
    w = ms.enforce(w.where(keep, np.nan).ffill().fillna(0.0), close)
    bench = ret.mean(axis=1)
    return w, close, bench


def zz1000_book(weights: pd.DataFrame) -> BookSpec:
    """The sleeve as a BookSpec: replay a precomputed enforced weight panel daily."""

    def follow_panel(
        panel: Mapping[str, pd.DataFrame], asof: pd.Timestamp, field: str
    ) -> dict[str, float] | None:
        row = weights.loc[asof]
        return {c: float(v) for c, v in row.items() if v > 0}

    return BookSpec(
        name=BOOK,
        market="cn.stock",
        universe=tuple(weights.columns),
        target_weights=follow_panel,
        schedule=Schedule.daily(),
        initial_cash=INITIAL_CASH,
        max_position_pct=0.05,
        max_gross_exposure=1.0,
        slippage_bps=CENTRAL,  # PaperBroker slippage = realistic central A-share cost
        min_trade_notional=MIN_TRADE,
        cost_scenario="central",  # expected stream at the SAME cost -> mechanics-only drift
    )


def main() -> None:
    w, close, bench = build()
    start = w.abs().sum(axis=1).gt(0).idxmax()  # first day with a real book
    w, close = w.loc[start:], close.loc[start:]
    print(f"zz1000 panel {close.shape[1]} names x {close.shape[0]} days  central {CENTRAL:.0f}bps")

    # qs-jl1: production entrypoint (no separate flow wrapper) — same protection
    # default daily_flow's book path now injects.
    res = run_track(zz1000_book(w), panel={"close": close}, manager=default_live_protections())
    live_ret = res.live_returns.droplevel("mark")

    # promotion-honesty extras: excess vs equal-weight microcap, central vs the 10bps promo
    ret = close.pct_change(fill_method=None)
    live_exc = (live_ret - bench.reindex(live_ret.index).fillna(0.0)).dropna()

    def vec_excess(fee_bps: float) -> pd.Series:
        turn = w.diff().abs().sum(axis=1)
        pnl = ((w.shift(1) * ret).sum(axis=1) - turn * fee_bps / 1e4).dropna()
        return (pnl - bench.reindex(pnl.index).fillna(0.0)).dropna()

    rc_cost = reconcile(vec_excess(CENTRAL), vec_excess(10.0))  # realistic vs as-confirmed
    m = res.metrics
    with (OUT / "reconcile.txt").open("a") as f:
        f.write(f"aum=${INITIAL_CASH:,.0f}  central={CENTRAL:.0f}bps\n")
        for k, v in rc_cost.summary().items():
            f.write(f"reconcile_cost_vs_promo.{k}={v:.4f}\n")

    print(f"\n=== zz1000 paper-track (exec path @ {CENTRAL:.0f}bps, AUM ${INITIAL_CASH:,.0f}) ===")
    print(f"  ABS long-only: Sharpe {m.sharpe:.2f}  CAGR {m.cagr:+.2%}  MaxDD {m.max_drawdown:.2%}")
    exc_sharpe = float(live_exc.mean() / live_exc.std(ddof=0) * np.sqrt(res.periods_per_year))
    print(f"  EXCESS vs eq-wt microcap: Sharpe {exc_sharpe:.2f}")
    rc = res.reconcile
    print(
        "\n=== reconcile A: exec path vs vectorized (SAME central cost) -> execution mechanics ==="
    )
    print(
        f"  corr {rc.correlation:+.3f}  tracking-err {rc.tracking_error:.2%}/yr  "
        f"mean-drift {rc.mean_drift:+.2%}/yr  Sharpe decay {rc.sharpe_decay:+.2f}"
    )
    print("\n=== reconcile B: realistic central vs promoted 10bps -> what realistic cost costs ===")
    print(
        f"  promo(10bps) Sharpe {rc_cost.paper_sharpe:.2f}  central Sharpe {rc_cost.live_sharpe:.2f}  "
        f"decay {rc_cost.sharpe_decay:+.2f}  mean-drift {rc_cost.mean_drift:+.2%}/yr"
    )
    print(f"\nwrote the three-piece track set under {res.out_dir}")


if __name__ == "__main__":
    main()
