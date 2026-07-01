"""Multi-asset combination — the answer to 'every single factor REJECTs'.

The 5-market fan-out found every naive single factor fails the deflated-Sharpe gate. But several
had positive Sharpes in DIFFERENT asset classes (US low-vol, A-share & crypto & commodity
momentum) — structurally low-correlated. The textbook move is to stop judging factors in
isolation and COMBINE the weak-but-real, low-correlated sleeves into a diversified portfolio: if
they are uncorrelated, the ensemble Sharpe ~ avg * sqrt(N) and may clear the bar even though no
single sleeve does. This script builds each sleeve's monthly return stream, prints the correlation
matrix (the make-or-break test), risk-parity-combines them, and gates the COMBINED book.

    scripts/fornax 'python research/multi_asset_combo_e2e.py'

Honest: combination only helps if the sleeves are real-but-uncorrelated, not pure noise. FX value
(0.08, ~noise) is dropped. n_trials counts the sleeves tried.
"""

from __future__ import annotations

import os
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd

from quant.alpha.cross_section import low_vol_long, monthly_long
from quant.backtest.metrics import compute_metrics
from quant.core.symbols import Symbol
from quant.experiment.gates import deflated_sharpe_gate
from quant.portfolio.construction import risk_parity

START = datetime(2005, 1, 1, tzinfo=UTC)
END = datetime(2026, 6, 30, tzinfo=UTC)


def _monthly(daily_ret: pd.Series) -> pd.Series:
    """Daily strategy return -> monthly compound return (month-end indexed)."""
    return (1 + daily_ret.fillna(0.0)).resample("ME").prod() - 1


def _ls_weights(score: pd.DataFrame, frac: float = 0.3) -> pd.DataFrame:
    """Dollar-neutral L/S monthly weights (long top, short bottom quantile)."""
    return monthly_long(score, frac=frac, ascending=False) - monthly_long(
        score, frac=frac, ascending=True
    )


def _ret(weights: pd.DataFrame, close: pd.DataFrame, fee_bps: float) -> pd.Series:
    rets = close.pct_change(fill_method=None)
    cost = weights.diff().abs().sum(axis=1) * fee_bps / 1e4
    return (weights.shift(1) * rets).sum(axis=1) - cost


# ----------------------------- sleeve builders (each -> monthly return Series) -----------------------------
def sleeve_us_lowvol() -> pd.Series:
    from quant.data.ingest import load_bars
    from quant.data.storage.csv_store import CsvBarStore

    syms = [
        "SPY",
        "QQQ",
        "IWM",
        "DIA",
        "XLB",
        "XLE",
        "XLF",
        "XLI",
        "XLK",
        "XLP",
        "XLU",
        "XLV",
        "XLY",
        "AAPL",
        "MSFT",
        "JPM",
        "NVDA",
        "GOOGL",
        "AMZN",
        "META",
        "XOM",
        "JNJ",
        "V",
        "TLT",
        "GLD",
    ]
    store = CsvBarStore()
    cols = {}
    for s in syms:
        df = load_bars(Symbol.parse(f"us.stock.{s}"), START, END, store=store)
        if not df.empty:
            cols[s] = df.set_index("ts")["close"]
    close = pd.DataFrame(cols).sort_index()
    w = low_vol_long(close, lookback=60, frac=0.3)
    return _monthly(_ret(w, close, fee_bps=5.0))


def sleeve_cn_momentum() -> pd.Series:
    from quant.core.market_structure import MarketStructure
    from quant.data.cn_ashare import cn_panel

    close = cn_panel("hs300+zz500").close
    score = close.shift(20).pct_change(220, fill_method=None)  # 12-1 momentum
    w = MarketStructure.from_market("cn.stock").enforce(
        monthly_long(score, frac=0.2, ascending=False), close
    )
    return _monthly(_ret(w, close, fee_bps=10.0))


def sleeve_crypto_momentum() -> pd.Series:
    from quant.data.sources.ccxt_src import CCXTSource

    src = CCXTSource(exchange="coinbase")
    cols = {}
    for code in [
        "BTC/USD",
        "ETH/USD",
        "SOL/USD",
        "ADA/USD",
        "DOGE/USD",
        "AVAX/USD",
        "LINK/USD",
        "LTC/USD",
        "DOT/USD",
    ]:
        try:
            df = src.fetch_bars(
                Symbol(market="crypto", kind="spot", code=code),
                datetime(2021, 1, 1, tzinfo=UTC),
                END,
            )
        except Exception:
            continue
        if len(df) > 60:
            cols[code] = df.set_index("ts")["close"]
    close = pd.DataFrame(cols).sort_index()
    score = close.pct_change(30, fill_method=None)
    return _monthly(_ret(_ls_weights(score, frac=0.33), close, fee_bps=10.0))


