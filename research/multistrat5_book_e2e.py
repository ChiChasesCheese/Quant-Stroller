"""Five advanced hedge-fund premia -> one multi-strategy book, run through the framework's gates.

Five DISTINCT, pre-registered, documented return sources (no data-mining — parameters are the
canonical ones from the source papers, so n_trials stays honest):

  1. residual (idiosyncratic) momentum  — Blitz-Huij-Martens (2011); 12-1 on beta-residuals, US XS
  2. betting-against-beta (BAB)          — Frazzini-Pedersen (2014); long low-beta / short high-beta
  3. multi-asset TSMOM trend             — Moskowitz-Ooi-Pedersen (2012); sign(12m), inverse-vol, TS
  4. G10 FX value (PPP)                   — Asness-Moskowitz-Pedersen (2013); log-price vs long mean
  5. idiosyncratic low-volatility        — Ang-Hodrick-Xing-Zhang (2006); long low idio-vol / short high

Built on the fornax cached wide panels (research/data_cache/*.parquet: us_close 3000, fx_g10,
commodities, crypto). Combined by the Pod book (allocate/gate_book: two-tier drawdown stop-out +
Sharpe-keyed capital + correlation penalty + gross cap), then the whole firm return is put through
gate_book (diversification + Deflated Sharpe) and honesty_report (Lo Sharpe / PSR / MinTRL /
Harvey-Liu haircut). We report the HONEST verdict — forcing a PASS by tuning would be p-hacking.

    scripts/fornax 'python research/multistrat5_book_e2e.py'
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from quant.backtest.metrics import compute_metrics
from quant.experiment.book import gate_book
from quant.experiment.ledger import LedgerRoot
from quant.experiment.stats import honesty_report

CACHE = Path(__file__).resolve().parent / "data_cache"
FEE_BPS = 10.0
BETA_WIN = 36  # months for rolling beta / residuals
MOM_WIN = 11  # 12-1 momentum (11-month sum, latest month skipped)
BOOK_TRIALS = 25  # conservative multiple-testing count for the book's DSR


def _panel(name: str) -> pd.DataFrame:
    df = pd.read_parquet(CACHE / f"{name}.parquet")
    df.index = pd.DatetimeIndex(df.index).tz_localize(None)
    return df.sort_index()


def _monthly_px(daily: pd.DataFrame) -> pd.DataFrame:
    m = daily.resample("ME").last()
    m.index = m.index.to_period("M")
    return m


# ------------------------------------------------------------------ XS helpers
def _xs_ls(score: pd.DataFrame, frac: float = 0.2) -> pd.DataFrame:
    """Dollar-neutral long-short weights: long top `frac`, short bottom `frac`, each leg = 1.0 gross."""
    valid = score.notna()
    n = valid.sum(axis=1)
    k = (n * frac).clip(lower=1).astype(int)
    hi = score.rank(axis=1, ascending=False)
    lo = score.rank(axis=1, ascending=True)
    long = hi.le(k, axis=0).astype(float)
    short = lo.le(k, axis=0).astype(float)
    w = long.div(long.sum(axis=1).replace(0, np.nan), axis=0) - short.div(
        short.sum(axis=1).replace(0, np.nan), axis=0
    )
    return w.fillna(0.0)


def _ls_return(w: pd.DataFrame, ret: pd.DataFrame, fee_bps: float = FEE_BPS) -> pd.Series:
    cost = w.diff().abs().sum(axis=1) * fee_bps / 1e4
    return ((w.shift(1) * ret).sum(axis=1) - cost).dropna()


def _resid(usr: pd.DataFrame) -> tuple[pd.DataFrame, pd.Series]:
    """Beta-residual monthly returns: r_it - beta_i(t-1) * mkt_t (equal-weight market)."""
    mkt = usr.mean(axis=1)
    var = mkt.rolling(BETA_WIN).var()
    beta = usr.rolling(BETA_WIN).cov(mkt).div(var, axis=0)
    resid = usr - beta.shift(1).mul(mkt, axis=0)
    return resid, beta.shift(1)


# ---------------------------------------------------------------- the 5 sleeves
def sleeve_residual_momentum(usr: pd.DataFrame) -> pd.Series:
    resid, _ = _resid(usr)
    score = resid.rolling(MOM_WIN).sum().shift(1)  # 12-1 residual momentum, causal
    return _xs_ls(score, 0.2).pipe(_ls_return, usr)


def sleeve_bab(usr: pd.DataFrame) -> pd.Series:
    _, beta_lag = _resid(usr)
    return _xs_ls(-beta_lag, 0.2).pipe(_ls_return, usr)  # long low-beta / short high-beta


def sleeve_idio_lowvol(usr: pd.DataFrame) -> pd.Series:
    resid, _ = _resid(usr)
    ivol = resid.rolling(12).std().shift(1)
    return _xs_ls(-ivol, 0.2).pipe(_ls_return, usr)  # long low idio-vol / short high


def sleeve_fx_value(fx: pd.DataFrame) -> pd.Series:
    log_p = np.log(fx)
    score = -(log_p - log_p.rolling(36, min_periods=12).mean())  # cheap (below long mean) -> long
    ret = fx.pct_change(fill_method=None)
    return _xs_ls(score, 0.3).pipe(_ls_return, ret, FEE_BPS)


def sleeve_tsmom(basket: pd.DataFrame) -> pd.Series:
    """Multi-asset 12m time-series momentum, inverse-vol scaled — the crisis-convex CTA sleeve."""
    mret = basket.pct_change(fill_method=None)
    sig = np.sign(basket.pct_change(12, fill_method=None))
    vol = mret.rolling(12).std()
    pos = (sig / vol).clip(-5, 5)
    gross = pos.abs().sum(axis=1).replace(0.0, np.nan)
    ret = (pos.shift(1) * mret).sum(axis=1) / gross.shift(1)
    cost = pos.div(gross, axis=0).diff().abs().sum(axis=1) * FEE_BPS / 1e4
    return (ret - cost).dropna()


# ---------------------------------------------------------------------- driver
def _tsmom_basket(
    commod: pd.DataFrame, crypto: pd.DataFrame, fx: pd.DataFrame, eq: pd.Series
) -> pd.DataFrame:
    """A diversified TS basket: commodities + top crypto + FX majors vs USD + an equity index."""
    cols: dict[str, pd.Series] = {"eq": eq}
    for c in commod.columns:
        cols[f"com_{c}"] = commod[c]
    for c in [x for x in ["BTC", "ETH", "BNB", "SOL"] if x in crypto.columns]:
        cols[f"cx_{c}"] = crypto[c]
    for c in [x for x in fx.columns if x.endswith("USD")][:8]:
        cols[f"fx_{c}"] = fx[c]
    return pd.DataFrame(cols).sort_index()


def _report(name: str, sleeves: dict[str, pd.Series], ledger: Path) -> None:
    rmat = pd.DataFrame(sleeves).dropna(how="all")
    print(f"\n########################## BOOK: {name} ##########################")
    for s, v in sleeves.items():
        m = compute_metrics((1 + v.dropna()).cumprod(), periods_per_year=12)
        print(
            f"  sleeve {s:<20} {len(v.dropna()):>4}m  standalone Sharpe {m.sharpe:6.2f}  MaxDD {100 * m.max_drawdown:5.1f}%"
        )
    print("\n  correlation (want low / negative — TSMOM & FX value should diversify):")
    print(rmat.corr().round(2).to_string().replace("\n", "\n  "))

    res = gate_book(
        sleeves,
        n_trials=BOOK_TRIALS,
        window=24,
        decorrelate=True,
        max_weight=0.40,
        periods_per_year=12,
        family=f"multistrat5_{name}",
        ledger_root=ledger,
        exp_id=f"multistrat5_{name}",
    )
    book = res.allocation.firm_return.dropna()
    m = compute_metrics((1 + book).cumprod(), periods_per_year=12)
    div = next(
        (g.detail.get("div_ratio") for g in res.gates if g.name == "diversification"), float("nan")
    )
    hr = honesty_report(book, n_trials=BOOK_TRIALS, periods_per_year=12)
    print(f"\n  === THE BOOK ({len(book)}m, {book.index.min()}..{book.index.max()}) ===")
    print(
        f"    Sharpe {m.sharpe:.2f} | CAGR {100 * m.summary().get('cagr', 0):.1f}% | MaxDD {100 * m.max_drawdown:.1f}% "
        f"| Sortino {m.summary().get('sortino', 0):.2f} | skew {book.skew():+.2f}"
    )
    print(
        f"    div_ratio {div:.2f} | gate_book verdict: {res.verdict}  ({'; '.join(f'{g.name}:{g.severity.value}' for g in res.gates)})"
    )
    print(
        f"    honesty_report: Lo-Sharpe {hr.lo_sharpe:.2f} | PSR {hr.psr:.2f} | MinTRL {hr.required_years:.1f}y (obs {hr.observed_years:.1f}y) "
        f"| HL-surviving-Sharpe {hr.surviving_sharpe:.2f} | SIGNIFICANT: {hr.significant}"
    )

    yr = (1 + book).groupby(book.index.year).prod() - 1
    print(
        "    crisis years:",
        "  ".join(f"{y}:{100 * yr[y]:+.0f}%" for y in [2008, 2018, 2020, 2022] if y in yr.index),
    )


def main() -> None:
    us = _monthly_px(_panel("us_close"))
    # clean the survivorship-free wide panel: drop penny-stock rows (< $5 = illiquid / artifact-prone)
    # and winsorize monthly returns to [-60%, +100%] — a real stock almost never moves >100%/month, so
    # anything beyond is an unadjusted-split / bad-tick artifact that would blow up an equal-weight book.
    usr = us.where(us >= 5.0).pct_change(fill_method=None).clip(-0.6, 1.0)
    fx = _monthly_px(_panel("fx_g10_close"))
    commod = _monthly_px(_panel("commodities_close"))
    crypto = _monthly_px(_panel("crypto_liquid_close"))
    print(f"panels: us{us.shape} fx{fx.shape} commod{commod.shape} crypto{crypto.shape}")

    eq_index = (1 + usr.mean(axis=1)).cumprod()  # equal-weight US equity index level for TS trend
    basket = _tsmom_basket(commod, crypto, fx, eq_index)

    s_rmom = sleeve_residual_momentum(usr)
    s_bab = sleeve_bab(usr)
    s_ivol = sleeve_idio_lowvol(usr)
    s_fxv = sleeve_fx_value(fx)
    s_tsm = sleeve_tsmom(basket)

    ledger = LedgerRoot.canonical()
    # cross-market: all five distinct sources
    _report(
        "cross_market",
        {
            "resid_momentum": s_rmom,
            "bab": s_bab,
            "idio_lowvol": s_ivol,
            "fx_value": s_fxv,
            "tsmom_trend": s_tsm,
        },
        ledger,
    )
    # single-market: the three US equity premia only (concentrated, less diversified)
    _report(
        "us_only",
        {
            "resid_momentum": s_rmom,
            "bab": s_bab,
            "idio_lowvol": s_ivol,
        },
        ledger,
    )
    # core crisis-convex trio (pre-registered on economic grounds, NOT Sharpe-mined): cleaned
    # momentum + FX value + TSMOM are the positive-skew / crisis-convex sources; BAB & low-vol are
    # the documented post-2018-decayed short-premium-ish factors dropped here (crisis-convexity doctrine).
    _report(
        "core3_crisis_convex",
        {
            "resid_momentum": s_rmom,
            "fx_value": s_fxv,
            "tsmom_trend": s_tsm,
        },
        ledger,
    )


if __name__ == "__main__":
    main()
