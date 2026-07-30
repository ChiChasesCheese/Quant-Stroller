"""G10 FX carry (real rates) — long high-yield currencies, short low-yield.

The classic carry trade: high-interest-rate currencies pay you the rate differential
("carry"), at the cost of crash risk ("pennies in front of a steamroller"). The backlog
flagged the blocker as "no rate table" — solved here with FRED's free OECD 3-month
interbank rates (IR3TIB01..., no API key). We build a TOTAL-RETURN index per currency
(spot in USD x accumulated interest) so the backtest captures the carry, not just spot.

Discipline / data hygiene:
- Rates are LAGGED ~1 month (publication lag) so the signal is causal.
- The CHF is excluded during the SNB EUR/CHF floor (2011-09 .. 2015-02): the cap + the
  2015 un-peg shock are exactly the kind of managed/jump artifact to keep out.
- n_trials reflects the G10-FX factor search so far (momentum + value + carry = 3) — the
  honest multiple-testing count.

    uv run python research/fx_carry_e2e.py
"""

from __future__ import annotations

import io
from datetime import UTC, datetime

import numpy as np
import pandas as pd
import requests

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


def main() -> None:
    src = YahooChartSource()
    spot: dict[str, pd.Series] = {}
    for code in DIRECT + INVERT:
        df = src.fetch_bars(Symbol(market="fx", kind="spot", code=code), START, END)
        if not df.empty:
            s = df.set_index("ts")["close"]
            spot[code] = (1.0 / s) if code in INVERT else s  # foreign currency value in USD
    px = pd.DataFrame(spot).sort_index()

    # short rates → daily panel, forward-filled, then LAGGED ~1 month for publication causality
    rate = pd.DataFrame(
        {c: _fred(RATE[c]).reindex(px.index, method="ffill") for c in px.columns}, index=px.index
    ).shift(21)

    # exclude CHF during the SNB EUR/CHF floor window (managed + 2015 un-peg shock)
    chf = "USDCHF=X"
    if chf in px.columns:
        mask = (px.index >= SNB_LO) & (px.index <= SNB_HI)
        px.loc[mask, chf] = np.nan
        rate.loc[mask, chf] = np.nan

    # total-return index = spot x accumulated interest (so the backtest captures the carry).
    # NaN carry (pre-rate / masked) → factor 1.0 (no accrual that day), NOT 0.
    tr = px * (1.0 + rate / 100.0 / 252.0).fillna(1.0).cumprod()
    print(f"panel {tr.shape}  rates {[RATE[c] for c in px.columns]}")

    def carry(bundle: dict[str, pd.DataFrame], *, frac: float = 0.3) -> pd.DataFrame:
        r = bundle["rate"]
        k = max(1, int(r.notna().any().sum() * frac))
        top = (r.rank(axis=1, ascending=False) <= k).astype(float)  # high rate → long
        bot = (r.rank(axis=1, ascending=True) <= k).astype(float)  # low rate → short
        return (top / k - bot / k).where(r.notna().any(axis=1), 0.0).fillna(0.0)

    res = run_experiment(
        carry,
        {"close": tr, "rate": rate},
        family="fx_carry",
        lookback=21,
        holding=21,
        n_trials=3,
        ledger_root=LedgerRoot.canonical(),
        exp_id="fx_carry_g10",
    )
    print("\n" + format_report(res))


if __name__ == "__main__":
    main()
