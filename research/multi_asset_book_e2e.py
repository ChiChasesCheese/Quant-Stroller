"""Multi-asset book — top-fund-style: risk-parity over ORTHOGONAL sleeves + a trend overlay + vol-target.

The single-factor scan REJECTed everything; the first combination (3 long-biased cross-sectional
sleeves) lifted Sharpe to 0.83 but stayed DSR-borderline. A real multi-strategy fund's edge is
DIVERSIFICATION ACROSS RETURN SOURCES, and the crown-jewel diversifier is TIME-SERIES MOMENTUM
(trend / CTA): it is long crisis-convexity (shorts assets that are falling), so it is genuinely
orthogonal to — and pays off when — the long-biased cross-sectional sleeves bleed. This book adds
(a) US cross-sectional momentum and (b) a multi-asset TSMOM trend sleeve to the prior three, then
risk-parity-combines and vol-targets the whole book, the way AQR / AHL / Two Sigma allocate.

    scripts/fornax 'python research/multi_asset_book_e2e.py'

Discipline: risk-parity is parameter-light (no weight overfitting); TSMOM/momentum are pre-registered
documented premia (n_trials honest); we report the DSR at both a conservative n_trials and =1, and a
crisis-year table so the trend convexity is visible, not just the headline Sharpe.
"""

from __future__ import annotations

import os
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pandas as pd

from quant.alpha.cross_section import low_vol_long, monthly_long
from quant.backtest.metrics import compute_metrics
from quant.core.symbols import Symbol
from quant.experiment.gates import deflated_sharpe_gate
from quant.portfolio.construction import risk_parity

