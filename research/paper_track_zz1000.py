"""PaperTrack — zz1000 microcap sleeve (the ONE confirmed edge) through the real execution loop.

Sibling of research/paper_track.py, run on fornax where the A-share data lives. It drives the
confirmed zz1000 microcap monthly sleeve through the FULL execution path (LiveEngine.tick ->
BrokerRouter -> RiskManager -> PaperBroker) at REALISTIC A-share cost, and reconciles that
realized stream against the vectorized backtest at the SAME central cost — so the reconcile
mean_drift / Sharpe decay isolate what the execution MECHANICS (sizing off live equity, min-trade
bands, daily drift) cost, on top of the cost model. T+1 / price-limit / no-short come from
MarketStructure.enforce applied to the target weights before the engine (same as zz1000_truecost).

The honest question this pins: the sleeve was confirmed at 1.39 excess @10bps; at realistic
central ~21bps it is ~1.09 (truecost). Does the real execution loop erode it further?

    scripts/fornax 'python research/paper_track_zz1000.py'
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from quant.backtest.metrics import compute_metrics
from quant.broker.paper import PaperBroker
from quant.core.cost_model import cost_bps
from quant.core.market_structure import MarketStructure
from quant.core.symbols import Symbol
from quant.data.cn_ashare import cn_panel
from quant.execution.engine import LiveEngine
from quant.execution.risk import RiskManager
from quant.execution.router import BrokerRouter
from quant.experiment.reconcile import reconcile

BOOK = "zz1000_microcap"
OUT = Path("research/paper_track") / BOOK
HOLD, FRAC = 21, 0.1
INITIAL_CASH = 400_000.0  # propshop scale (AUM < $0.5M) — small AUM fits microcap capacity
GROSS = 0.95
CENTRAL = cost_bps("cn.stock", "central")  # ~21 bps one-way
MIN_TRADE = 300.0


def build() -> tuple[pd.DataFrame, pd.DataFrame, pd.Series]:
    """Return (enforced monthly weight panel, close panel, equal-weight benchmark return)."""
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


def replay(w: pd.DataFrame, close: pd.DataFrame) -> pd.Series:
    """Drive LiveEngine over the enforced weights; PaperBroker slippage = central A-share cost."""
    broker = PaperBroker(initial_cash=INITIAL_CASH, slippage_bps=CENTRAL)
    router = BrokerRouter([broker])
    risk = RiskManager(max_position_pct=0.05, max_gross_exposure=1.0)
    engine = LiveEngine(router, risk, dry_run=True, min_trade_notional=MIN_TRADE)
    start = w.abs().sum(axis=1).gt(0).idxmax()  # first day with a real book
    eq: list[tuple[pd.Timestamp, float]] = []
    for asof in close.index:
        if asof < start:
            continue
        wrow = w.loc[asof]
        tgt = {c: float(v) for c, v in wrow.items() if v > 0}
        crow = close.loc[asof]
        held = {p.symbol.code for p in router.positions()}
        marks = {
            Symbol.parse(f"cn.stock.{c}"): float(crow[c])
            for c in held | set(tgt)
            if c in crow.index and pd.notna(crow[c]) and crow[c] > 0
        }
        tw = {Symbol.parse(f"cn.stock.{c}"): v for c, v in tgt.items() if c in crow.index}
        engine.tick(marks, tw)
        eq.append((asof, router.account().equity))
    return pd.Series([e for _, e in eq], index=[d for d, _ in eq], name="equity")


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    w, close, bench = build()
    ret = close.pct_change(fill_method=None)
    print(
        f"zz1000 panel {close.shape[1]} names x {close.shape[0]} days  central cost {CENTRAL:.0f}bps"
    )

    equity = replay(w, close)
    live_ret = equity.pct_change().dropna()
    live_exc = (live_ret - bench.reindex(live_ret.index).fillna(0.0)).dropna()

    # promoted (vectorized) streams: excess vs equal-weight microcap, at 10bps and central
    def vec_excess(fee_bps: float) -> pd.Series:
        turn = w.diff().abs().sum(axis=1)
        pnl = ((w.shift(1) * ret).sum(axis=1) - turn * fee_bps / 1e4).dropna()
        pnl = pnl[pnl.index >= equity.index[0]]
        return (pnl - bench.reindex(pnl.index).fillna(0.0)).dropna()

    paper10 = vec_excess(10.0)  # as-confirmed (optimistic)
    paper_central = vec_excess(CENTRAL)  # realistic central, same cost as the live run
    rc = reconcile(live_exc, paper_central)  # execution MECHANICS drift (same cost)
    rc_cost = reconcile(paper_central, paper10)  # what realistic cost costs vs the promotion

    m_abs = compute_metrics(equity)
    m_exc = compute_metrics((1 + live_exc).cumprod(), periods_per_year=252)

    with (OUT / "reconcile.txt").open("w") as f:
        f.write(
            f"as_of={close.index[-1].date()}  book={BOOK}  central={CENTRAL:.0f}bps  AUM=${INITIAL_CASH:,.0f}\n"
        )
        f.write(
            f"paper-track ABS (long-only microcap, exec path): Sharpe {m_abs.sharpe:.2f} CAGR {m_abs.cagr:+.2%} MaxDD {m_abs.max_drawdown:.2%}\n"
        )
        f.write(f"paper-track EXCESS vs equal-weight microcap: Sharpe {m_exc.sharpe:.2f}\n")
        for k2, v in rc.summary().items():
            f.write(f"reconcile_execmech.{k2}={v:.4f}\n")
        for k2, v in rc_cost.summary().items():
            f.write(f"reconcile_cost_vs_promo.{k2}={v:.4f}\n")

    print(f"\n=== zz1000 paper-track (exec path @ {CENTRAL:.0f}bps, AUM ${INITIAL_CASH:,.0f}) ===")
    print(
        f"  ABS long-only: Sharpe {m_abs.sharpe:.2f}  CAGR {m_abs.cagr:+.2%}  MaxDD {m_abs.max_drawdown:.2%}"
    )
    print(f"  EXCESS vs eq-wt microcap: Sharpe {m_exc.sharpe:.2f}")
    print(
        "\n=== reconcile A: exec path vs vectorized (SAME central cost) -> execution mechanics ==="
    )
    print(
        f"  corr {rc.correlation:+.3f}  tracking-err {rc.tracking_error:.2%}/yr  "
        f"mean-drift {rc.mean_drift:+.2%}/yr  Sharpe decay {rc.sharpe_decay:+.2f}"
    )
    print("\n=== reconcile B: realistic central vs promoted 10bps -> what realistic cost costs ===")
    print(
        f"  paper(promoted@10bps) Sharpe {rc_cost.paper_sharpe:.2f}  "
        f"live(realistic@central) Sharpe {rc_cost.live_sharpe:.2f}  "
        f"decay {rc_cost.sharpe_decay:+.2f}  mean-drift {rc_cost.mean_drift:+.2%}/yr"
    )
    print(f"\nwrote {OUT}/reconcile.txt")


if __name__ == "__main__":
    main()
