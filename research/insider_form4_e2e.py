"""SEC Form 4 insider net-buyer ratio — gated cross-sectional experiment (family insider_form4).

Signal (pre-registered, Lakonishok-Lee 2001 / Cohen-Malloy-Pomorski 2012): at each
month-end t, per ticker, the trailing-6-month net buyer ratio
(#net-buying insiders - #net-selling) / (#insiders trading), counting only
open-market P/S trades PUBLICLY FILED strictly before t (PIT anchor =
filing_date, the EDGAR acceptance date — aligning on transaction_date is
lookahead). Books: long names with ratio > 0; L/S adds a short leg on ratio < 0
(equal-weight legs, dollar-neutral). Monthly rebalance, held one month.

Pre-registered trial budget: 3 runs of this direction, n_trials=1 each — the
cumulative-DSR gate charges the family with all of them via the ledger:
  1. insider_form4_ls_cmp — L/S, routine traders dropped (CMP filter)   [primary]
  2. insider_form4_lo_cmp — long-only, routine traders dropped
  3. insider_form4_ls_raw — L/S, no routine filter                       [diagnostic]

Data: quarterly SEC insider-transaction archive (scripts/form4_archive.py →
data/insider/form4.parquet, contract us.insider_form4) x the 90-name baseline
bars replica (.baseline_cache, EODHD adjusted close). Costs: measured us.stock
"central" scenario. REJECT is a result, not a failure.

    uv run python research/insider_form4_e2e.py
"""

from __future__ import annotations

import json

import numpy as np
import pandas as pd
import yaml

from quant.backtest.engine import SignalFn
from quant.backtest.report import format_report
from quant.config import PROJECT_ROOT
from quant.core.symbols import Symbol
from quant.data.insider.pit import apply_amendments, drop_routine_trades, net_buyer_ratio
from quant.data.insider.store import InsiderStore
from quant.data.storage.csv_store import CsvBarStore
from quant.experiment.harness import run_experiment
from quant.experiment.ledger import LedgerRoot

LEDGER = LedgerRoot.canonical()
WINDOW_MONTHS = 6


def baseline_close_panel() -> pd.DataFrame:
    spec = yaml.safe_load((PROJECT_ROOT / "config" / "baseline_universe.yaml").read_text())
    tickers = [str(row["code"]) for row in spec["universe"]]
    store = CsvBarStore()
    cols: dict[str, pd.Series] = {}
    for t in tickers:
        df = store.read_bars(Symbol(market="us", kind="stock", code=t), "1d")
        if not df.empty:
            cols[t] = df.set_index("ts")["close"]
    return pd.DataFrame(cols).sort_index()


def monthly_ratio_daily(records: pd.DataFrame, close: pd.DataFrame) -> pd.DataFrame:
    """Month-end net-buyer-ratio panel, forward-filled onto the daily close index."""
    month_ends = pd.DatetimeIndex(
        close.index.to_series().groupby([close.index.year, close.index.month]).last()
    )
    ratio_m = net_buyer_ratio(records, month_ends, window_months=WINDOW_MONTHS)
    return ratio_m.reindex(close.index).ffill().fillna(0.0)


def signal_from_ratio(ratio_daily: pd.DataFrame, *, long_only: bool) -> SignalFn:
    def fn(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
        close = bundle["close"]
        r = ratio_daily.reindex(index=close.index, columns=close.columns).fillna(0.0)
        r = r.where(close.notna(), 0.0)  # only tradeable names
        longs = (r > 0).astype(float)
        lw = longs.div(longs.sum(axis=1).replace(0.0, np.nan), axis=0).fillna(0.0)
        if long_only:
            return lw
        shorts = (r < 0).astype(float)
        sw = shorts.div(shorts.sum(axis=1).replace(0.0, np.nan), axis=0).fillna(0.0)
        return 0.5 * lw - 0.5 * sw

    return fn


def main() -> None:
    close = baseline_close_panel()
    records = apply_amendments(InsiderStore().read())
    ps = records[records["code"].isin({"P", "S"})]
    cmp_records = drop_routine_trades(records)
    cmp_ps = cmp_records[cmp_records["code"].isin({"P", "S"})]
    print(
        f"close panel {close.shape}; form4 rows {len(records)} "
        f"({records['ticker'].nunique()} tickers, filings "
        f"{records['filing_date'].min().date()} → {records['filing_date'].max().date()}); "
        f"P/S rows {len(ps)} → {len(cmp_ps)} after CMP routine filter "
        f"(-{len(ps) - len(cmp_ps)} rows, {1 - len(cmp_ps) / len(ps):.1%})"
    )

    ratio_cmp = monthly_ratio_daily(cmp_records, close)
    ratio_raw = monthly_ratio_daily(records, close)
    both = ratio_cmp.stack().to_frame("cmp").join(ratio_raw.stack().to_frame("raw")).dropna()
    active = both[(both["cmp"] != 0) | (both["raw"] != 0)]
    print(
        f"signal corr(cmp, raw) on active cells: {active['cmp'].corr(active['raw']):.3f} "
        f"({len(active)} active date x ticker cells)"
    )

    runs = [
        ("insider_form4_ls_cmp", ratio_cmp, False),
        ("insider_form4_lo_cmp", ratio_cmp, True),
        ("insider_form4_ls_raw", ratio_raw, False),
    ]
    out: dict[str, dict[str, object]] = {}
    for exp_id, ratio, long_only in runs:
        res = run_experiment(
            signal_from_ratio(ratio, long_only=long_only),
            {"close": close},
            family="insider_form4",
            lookback=WINDOW_MONTHS * 21,
            holding=21,
            n_trials=1,
            ledger_root=LEDGER,
            market="us.stock",
            cost_scenario="central",
            exp_id=exp_id,
        )
        blocked = [g.name for g in res.gates if g.severity.value == "fail"]
        # beta diagnostic: a long-only book in 90 mega caps that merely tracks the
        # market would "pass" on beta, not on insider information — report the
        # correlation of the gated OOS returns with the equal-weight universe
        oos = res.detail["oos_returns"]
        mkt = close.pct_change(fill_method=None).mean(axis=1).reindex(oos.index)
        out[exp_id] = {
            "verdict": res.verdict,
            "sharpe": round(res.sharpe, 3),
            "blocked_by": blocked,
            "dsr_prob": round(
                float(next(g for g in res.gates if g.name == "deflated_sharpe").detail["prob"]), 3
            ),
            "corr_vs_ew_market": round(float(oos.corr(mkt)), 3),
        }
        print(f"\n=== {exp_id} ===\n{format_report(res)}")

    print("\n" + json.dumps(out, indent=2))


if __name__ == "__main__":
    main()
