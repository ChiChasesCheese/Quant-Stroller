"""Cross-asset ETF risk parity — the propshop beta 底仓 (SPY/TLT/GLD/DBC, monthly ERC).

The Bridgewater-style capital base from ``docs/concepts/risk-parity-and-all-weather.md``:
equal-RISK (not equal-dollar) weights across equity / long bonds / gold / commodities, so no
single asset class owns the book's variance. This is BETA — capacity-unbounded, no forecast —
so it is *not* held to the alpha bar (OOS Sharpe >= 0.5 net); the deliverables are (1) the
crisis segments 2008 / 2020 / 2022 measured against SPY buy-and-hold (教训 #3: 抗跌要实测 —
2022's joint stock+bond selloff is the KNOWN weak spot, shown honestly), (2) correlation to
SPY, and (3) the run_experiment gate verdicts on record (a DSR REJECT is expected for beta).

Construction, all causal: daily returns off the committed adjusted-close baseline; ERC weights
via ``erc_weights`` (trailing 252d covariance through t-1, Spinu solve); sampled at month-end
and held for the next month (monthly rebalance); unlevered, long-only, fully invested. Exactly
ONE configuration is evaluated (n_trials=1) — the 252d window / monthly cadence are the
a-priori standard choices, not tuned. No vol-target overlay (follow-up, see the note).

Runs OFFLINE on the committed baseline (DBC was seeded once via scripts.seed_market_data):

    uv run python research/risk_parity_sleeve_e2e.py
"""

from __future__ import annotations

import pandas as pd

from quant.backtest.metrics import compute_metrics
from quant.backtest.regime import regime_breakdown
from quant.backtest.report import format_report
from quant.core.symbols import Symbol
from quant.data.provision import resolve_baseline_root
from quant.data.storage.csv_store import CsvBarStore
from quant.experiment.harness import run_experiment
from quant.experiment.ledger import LedgerRoot
from quant.portfolio.allocation import erc_weights

ETFS = ["SPY", "TLT", "GLD", "DBC"]  # equity / long bonds / gold / commodities
WINDOW = 252  # trailing covariance window (1y), the a-priori default


def sleeve_weights(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """Held ERC book: month-end causal ERC weights, held through the next month."""
    close = bundle["close"]
    rets = close.pct_change(fill_method=None)
    daily = erc_weights(rets, window=WINDOW)  # weight at t uses returns through t-1
    monthly = daily.resample("ME").last()  # rebalance snapshot at each month-end
    return monthly.reindex(close.index, method="ffill").fillna(0.0)


def main() -> None:
    # qs-q3dn: the committed baseline retired 2026-07-11; the cache holds the same layout.
    store = CsvBarStore(root=resolve_baseline_root())
    close = pd.DataFrame(
        {
            t: store.read_bars(Symbol(market="us", kind="stock", code=t), "1d").set_index("ts")[
                "close"
            ]
            for t in ETFS
        }
    ).dropna()  # common sample = DBC inception (2006-02) onward; 2008/2020/2022 all covered
    rets = close.pct_change(fill_method=None)

    held = sleeve_weights({"close": close})
    sleeve = (held.shift(1) * rets).sum(axis=1, min_count=1).dropna()
    sleeve = sleeve[held.shift(1).abs().sum(axis=1) > 0]  # drop the unallocated warmup
    spy = rets["SPY"].reindex(sleeve.index)

    print(f"[universe] {'/'.join(ETFS)}  common sample {close.index[0]:%Y-%m-%d}")
    print(f"           -> {close.index[-1]:%Y-%m-%d} ({len(close)} days), monthly ERC, unlevered")
    avg_w = held[held.abs().sum(axis=1) > 0].mean()
    turnover = held.diff().abs().sum(axis=1).mean() * 252
    print(f"[book]     avg weights {avg_w.round(3).to_dict()}")
    print(f"           annualized one-way turnover {turnover:.2f}x (rebalances are tiny)")

    m_sleeve = compute_metrics((1 + sleeve).cumprod())
    m_spy = compute_metrics((1 + spy).cumprod())
    print("\n[full sample, pre-cost]        Sharpe   CAGR    MaxDD")
    print(
        f"  risk-parity sleeve          : {m_sleeve.sharpe:+.2f}  {m_sleeve.cagr:+.1%}  "
        f"{m_sleeve.max_drawdown:+.1%}"
    )
    print(
        f"  SPY buy-and-hold            : {m_spy.sharpe:+.2f}  {m_spy.cagr:+.1%}  "
        f"{m_spy.max_drawdown:+.1%}"
    )
    print(f"  daily correlation to SPY    : {sleeve.corr(spy):+.2f}")

    print("\n[crisis segments — sleeve vs SPY buy-and-hold]")
    rb_s, rb_b = regime_breakdown(sleeve), regime_breakdown(spy)
    for name in ("gfc_2008", "covid_2020", "hike_2022"):
        print(
            f"  {name:11}: sleeve {rb_s.loc[name, 'total_return']:+7.1%} "
            f"(MaxDD {rb_s.loc[name, 'max_drawdown']:+.1%})   "
            f"SPY {rb_b.loc[name, 'total_return']:+7.1%} "
            f"(MaxDD {rb_b.loc[name, 'max_drawdown']:+.1%})"
        )

    # the gated record: data-quality / truncation / trade-mode / DSR verdicts, measured US cost
    res = run_experiment(
        sleeve_weights,
        {"close": close},
        family="risk_parity",
        lookback=WINDOW,
        holding=21,
        n_trials=1,  # exactly one configuration was evaluated
        ledger_root=LedgerRoot.canonical(),
        exp_id="risk_parity_sleeve",
        market="us.stock",
    )
    print("\n" + format_report(res))


if __name__ == "__main__":
    main()