def sleeve_commodity_momentum() -> pd.Series:
    base = (
        Path(os.environ.get("CN_DATASET", str(Path.home() / "dataset" / "cn_stock"))).parent
        / "commodities"
    )
    keep = [
        "ALUMINUM",
        "COPPER",
        "COAL_AU",
        "LNG_ASIA",
        "NATGAS_EU",
        "URANIUM",
        "CORN",
        "WHEAT",
        "COFFEE_MILD_ARABICA",
        "COFFEE_ROBUSTAS",
        "COTTON",
        "SUGAR",
    ]
    cols = {}
    for name in keep:
        fp = base / f"{name}.parquet"
        if not fp.exists():
            continue
        df = pd.read_parquet(fp)
        vals = (df["value"] if "value" in df.columns else df.iloc[:, 0]).to_numpy()
        idx = pd.to_datetime(df["date"] if "date" in df.columns else df.index, utc=True)
        cols[name] = pd.Series(vals, index=idx).sort_index()
    close = pd.DataFrame(cols).sort_index()
    score = close.pct_change(12, fill_method=None)  # already monthly
    w = _ls_weights(score, frac=0.33)
    rets = close.pct_change(fill_method=None)
    return ((w.shift(1) * rets).sum(axis=1) - w.diff().abs().sum(axis=1) * 10 / 1e4).dropna()


def _combo(rmat: pd.DataFrame, names: list[str], label: str) -> None:
    sub = rmat[names].dropna()
    if len(sub) < 24:
        print(f"\n[{label}] only {len(sub)} months overlap — skipped")
        return
    cov = sub.cov()
    w = risk_parity(cov)
    port = (sub * w).sum(axis=1)
    m = compute_metrics((1 + port).cumprod(), periods_per_year=12)
    g = deflated_sharpe_gate(port, n_trials=len(names), periods_per_year=12)
    best = max(
        names, key=lambda n: compute_metrics((1 + sub[n]).cumprod(), periods_per_year=12).sharpe
    )
    bm = compute_metrics((1 + sub[best]).cumprod(), periods_per_year=12).sharpe
    print(
        f"\n[{label}] {sub.index.min()} -> {sub.index.max()} ({len(sub)} months), sleeves={names}"
    )
    print(f"  risk-parity weights: {dict(zip(names, w.round(2), strict=False))}")
    print(
        f"  COMBINED  Sharpe {m.sharpe:.2f} | CAGR {100 * m.summary().get('cagr', 0):.1f}% | MaxDD {100 * m.max_drawdown:.1f}% "
        f"| best single sleeve {bm:.2f}"
    )
    print(f"  DSR gate: {g.severity} ({g.message})")


def main() -> None:
    builders = {
        "us_lowvol": sleeve_us_lowvol,
        "cn_momentum": sleeve_cn_momentum,
        "crypto_momentum": sleeve_crypto_momentum,
        "commodity_momentum": sleeve_commodity_momentum,
    }
    series = {}
    for name, fn in builders.items():
        try:
            s = fn()
            idx = pd.DatetimeIndex(s.index)  # align everything by CALENDAR MONTH (sleeves have
            if idx.tz is not None:  # different day-of-month stamps: ME month-end vs raw monthly)
                idx = idx.tz_localize(None)
            s.index = idx.to_period("M")
            s = s[~s.index.duplicated(keep="last")]
            series[name] = s
            sm = compute_metrics((1 + s).cumprod(), periods_per_year=12)
            print(f"sleeve {name:<20} {len(s)} months  standalone Sharpe {sm.sharpe:.2f}")
        except Exception as e:
            print(f"sleeve {name:<20} FAILED: {type(e).__name__}: {e}")

    rmat = pd.DataFrame(series)
    print("\n=== correlation matrix (the make-or-break test — want low rho) ===")
    print(rmat.corr().round(2).to_string())

    _combo(rmat, list(rmat.columns), "ALL sleeves (overlap)")
    long_window = [
        c for c in rmat.columns if c != "crypto_momentum"
    ]  # crypto = short-window binder
    _combo(rmat, long_window, "ex-crypto (longer window)")


if __name__ == "__main__":
    main()
