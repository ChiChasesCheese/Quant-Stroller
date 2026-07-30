"""G10 FX value + carry combined — the textbook FX two-factor book.

Value (mean reversion) and carry (rate differential) are THE two documented FX factors,
and we measured they have OPPOSITE crisis behavior (value COVID +2.34, carry -0.22) — i.e.
they're orthogonal and value hedges carry's crash. The canonical FX strategy runs BOTH.
This combines them by equal-weighting their cross-sectional z-scores (no fitted weights →
no extra overfitting beyond the two pre-specified, known-sign factors) and runs it on the
carry total-return index.

Honesty: this is the 4th G10-FX construction (momentum, value, carry, value+carry), so it
is run at n_trials=4 — the multiple-testing bar rises accordingly. A combo that clears the
gates at n_trials=4 is a robust result; if not, it's honest.

    uv run python research/fx_value_carry_e2e.py
"""

from __future__ import annotations

import io
from datetime import UTC, datetime

import numpy as np
import pandas as pd
import requests

from quant.alpha.features import cs_zscore
from quant.backtest.report import format_report
from quant.core.symbols import Symbol
from quant.data.sources.yahoo_chart_src import YahooChartSource
from quant.experiment.harness import run_experiment
from quant.experiment.ledger import LedgerRoot

DIRECT = ["EURUSD=X", "GBPUSD=X", "AUDUSD=X", "NZDUSD=X"]
INVERT = ["USDJPY=X", "USDCAD=X", "USDCHF=X", "USDSEK=X", "USDNOK=X"]
RATE = {
    "EURUSD=X": "IR3TIB01EZM156N",
    "GBPUSD=X": "IR3TIB01GBM156N",
    "AUDUSD=X": "IR3TIB01AUM156N",
    "NZDUSD=X": "IR3TIB01NZM156N",
    "USDJPY=X": "IR3TIB01JPM156N",
    "USDCAD=X": "IR3TIB01CAM156N",
    "USDCHF=X": "IR3TIB01CHM156N",
    "USDSEK=X": "IR3TIB01SEM156N",
    "USDNOK=X": "IR3TIB01NOM156N",
}
START, END = datetime(2003, 1, 1, tzinfo=UTC), datetime(2025, 12, 31, tzinfo=UTC)
SNB_LO, SNB_HI = pd.Timestamp("2011-09-01", tz="UTC"), pd.Timestamp("2015-02-28", tz="UTC")


def _fred(series_id: str) -> pd.Series:
    txt = requests.get(
        f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={series_id}", timeout=20
    ).text
    df = pd.read_csv(io.StringIO(txt))
    df.columns = ["date", "value"]
    df["date"] = pd.to_datetime(df["date"], utc=True)
    df["value"] = pd.to_numeric(df["value"], errors="coerce")
    return df.dropna().set_index("date")["value"]


def value_carry(bundle: dict[str, pd.DataFrame], *, frac: float = 0.3) -> pd.DataFrame:
    score = (cs_zscore(bundle["value"]) + cs_zscore(bundle["rate"])) / 2.0  # equal-weight z
    k = max(1, int(score.notna().any().sum() * frac))
    top = (score.rank(axis=1, ascending=False) <= k).astype(float)
    bot = (score.rank(axis=1, ascending=True) <= k).astype(float)
    return (top / k - bot / k).where(score.notna().any(axis=1), 0.0).fillna(0.0)


def main() -> None:
    src = YahooChartSource()
    spot: dict[str, pd.Series] = {}
    for code in DIRECT + INVERT:
        df = src.fetch_bars(Symbol(market="fx", kind="spot", code=code), START, END)
        if not df.empty:
            s = df.set_index("ts")["close"]
            spot[code] = (1.0 / s) if code in INVERT else s
    px = pd.DataFrame(spot).sort_index()
    rate = pd.DataFrame(
        {c: _fred(RATE[c]).reindex(px.index, method="ffill") for c in px.columns}, index=px.index
    ).shift(21)
    chf = "USDCHF=X"
    if chf in px.columns:
        mask = (px.index >= SNB_LO) & (px.index <= SNB_HI)
        px.loc[mask, chf] = np.nan
        rate.loc[mask, chf] = np.nan

    tr = px * (1.0 + rate / 100.0 / 252.0).fillna(1.0).cumprod()  # carry total-return index
    log_p = np.log(px)
    value = -(log_p - log_p.rolling(756, min_periods=252).mean())  # cheap (below 3yr mean) → +
    print(f"panel {tr.shape}")

    res = run_experiment(
        value_carry,
        {"close": tr, "value": value, "rate": rate},
        family="fx_value_carry",
        lookback=756,
        holding=21,
        n_trials=4,
        ledger_root=LedgerRoot.canonical(),
        exp_id="fx_value_carry",
    )
    print("\n" + format_report(res))


if __name__ == "__main__":
    main()
