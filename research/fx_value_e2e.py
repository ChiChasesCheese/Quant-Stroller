"""FX value (real-exchange-rate mean reversion) on G10 — uses the new fx.spot market.

The FX-momentum e2e REJECTed; momentum is the wrong FX factor. The documented FX factors
are carry and VALUE. Value here = spot deviation from a long-run level: currencies far
BELOW their multi-year mean are "cheap" (long), far above are "rich" (short) — a slow
mean reversion (Rogoff/PPP intuition) that is less arbitraged than liquid equity factors.
Computable from spot alone. Runs cross-sectionally through the gated chokepoint.

    uv run python research/fx_value_e2e.py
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

# G10 vs USD. xxxUSD=X are USD-per-foreign (keep); USDxxx=X are foreign-per-USD (invert).
DIRECT = ["EURUSD=X", "GBPUSD=X", "AUDUSD=X", "NZDUSD=X"]
INVERT = ["USDJPY=X", "USDCAD=X", "USDCHF=X", "USDSEK=X", "USDNOK=X"]
START, END = datetime(2010, 1, 1, tzinfo=UTC), datetime(2025, 12, 31, tzinfo=UTC)


def _foreign_in_usd() -> pd.DataFrame:
    src = YahooChartSource()
    cols: dict[str, pd.Series] = {}
    for code in DIRECT + INVERT:
        df = src.fetch_bars(Symbol(market="fx", kind="spot", code=code), START, END)
        if df.empty:
            continue
        s = df.set_index("ts")["close"]
        cols[code] = (1.0 / s) if code in INVERT else s  # all → value of the foreign ccy in USD
    return pd.DataFrame(cols).sort_index()


def fx_value(
    bundle: dict[str, pd.DataFrame], *, window: int = 756, frac: float = 0.3
) -> pd.DataFrame:
    log_p = np.log(bundle["close"])
    # below long-run mean → cheap → positive score → long
    score = -(log_p - log_p.rolling(window, min_periods=252).mean())
    k = max(1, int(score.notna().any().sum() * frac))
    top = (score.rank(axis=1, ascending=False) <= k).astype(float)
    bot = (score.rank(axis=1, ascending=True) <= k).astype(float)
    return (top / k - bot / k).where(score.notna().any(axis=1), 0.0).fillna(0.0)


def main() -> None:
    panel = _foreign_in_usd()
    print(f"FX panel: {panel.shape}  ({list(panel.columns)})")
    res = run_experiment(
        fx_value,
        {"close": panel},
        family="fx_value",
        lookback=756,
        holding=21,
        n_trials=3,
        ledger_root=LedgerRoot.canonical(),
        exp_id="fx_value_g10",
    )
    print("\n" + format_report(res))


if __name__ == "__main__":
    main()