START = datetime(2005, 1, 1, tzinfo=UTC)
END = datetime(
    2026, 6, 25, tzinfo=UTC
)  # inside the committed baseline -> no cache-fill, no market_data churn
US_SYMS = [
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
COMMODS = [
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


def _to_month(s: pd.Series) -> pd.Series:
    idx = pd.DatetimeIndex(s.index)
    if idx.tz is not None:
        idx = idx.tz_localize(None)
    s = s.copy()
    s.index = idx.to_period("M")
    return s[~s.index.duplicated(keep="last")]


def _monthly(daily_ret: pd.Series) -> pd.Series:
    return (1 + daily_ret.fillna(0.0)).resample("ME").prod() - 1


def _ret(weights: pd.DataFrame, close: pd.DataFrame, fee_bps: float) -> pd.Series:
    rets = close.pct_change(fill_method=None)
    cost = weights.diff().abs().sum(axis=1) * fee_bps / 1e4
    return (weights.shift(1) * rets).sum(axis=1) - cost


# ----------------------------- shared data loaders -----------------------------
def _us_close() -> pd.DataFrame:
    from quant.data.ingest import load_bars
    from quant.data.storage.csv_store import CsvBarStore

    store = CsvBarStore()
    cols = {}
    for s in US_SYMS:
        df = load_bars(Symbol.parse(f"us.stock.{s}"), START, END, store=store)
        if not df.empty:
            cols[s] = df.set_index("ts")["close"]
    return pd.DataFrame(cols).sort_index()


def _commodity_close() -> pd.DataFrame:
    base = (
        Path(os.environ.get("CN_DATASET", str(Path.home() / "dataset" / "cn_stock"))).parent
        / "commodities"
    )
    cols = {}
    for name in COMMODS:
        fp = base / f"{name}.parquet"
        if not fp.exists():
            continue
        df = pd.read_parquet(fp)
        vals = (df["value"] if "value" in df.columns else df.iloc[:, 0]).to_numpy()
        idx = pd.to_datetime(df["date"] if "date" in df.columns else df.index, utc=True)
        cols[name] = pd.Series(vals, index=idx).sort_index()
    return pd.DataFrame(cols).sort_index()


# ----------------------------- sleeves (each -> monthly return Series, month-period indexed) -----------------------------
def sleeve_us_lowvol(us: pd.DataFrame) -> pd.Series:
    return _to_month(_monthly(_ret(low_vol_long(us, lookback=60, frac=0.3), us, fee_bps=5.0)))


def sleeve_us_momentum(us: pd.DataFrame) -> pd.Series:
    score = us.shift(20).pct_change(220, fill_method=None)  # 12-1 momentum
    return _to_month(
        _monthly(_ret(monthly_long(score, frac=0.3, ascending=False), us, fee_bps=5.0))
    )


def sleeve_cn_momentum() -> pd.Series:
    from quant.core.market_structure import MarketStructure
    from quant.data.cn_ashare import cn_panel

    close = cn_panel("hs300+zz500").close
    score = close.shift(20).pct_change(220, fill_method=None)
    w = MarketStructure.from_market("cn.stock").enforce(
        monthly_long(score, frac=0.2, ascending=False), close
    )
    return _to_month(_monthly(_ret(w, close, fee_bps=10.0)))


def sleeve_commodity_momentum(commod: pd.DataFrame) -> pd.Series:
    score = commod.pct_change(12, fill_method=None)
    w = monthly_long(score, frac=0.33, ascending=False) - monthly_long(
        score, frac=0.33, ascending=True
    )
    rets = commod.pct_change(fill_method=None)
    ret = (w.shift(1) * rets).sum(axis=1) - w.diff().abs().sum(axis=1) * 10 / 1e4
    return _to_month(ret.dropna())


def sleeve_tsmom(us: pd.DataFrame, commod: pd.DataFrame) -> pd.Series:
    """Multi-asset 12-month time-series momentum, inverse-vol scaled — the crisis-convex CTA sleeve.

    Per asset: hold sign(trailing-12m return), sized inverse to its own vol (risk-balanced), averaged
    across a diversified basket (equity / bonds / gold / commodities). Long uptrends, SHORT downtrends
    -> makes money when trends persist, including crashes."""
    etf_m = us[["SPY", "QQQ", "IWM", "TLT", "GLD"]].resample("ME").last()
    etf_m.index = pd.DatetimeIndex(etf_m.index).tz_localize(None).to_period("M")
    com_m = commod.copy()
    com_m.index = pd.DatetimeIndex(com_m.index).tz_localize(None).to_period("M")
    com_m = com_m[~com_m.index.duplicated(keep="last")]
    close = etf_m.join(com_m, how="outer").sort_index()
    mret = close.pct_change(fill_method=None)
    sig = np.sign(close.pct_change(12, fill_method=None))  # +1 uptrend / -1 downtrend
    vol = mret.rolling(12).std()
    pos = (sig / vol).clip(-5, 5)  # inverse-vol risk-scaling, capped leverage per asset
    gross = pos.abs().sum(axis=1).replace(0.0, np.nan)
    ret = (pos.shift(1) * mret).sum(axis=1) / gross.shift(
        1
    )  # equal-risk weighted average trend return
    cost = pos.div(gross, axis=0).diff().abs().sum(axis=1) * 10 / 1e4
    return (ret - cost).dropna()


def _vol_target(port: pd.Series, target_annual: float = 0.10) -> pd.Series:
    """Causally scale to a target annual vol (12m trailing, lagged) — makes the book investable."""
    tgt_m = target_annual / np.sqrt(12)
    lev = (tgt_m / port.rolling(12).std().shift(1)).clip(upper=3.0).fillna(1.0)
    return port * lev


def _macro_derisk_scale(risk_off_scale: float = 0.5) -> pd.Series:
    """Causal monthly de-risk multiplier from the macro regime (term-spread / VIX / credit): 1.0 in
    risk-on, ``risk_off_scale`` in risk-off (the proven 'de-risk when the cross-market vol law turns
    stressed' overlay). Shrinks the book's exposure going INTO stress -> cuts the left tail / skew."""
    from quant.data.macro.ingest import macro_panel
    from quant.data.macro.store import MacroStore
    from quant.macro.indicators import credit_spread_proxy, macro_risk_state, term_spread

    p = macro_panel(
        ["UST10Y", "UST3M", "VIX", "HYG", "LQD"],
        START,
        END,
        store=MacroStore(root="market_data/macro"),
    )
    ts = term_spread(p["UST10Y"], p["UST3M"])
    credit = credit_spread_proxy(p["HYG"], p["LQD"])
    risk_on = macro_risk_state(
        ts, p["VIX"], credit
    )  # daily bool: True risk-on, False risk-off, NaN unknown
    m = risk_on.resample("ME").last()
    scale = pd.Series(1.0, index=m.index)
    scale[m.eq(False)] = risk_off_scale  # risk-off -> de-risk; unknown (NaN) stays fully invested
    return _to_month(scale).shift(1).fillna(1.0)  # decided at prior month-end, applied this month


def main() -> None:
    us, commod = _us_close(), _commodity_close()
    builders = {
        "us_lowvol": lambda: sleeve_us_lowvol(us),
        "us_momentum": lambda: sleeve_us_momentum(us),
        "cn_momentum": sleeve_cn_momentum,
        "commodity_mom": lambda: sleeve_commodity_momentum(commod),
        "tsmom_trend": lambda: sleeve_tsmom(us, commod),
    }
    series = {}
    for name, fn in builders.items():
        try:
            s = fn().dropna()
            series[name] = s
            sm = compute_metrics((1 + s).cumprod(), periods_per_year=12)
            print(f"sleeve {name:<16} {len(s):>4} months  standalone Sharpe {sm.sharpe:5.2f}")
        except Exception as e:
            print(f"sleeve {name:<16} FAILED: {type(e).__name__}: {e}")

    rmat = pd.DataFrame(series)
    print("\n=== correlation matrix (want low rho; TSMOM should be ~0 / negative to the rest) ===")
    print(rmat.corr().round(2).to_string())

    sub = rmat.dropna()

    def _rolling_rp(min_obs: int = 36) -> pd.Series:
        """Out-of-sample risk-parity: weights from the EXPANDING past cov, applied next month (no lookahead)."""
        w = pd.DataFrame(0.0, index=sub.index, columns=sub.columns)
        for i in range(min_obs, len(sub)):
            rp = risk_parity(sub.iloc[:i].cov()).reindex(sub.columns).fillna(0.0)
            w.iloc[i] = rp.to_numpy()
        return (sub * w).sum(axis=1).iloc[min_obs:]

    n = len(sub.columns)
    roll = _rolling_rp()
    macro_scale = _macro_derisk_scale(0.5)

    others = [
        c for c in sub.columns if c != "tsmom_trend"
    ]  # skew lever: tilt to the positive-skew,
    rp_oth = risk_parity(sub[others].cov()).reindex(
        others
    )  # crisis-convex trend sleeve (economically
    tilt_w = pd.Series(0.0, index=sub.columns)  # motivated — trend already IS the crisis hedge)
    tilt_w["tsmom_trend"], tilt_w[others] = 0.45, (0.55 * rp_oth).to_numpy()
    variants = {
        "equal-weight": (sub.mean(axis=1), n),
        "risk-parity (full-sample wts)": ((sub * risk_parity(sub.cov())).sum(axis=1), n),
        "risk-parity (ROLLING OOS wts)": (roll, n),
        "rolling OOS + macro de-risk overlay": ((roll * macro_scale).dropna(), n),
        "trend-tilted (45% trend, rest RP)": ((sub * tilt_w).sum(axis=1), n),
    }
    best_single = max(
        compute_metrics((1 + sub[c]).cumprod(), periods_per_year=12).sharpe for c in sub.columns
    )
    print(
        f"\n=== THE BOOK — {sub.index.min()} -> {sub.index.max()} ({len(sub)} months), best single sleeve {best_single:.2f} ==="
    )
    for label, (raw, nt) in variants.items():
        book = _vol_target(raw.dropna(), 0.10).dropna()
        m = compute_metrics((1 + book).cumprod(), periods_per_year=12)
        sk, ku = book.skew(), book.kurtosis()
        g1 = deflated_sharpe_gate(book, n_trials=1, periods_per_year=12)
        g5 = deflated_sharpe_gate(book, n_trials=nt, periods_per_year=12)
        print(f"\n  [{label}]  (10% vol-target)")
        print(
            f"    Sharpe {m.sharpe:.2f} | CAGR {100 * m.summary().get('cagr', 0):.1f}% | MaxDD {100 * m.max_drawdown:.1f}% "
            f"| Sortino {m.summary().get('sortino', 0):.2f} | skew {sk:+.2f} kurt {ku:+.1f}"
        )
        print(
            f"    DSR @ n_trials=1: {g1.severity} (P={g1.message.split('=')[-1]}  |  @ n_trials={nt}: {g5.severity})"
        )

    book = _vol_target(
        (roll * macro_scale).dropna(), 0.10
    ).dropna()  # deployable book: OOS wts + macro overlay
    print("\n=== crisis / stress years (rolling-OOS + macro-overlay book vs SPY) ===")
    yr = (1 + book).groupby(book.index.year).prod() - 1
    spy_m = _to_month(us["SPY"]).pct_change()
    spy_yr = (1 + spy_m).groupby(spy_m.index.year).prod() - 1
    for y in [2008, 2011, 2015, 2018, 2020, 2022]:
        if y in yr.index:
            print(
                f"  {y}: book {100 * yr[y]:+6.1f}%   |  SPY {100 * spy_yr.get(y, float('nan')):+6.1f}%"
            )


if __name__ == "__main__":
    main()
