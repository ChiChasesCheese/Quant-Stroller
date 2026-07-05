"""Cross-asset risk-parity sleeve (BACKLOG 高优先 #3b) — SPY/TLT/GLD ERC, gated + regime-tested.

Positioning: a BETA floor for idle propshop capital (unlimited capacity, small-book
executable, low correlation to the alpha pods) — NOT an alpha. Per the backlog's own rules
(lesson #3: 抗跌要实测), the known weak spot must be measured, not asserted: risk parity
leans on low bond vol; a 2022-style stocks+bonds double drawdown is its pain trade. So the
three crisis windows are printed explicitly alongside the gated OOS stats.

Zero-network: reads the committed ``market_data/`` baseline. Weights come from the
just-landed :func:`quant.portfolio.allocation.erc_weights` (causal, lagged) — dogfooding.

Run:
    uv run python research/risk_parity_sleeve_e2e.py
"""

from __future__ import annotations

import tempfile
import warnings
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd

from quant.backtest.metrics import compute_metrics
from quant.core.symbols import Symbol
from quant.data.ingest import load_bars
from quant.data.storage.csv_store import CsvBarStore
from quant.experiment.harness import run_experiment
from quant.portfolio.allocation import erc_weights

ASSETS = ["SPY", "TLT", "GLD"]  # stocks / long bonds / gold (DBC not committed; noted)
WINDOW = 126  # ~6m trailing covariance for ERC
START, END = datetime(2005, 1, 1, tzinfo=UTC), datetime(2026, 5, 31, tzinfo=UTC)
CRISES = {
    "2008 GFC (08-09~09-03)": ("2008-09-01", "2009-03-31"),
    "2020 COVID (02~04)": ("2020-02-01", "2020-04-30"),
    "2022 双杀 (01~12)": ("2022-01-01", "2022-12-31"),
}


def main() -> None:
    warnings.filterwarnings("ignore")
    store = CsvBarStore()
    close = pd.concat(
        {
            t: load_bars(Symbol.parse(f"us.stock.{t}"), START, END, store=store).set_index("ts")[
                "close"
            ]
            for t in ASSETS
        },
        axis=1,
    ).dropna()
    rets = close.pct_change(fill_method=None)
    print(f"panel {close.shape}  {close.index[0].date()} -> {close.index[-1].date()}")

    def rp_signal(b: dict[str, pd.DataFrame]) -> pd.DataFrame:
        return erc_weights(b["close"].pct_change(fill_method=None), window=WINDOW).fillna(0.0)

    with tempfile.TemporaryDirectory() as d:
        res = run_experiment(
            rp_signal,
            {"close": close},
            family="rp_sleeve_spy_tlt_gld",
            lookback=WINDOW,
            holding=21,
            n_trials=2,  # this config + the implicit "equal-weight would also have been tried"
            ledger_root=Path(d),
            fee_bps=2.0,  # liquid ETFs, taker
            market="us.stock",
        )
    print(f"\ngated OOS: verdict={res.verdict}  Sharpe={res.sharpe:.2f}")
    for g in res.gates:
        print(f"  gate {g.name:24s} {g.severity.value}")

    # full-sample descriptive (not the gated number): sleeve vs SPY buy & hold
    w = rp_signal({"close": close})
    sleeve = (w.shift(1) * rets).sum(axis=1, min_count=1).dropna()
    spy = rets["SPY"].reindex(sleeve.index)
    m_sleeve = compute_metrics((1 + sleeve).cumprod(), periods_per_year=252)
    m_spy = compute_metrics((1 + spy.fillna(0)).cumprod(), periods_per_year=252)
    corr = float(sleeve.corr(spy))
    print("\nfull-sample (descriptive, net 0bps):")
    print(
        f"  sleeve: Sharpe {m_sleeve.sharpe:.2f}  MaxDD {m_sleeve.max_drawdown:+.1%}   "
        f"SPY B&H: Sharpe {m_spy.sharpe:.2f}  MaxDD {m_spy.max_drawdown:+.1%}   corr(SPY)={corr:+.2f}"
    )

    print("\ncrisis windows (total return, sleeve vs SPY):  [lesson #3: measure, don't assert]")
    for name, (a, b) in CRISES.items():
        sl = sleeve.loc[a:b]
        sp = spy.loc[a:b]
        print(f"  {name:26s} sleeve {(1 + sl).prod() - 1:+7.1%}   SPY {(1 + sp).prod() - 1:+7.1%}")
    print("\nNOTE: no commodities leg (DBC not in the committed baseline) — 3-asset version.")


if __name__ == "__main__":
    main()
