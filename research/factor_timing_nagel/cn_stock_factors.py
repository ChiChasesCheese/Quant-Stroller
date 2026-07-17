"""Build the CN individual-stock factor library (monthly, PIT, tradability-filtered).

The high-dimensional arm of the dimension-ladder experiment:同一个 A 股市场,把
因子数从 6(指数价差)拉到 ~17(个股横截面),检验「低维市场择时无增量」是否
只是维度问题。Runs on fornax (jqdata under ``CN_DATASET``), from the isolated
worktree:

    CN_DATASET=~/dataset/cn_stock PYTHONPATH=src \
      ~/miniconda3/envs/zc/bin/python research/factor_timing_nagel/cn_stock_factors.py

Universe & discipline (hedge-fund level):
* PIT membership hs300+zz500+zz1000 (survivorship-free, via ``cn_ohlcv_panels``);
  total-return via jqdata ``pre_close`` (ex-div gaps not booked as returns).
* **Tradability at formation**: a name enters either leg only if, on the formation
  (month-end) day, it is not suspended (non-NaN close — paused days are dropped by
  ``CNStockSource``) and not limit-locked (proxy: high==low with |daily ret|>9%,
  the 一字板 pattern; documented approximation covering 10%/20% boards).
* Deciles: top 10% minus bottom 10% equal-weight among ranked names; a month is
  NaN unless both legs have >= 30 names.
* Valuation factors read jqdata daily valuation files (pb/pe/ps/turnover_ratio/
  circulating_market_cap/dividend_ratio) as-of the formation day — daily published,
  PIT-safe by construction.

Output (standardized retention — the FactorReturnStore contract):
* ``research/factor_timing_nagel/cn_factors_long.csv`` — columns
  ``factor_id,date,ret`` (decimal monthly return, UTC month-end), ids ``CN_*``.
* ``research/factor_timing_nagel/cn_factors_diag.json`` — coverage diagnostics.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pandas as pd

UNIVERSE = "hs300+zz500+zz1000"
START = datetime(2005, 1, 1, tzinfo=UTC)
END = datetime(2026, 7, 1, tzinfo=UTC)
MIN_LEG = 30  # minimum names per decile leg
_OUT = Path(__file__).parent


# ----------------------------------------------------------------- data layer


def load_panels() -> dict[str, pd.DataFrame]:
    from quant.data.cn_ashare import cn_ohlcv_panels

    return cn_ohlcv_panels(UNIVERSE, start=START, end=END)


def load_valuation(codes: list[str], index: pd.DatetimeIndex) -> dict[str, pd.DataFrame]:
    """Daily valuation panels via the data layer (``CnPanel.valuation`` — PIT-masked),
    aligned to the OHLCV grid. Small suspension gaps forward-filled (<=5 days)."""
    from quant.data.cn_ashare import cn_panel

    vp = cn_panel(UNIVERSE, start=START, end=END)
    fields = [
        "pb_ratio",
        "pe_ratio",
        "ps_ratio",
        "turnover_ratio",
        "circulating_market_cap",
    ]
    out: dict[str, pd.DataFrame] = {}
    for field in fields:
        panel = vp.valuation(field).reindex(index=index, columns=codes)
        out[field] = panel.ffill(limit=5)
    return out


# ------------------------------------------------------------ signal helpers


def month_ends(index: pd.DatetimeIndex) -> pd.DatetimeIndex:
    """Last trading day of each month present in ``index``."""
    return pd.DatetimeIndex(index.to_series().resample("ME").last().dropna().to_numpy())


def decile_ls(
    signal_at_form: pd.DataFrame,
    fwd_ret: pd.DataFrame,
    tradable: pd.DataFrame,
    *,
    high_minus_low: bool = True,
) -> pd.Series:
    """Monthly decile L/S return: rank ``signal`` at formation, earn ``fwd_ret`` next month.

    All three frames share the monthly (formation-date x code) grid. The ranking
    universe uses ONLY formation-day information (tradability + signal) — never
    whether next month's return turns out observable, which would be look-ahead.
    A leg member whose next-month return is missing (suspended through the month /
    delisted) is booked at 0: an A-share suspension freezes the price, so the
    holding-period return of the frozen position is genuinely 0 (delisting-while-
    member is rare under PIT membership, which exits names before delisting)."""
    sig = signal_at_form.where(tradable)
    ranks = sig.rank(axis=1, pct=True)
    held = fwd_ret.where(ranks.notna()).fillna(0.0).where(ranks.notna())
    top = held.where(ranks >= 0.9)
    bot = held.where(ranks <= 0.1)
    n_top = top.notna().sum(axis=1)
    n_bot = bot.notna().sum(axis=1)
    ls = top.mean(axis=1) - bot.mean(axis=1)
    ls = ls.where((n_top >= MIN_LEG) & (n_bot >= MIN_LEG))
    return ls if high_minus_low else -ls


def rolling_beta(monthly_ret: pd.DataFrame, window: int = 24) -> pd.DataFrame:
    """Rolling beta of each name vs the equal-weight universe return (monthly).

    Exact rolling covariance via E[xy] - E[x]E[y] on the window."""
    mkt = monthly_ret.mean(axis=1)
    e_xy = monthly_ret.mul(mkt, axis=0).rolling(window).mean()
    e_x = monthly_ret.rolling(window).mean()
    e_y = mkt.rolling(window).mean()
    cov = e_xy.sub(e_x.mul(e_y, axis=0))
    var = (mkt**2).rolling(window).mean() - e_y**2
    return cov.div(var.replace(0.0, np.nan), axis=0)


# ------------------------------------------------------------------- factors


def build_factors() -> tuple[pd.DataFrame, dict]:
    panels = load_panels()
    close, high, low, vol, vwap = (
        panels["close"],
        panels["high"],
        panels["low"],
        panels["volume"],
        panels["vwap"],
    )
    idx = close.index
    codes = list(close.columns)
    print(f"panels: {close.shape} {idx.min().date()} -> {idx.max().date()}", flush=True)

    daily_ret = close.pct_change(fill_method=None)
    money = vol * vwap  # 成交额 proxy (money column not surfaced by the panel layer)

    me = month_ends(idx)
    m_close = close.reindex(me)
    m_ret = m_close.pct_change(fill_method=None)  # month t return, stamped at month-end t
    fwd = m_ret.shift(-1)  # next-month realized return, stamped at formation date

    # tradability at formation: traded that day AND not limit-locked (一字板 proxy)
    locked = ((high == low) & (daily_ret.abs() > 0.09)).reindex(me).fillna(False).astype(bool)
    tradable = m_close.notna() & ~locked

    # --- price/volume signals (as of formation day, causal by construction) ---
    sig: dict[str, tuple[pd.DataFrame, bool]] = {}
    log_m = np.log(m_close)
    sig["CN_MOM12"] = (log_m.shift(1) - log_m.shift(12), True)  # 12-1 momentum
    sig["CN_MOM6"] = (log_m.shift(1) - log_m.shift(6), True)  # 6-1 momentum
    sig["CN_REV1"] = (m_ret, False)  # 1m reversal: low past month wins
    sig["CN_LTREV36"] = (log_m.shift(12) - log_m.shift(36), False)  # 36-12 LT reversal
    sig["CN_VOL12"] = (daily_ret.rolling(252, min_periods=176).std().reindex(me), False)  # low vol
    sig["CN_BETA24"] = (rolling_beta(m_ret, 24), False)  # low beta (BAB direction)
    sig["CN_MAXRET"] = (daily_ret.rolling(21).max().reindex(me), False)  # lottery: low wins
    amihud = (daily_ret.abs() / money.replace(0.0, np.nan)).rolling(252, min_periods=176).mean()
    sig["CN_ILLIQ12"] = (amihud.reindex(me), True)  # illiquidity premium
    sig["CN_W52H"] = (
        (close / close.rolling(252, min_periods=176).max()).reindex(me),
        True,
    )  # 52w high
    overnight = (panels["open"] / close.shift(1) - 1.0).rolling(252, min_periods=176).sum()
    # measured direction in this data: HIGH trailing overnight (连板/强势) outperforms
    sig["CN_ON12"] = (overnight.reindex(me), True)  # overnight momentum

    # --- valuation signals (daily-published, read as-of formation day) ---
    val = load_valuation(codes, idx)
    v = {k: p.reindex(me) for k, p in val.items()}
    sig["CN_SIZE"] = (v["circulating_market_cap"], False)  # small minus big
    sig["CN_BP"] = (1.0 / v["pb_ratio"].where(v["pb_ratio"] > 0), True)
    sig["CN_EP"] = (1.0 / v["pe_ratio"].where(v["pe_ratio"] > 0), True)
    sig["CN_SP"] = (1.0 / v["ps_ratio"].where(v["ps_ratio"] > 0), True)
    turn_daily = val["turnover_ratio"]  # DAILY panel (v[...] is already month-end sampled)
    sig["CN_TURN1"] = (turn_daily.rolling(21).mean().reindex(me), False)  # low turnover wins
    turn_abn = turn_daily.rolling(21).mean() / turn_daily.rolling(252).mean()
    sig["CN_TURNABN"] = (turn_abn.reindex(me), False)  # abnormal turnover: low wins

    # ---- assemble: L/S return realized next month, stamped at HOLDING month-end ----
    factors: dict[str, pd.Series] = {}
    for name, (signal, hi_lo) in sig.items():
        ls = decile_ls(signal, fwd, tradable, high_minus_low=hi_lo)
        # stamp at the month the return is EARNED (shift from formation to holding stamp)
        factors[name] = ls.shift(1)
    fac = pd.DataFrame(factors).dropna(how="all")
    # normalize stamps to calendar month end (UTC) to join other stores
    fac.index = (pd.DatetimeIndex(fac.index) + pd.offsets.MonthEnd(0)).normalize()

    diag = {
        "universe": UNIVERSE,
        "n_codes": len(codes),
        "grid": [str(idx.min().date()), str(idx.max().date())],
        "per_factor_months": {k: int(s.notna().sum()) for k, s in fac.items()},
        "mean_monthly_ret_pct": {k: round(float(s.mean() * 100), 3) for k, s in fac.items()},
        "ann_sharpe_static": {
            k: round(float(s.mean() / s.std() * np.sqrt(12)), 2) for k, s in fac.items()
        },
    }
    return fac, diag


def main() -> None:
    fac, diag = build_factors()
    long = fac.stack().rename("ret").reset_index()
    long.columns = ["date", "factor_id", "ret"]
    long = long[["factor_id", "date", "ret"]].sort_values(["factor_id", "date"])
    long.to_csv(_OUT / "cn_factors_long.csv", index=False)
    (_OUT / "cn_factors_diag.json").write_text(json.dumps(diag, indent=2, ensure_ascii=False))
    print(json.dumps(diag, indent=2, ensure_ascii=False), flush=True)
    print(f"wrote {_OUT / 'cn_factors_long.csv'} rows={len(long)}", flush=True)


if __name__ == "__main__":
    main()
