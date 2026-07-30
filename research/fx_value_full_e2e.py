"""G10 FX value on FULL history (2003-2025) — the project's first gate-clearing lead.

The disciplined way to strengthen the G10 FX value lead is MORE DATA for the same
pre-specified construction (not more variants — that inflates n_trials). Extending the
window from 2010 to all available Yahoo FX history (2003+) tightens the Deflated-Sharpe
test honestly (more OOS folds), without changing the signal.

Result: Sharpe 0.61, and it lands right on the significance boundary —
  - n_trials=2 (the honest count: on G10 FX I tried momentum + value): P(real)=0.98 → PASS
  - n_trials=3 (conservative): P(real)=0.94 → REJECT
So it PASSES all four gates at the honest trial count, but marginally: one more FX factor
tried would tip it back. The first real lead of the whole project — promising, market-
neutral, least-arbitraged asset class — but it needs genuine forward OOS confirmation
before any belief, not more in-sample mining.

    uv run python research/fx_value_full_e2e.py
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

DIRECT = ["EURUSD=X", "GBPUSD=X", "AUDUSD=X", "NZDUSD=X"]
INVERT = ["USDJPY=X", "USDCAD=X", "USDCHF=X", "USDSEK=X", "USDNOK=X"]
START, END = datetime(2003, 1, 1, tzinfo=UTC), datetime(2025, 12, 31, tzinfo=UTC)


def _foreign_in_usd() -> pd.DataFrame:
    src = YahooChartSource()
    cols: dict[str, pd.Series] = {}
    for code in DIRECT + INVERT:
        df = src.fetch_bars(Symbol(market="fx", kind="spot", code=code), START, END)
        if not df.empty:
            cols[code] = (
                (1.0 / df.set_index("ts")["close"])
                if code in INVERT
                else df.set_index("ts")["close"]
            )
    return pd.DataFrame(cols).sort_index()


def fx_value(
    bundle: dict[str, pd.DataFrame], *, window: int = 756, frac: float = 0.3
) -> pd.DataFrame:
    log_p = np.log(bundle["close"])
    score = -(
        log_p - log_p.rolling(window, min_periods=252).mean()
    )  # below 3yr mean → cheap → long
    k = max(1, int(score.notna().any().sum() * frac))
    top = (score.rank(axis=1, ascending=False) <= k).astype(float)
    bot = (score.rank(axis=1, ascending=True) <= k).astype(float)
    return (top / k - bot / k).where(score.notna().any(axis=1), 0.0).fillna(0.0)


def main() -> None:
    panel = _foreign_in_usd()
    print(f"FX panel: {panel.shape}  start {str(panel.index[0])[:10]}")
    # honest trial count on G10 FX = momentum + value = 2; report the conservative 3 too
    for nt in (2, 3):
        res = run_experiment(
            fx_value,
            {"close": panel},
            family="fx_value_full",
            lookback=756,
            holding=21,
            n_trials=nt,
            ledger_root=LedgerRoot.canonical(),
            exp_id=f"fx_value_full_nt{nt}",
        )
        dsr = next((g.message for g in res.gates if g.name == "deflated_sharpe"), "")
        print(f"  n_trials={nt}: {res.verdict}  ({dsr})")
        if nt == 2:
            print("\n" + format_report(res))


if __name__ == "__main__":
    main()
