"""FX value on EMERGING-market FX — an independent confirmation of the G10 value lead.

G10 FX value (mean reversion to a 3yr level) was the session's best signal (Sharpe 0.60,
narrowly REJECT at DSR P=0.88). The disciplined next step is NOT more variants on the same
data (that inflates n_trials) but the SAME construction on a FRESH universe: if the value
effect also shows up on liquid floating EM currencies, that's independent evidence it's a
real factor, not G10-specific luck. Pegged / structurally-devaluing currencies are excluded
(value mean-reversion is a trap on a currency that only ever falls).

    uv run python research/fx_value_em_e2e.py
"""

from __future__ import annotations

from datetime import UTC, datetime

import numpy as np
import pandas as pd

from quant.backtest.report import format_report
from quant.core.symbols import Symbol
from quant.data.sources.yahoo_chart_src import YahooChartSource
from quant.experiment.harness import run_experiment
from quant.experiment.ledger import LedgerRoot

# Liquid, floating EM vs USD (all quoted USDxxx → invert to foreign-in-USD).
# Excluded: CNY/HKD (pegs/managed), TRY/ARS (hyper-devaluation = permanent "cheap" trap).
EM = [
    "USDMXN=X",
    "USDZAR=X",
    "USDBRL=X",
    "USDINR=X",
    "USDPLN=X",
    "USDHUF=X",
    "USDCLP=X",
    "USDCOP=X",
]
START, END = datetime(2010, 1, 1, tzinfo=UTC), datetime(2025, 12, 31, tzinfo=UTC)


def _foreign_in_usd() -> pd.DataFrame:
    src = YahooChartSource()
    cols: dict[str, pd.Series] = {}
    for code in EM:
        try:
            df = src.fetch_bars(Symbol(market="fx", kind="spot", code=code), START, END)
        except Exception:
            continue
        if not df.empty:
            cols[code] = 1.0 / df.set_index("ts")["close"]  # USDxxx → value of foreign ccy in USD
    return pd.DataFrame(cols).sort_index()


def fx_value(
    bundle: dict[str, pd.DataFrame], *, window: int = 756, frac: float = 0.3
) -> pd.DataFrame:
    log_p = np.log(bundle["close"])
    score = -(log_p - log_p.rolling(window, min_periods=252).mean())  # below mean → cheap → long
    k = max(1, int(score.notna().any().sum() * frac))
    top = (score.rank(axis=1, ascending=False) <= k).astype(float)
    bot = (score.rank(axis=1, ascending=True) <= k).astype(float)
    return (top / k - bot / k).where(score.notna().any(axis=1), 0.0).fillna(0.0)


def main() -> None:
    panel = _foreign_in_usd()
    # EM FX has corrupt-tick risk on thin days — drop names that ever jump >40% in a day
    bad = panel.pct_change(fill_method=None).abs().max() > 0.4
    panel = panel.loc[:, ~bad]
    print(f"EM FX panel: {panel.shape}  ({list(panel.columns)})  dropped {int(bad.sum())} jumpy")
    res = run_experiment(
        fx_value,
        {"close": panel},
        family="fx_value_em",
        lookback=756,
        holding=21,
        n_trials=2,
        ledger_root=LedgerRoot.canonical(),
        exp_id="fx_value_em",
    )
    print("\n" + format_report(res))
    print("\n(独立确认:若 EM 也正,则 G10 FX value 不是单一 universe 的运气。)")


if __name__ == "__main__":
    main()
