"""OptionVolProvider — raw CN option archive -> ATM implied-vol / put-call-skew panels.

Schema-on-read over the fornax ``~/dataset/cn_options`` raw zone (only ``raw`` is
materialized — bars/panel are derived; ADR-0002). The archive splits across three
parquet families whose exact column names drift between jqdata vintages, so every
column this module needs is *discovered* (a small candidate list per role), never
assumed — the eval prints the discovered schema for the human to confirm. The heavy
lifting (BS implied-vol inversion, ATM selection, call/put split) is factored into the
pure :func:`option_vol_panels` so it is unit-testable on synthetic frames with no
fornax and no network.

Raw families (columns verbatim, discovered):
  * ``daily/opt_daily_<YYYY>.parquet``   — ``code, date, close, exchange_code`` (+ more)
  * ``greeks/*.parquet``                 — ``code, date, delta``               (+ more)
  * ``contract_info.parquet``            — ``code`` + strike + expiry + call/put + underlying

IV method (matches the vetted ``quant.data.crossasset.cn_options_iv_panel``): per
``(date, underlying, call/put)`` keep the single most-ATM contract (``|abs(delta)-0.5|``
minimal), then invert the Black-Scholes closing price for sigma with a few vectorized Newton
steps under the ATM approximation ``spot ≈ strike`` (so only strike/T/price/r are needed,
never a separately-sourced spot). ATM IV is the call/put mean; ``skew = put_iv - call_iv``
is the tail/crash-insurance demand.
"""

from __future__ import annotations

import glob
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

from quant.data.cn_ashare import cn_archive_root

# candidate column names per role — first hit wins (jqdata vintage drift).
_STRIKE_COLS = ("strike_price", "exercise_price", "strike", "exercise_price_adj")
_EXPIRY_COLS = ("expire_date", "last_trade_date", "maturity_date", "expire_dt", "de_listed_date")
_CALLPUT_COLS = ("contract_type", "call_or_put", "option_type", "cp", "type", "flag")
_UNDERLYING_COLS = (
    "underlying_symbol",
    "underlying_code",
    "underlying",
    "underlying_index",
    "us_code",
)


def _pick(columns: Iterable[object], candidates: tuple[str, ...]) -> str | None:
    cols = {str(c) for c in columns}
    return next((c for c in candidates if c in cols), None)


def _normalize_cp(series: pd.Series) -> pd.Series:
    """Map a call/put column of any vintage encoding to canonical ``"C"``/``"P"``.

    Handles string codes (``CO``/``PO``, ``call``/``put``, ``C``/``P``, call/put in Chinese) and
    numeric sign (``+1`` call / ``-1`` put). Anything unrecognized -> NA (dropped)."""
    out = pd.Series(pd.NA, index=series.index, dtype="object")
    if pd.api.types.is_numeric_dtype(series):
        out[series > 0] = "C"
        out[series < 0] = "P"
        return out
    text = series.astype("string").str.upper().str.strip()
    is_call = text.str.contains("C", na=False) | text.str.contains("认购", na=False)
    is_put = text.str.contains("P", na=False) | text.str.contains("认沽", na=False)
    out[is_call & ~is_put] = "C"
    out[is_put & ~is_call] = "P"
    return out


def bs_implied_vol(
    strike: np.ndarray,
    t: np.ndarray,
    price: np.ndarray,
    is_call: np.ndarray,
    *,
    r: float = 0.02,
    n_iter: int = 8,
    sigma0: float = 0.3,
) -> np.ndarray:
    """Vectorized Black-Scholes implied vol under the ATM approximation ``spot ≈ strike``.

    ``t`` is year-fraction to expiry, ``price`` the option close, ``is_call`` a bool array.
    A few Newton steps on the BS price (call: ``S N(d1) - K e^{-rT} N(d2)``; put by parity)
    with the analytic vega; sigma clipped to ``[1e-3, 5.0]``. Only strike/T/price are needed —
    ATM means spot and strike coincide, so no separately-sourced spot enters."""
    from scipy.stats import norm

    s = np.asarray(strike, dtype=float)
    k = s
    tt = np.asarray(t, dtype=float)
    c = np.asarray(price, dtype=float)
    call = np.asarray(is_call, dtype=bool)
    sig = np.full(s.shape, float(sigma0))
    sqrt_t = np.sqrt(np.where(tt > 0, tt, np.nan))
    disc = np.exp(-r * tt)
    for _ in range(n_iter):
        vol_t = np.where(sig * sqrt_t > 1e-12, sig * sqrt_t, 1e-12)
        d1 = (np.log(s / k) + (r + sig**2 / 2.0) * tt) / vol_t
        d2 = d1 - vol_t
        call_p = s * norm.cdf(d1) - k * disc * norm.cdf(d2)
        put_p = k * disc * norm.cdf(-d2) - s * norm.cdf(-d1)
        model = np.where(call, call_p, put_p)
        vega = s * norm.pdf(d1) * sqrt_t
        sig = np.clip(sig - (model - c) / np.where(vega > 1e-8, vega, 1e-8), 1e-3, 5.0)
    return sig


@dataclass(frozen=True)
class OptionVolPanel:
    """ATM option-vol panels, all sharing a ``date x underlying`` grid.

    ``call_iv`` / ``put_iv`` are the most-ATM contract's inverted implied vol (annualized
    vol fraction); ``atm_iv`` their mean; ``skew = put_iv - call_iv`` (crash-insurance
    demand). ``underlying_key`` records which column the grouping used (an underlying id
    when the archive carries one, else the exchange code — a coarser proxy)."""

    call_iv: pd.DataFrame
    put_iv: pd.DataFrame
    atm_iv: pd.DataFrame
    skew: pd.DataFrame
    underlying_key: str

    @property
    def empty(self) -> bool:
        return bool(self.atm_iv.empty)


def option_vol_panels(
    daily: pd.DataFrame,
    greeks: pd.DataFrame,
    info: pd.DataFrame,
    *,
    r: float = 0.02,
    min_t: float = 0.02,
    recent_days: int | None = None,
) -> OptionVolPanel:
    """Pure raw-frames -> :class:`OptionVolPanel` (no I/O — the unit-testable core).

    ``daily`` needs ``code, date, close`` (+ ``exchange_code`` fallback grouping); ``greeks``
    needs ``code, date, delta``; ``info`` needs ``code`` plus discoverable strike / expiry /
    call-put / underlying columns. Empty or column-less input -> an empty panel, never a raise."""
    empty = OptionVolPanel(
        pd.DataFrame(), pd.DataFrame(), pd.DataFrame(), pd.DataFrame(), underlying_key=""
    )
    if daily.empty or greeks.empty or info.empty:
        return empty

    kcol = _pick(info.columns, _STRIKE_COLS)
    tcol = _pick(info.columns, _EXPIRY_COLS)
    if not (kcol and tcol):
        return empty
    ucol = _pick(info.columns, _UNDERLYING_COLS)
    cpcol = _pick(info.columns, _CALLPUT_COLS)

    info_cols = ["code", kcol, tcol]
    for extra in (ucol, cpcol):
        if extra and extra not in info_cols:
            info_cols.append(extra)
    m = daily.merge(greeks[["code", "date", "delta"]], on=["code", "date"], how="inner").merge(
        info[info_cols], on="code", how="inner"
    )
    if m.empty:
        return empty

    m["date"] = pd.to_datetime(m["date"], utc=True)
    m[tcol] = pd.to_datetime(m[tcol], utc=True)
    if recent_days is not None and not m.empty:
        m = m[m["date"] >= m["date"].max() - pd.Timedelta(days=recent_days)]
    m["T"] = (m[tcol] - m["date"]).dt.days / 365.0
    m = m[(m["T"] > min_t) & (m["close"] > 0) & m["delta"].notna()].copy()
    if m.empty:
        return empty

    # call/put: prefer the discovered column; else fall back to the option delta's sign
    # (a call has +delta, a put -delta) so a schema with no explicit flag still splits.
    if cpcol:
        m["cp"] = _normalize_cp(m[cpcol])
    else:
        m["cp"] = np.where(m["delta"] >= 0, "C", "P")
    m = m[m["cp"].isin(["C", "P"])]
    if m.empty:
        return empty

    ukey = ucol if ucol else ("exchange_code" if "exchange_code" in m.columns else None)
    if ukey is None:
        m["_u"] = "ALL"
        ukey = "_u"

    # per (date, underlying, cp) keep the single most-ATM contract (|abs(delta)-0.5| minimal)
    m["_atm"] = (m["delta"].abs() - 0.5).abs()
    m = m.sort_values("_atm").groupby(["date", ukey, "cp"], as_index=False).first()

    m["iv"] = bs_implied_vol(
        m[kcol].to_numpy(float),
        m["T"].to_numpy(float),
        m["close"].to_numpy(float),
        (m["cp"] == "C").to_numpy(bool),
        r=r,
    )

    def _pivot(cp: str) -> pd.DataFrame:
        sub = m[m["cp"] == cp]
        return sub.pivot_table(
            index="date", columns=ukey, values="iv", aggfunc="median"
        ).sort_index()

    call_iv = _pivot("C")
    put_iv = _pivot("P")
    cols = call_iv.columns.union(put_iv.columns)
    idx = call_iv.index.union(put_iv.index)
    call_iv = call_iv.reindex(index=idx, columns=cols)
    put_iv = put_iv.reindex(index=idx, columns=cols)
    atm_iv = pd.concat([call_iv, put_iv]).groupby(level=0).mean().reindex(index=idx, columns=cols)
    skew = put_iv - call_iv
    return OptionVolPanel(
        call_iv=call_iv,
        put_iv=put_iv,
        atm_iv=atm_iv,
        skew=skew,
        underlying_key=str(ukey),
    )


class OptionVolProvider:
    """Deep module: ``OptionVolProvider(root).build()`` -> :class:`OptionVolPanel`.

    Owns the raw-zone I/O (glob + read the yearly daily shards, the greeks, the contract
    info) and hands the frames to :func:`option_vol_panels`. Off-fornax the archive is
    absent, so :meth:`build` returns an empty panel (mirrors the crossasset fornax-gated
    loaders) rather than raising — the caller reports 'no option data on this host'."""

    def __init__(self, root: str | Path | None = None) -> None:
        # cn_archive_root() is the single place FORNAX_DATASET is read (qs-6yyk.8).
        p = cn_archive_root(root)
        # accept either the dataset root (…/dataset) or the cn_options dir directly
        self.root = p if p.name == "cn_options" else p / "cn_options"

    def available(self) -> bool:
        return (self.root / "contract_info.parquet").exists()

    def _load_raw(self) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
        daily_files = sorted(glob.glob(str(self.root / "daily" / "*.parquet")))
        greek_files = sorted(glob.glob(str(self.root / "greeks" / "*.parquet")))
        info_path = self.root / "contract_info.parquet"
        if not (daily_files and greek_files and info_path.exists()):
            return pd.DataFrame(), pd.DataFrame(), pd.DataFrame()
        daily = pd.concat([pd.read_parquet(f) for f in daily_files], ignore_index=True)
        greeks = pd.concat(
            [pd.read_parquet(f, columns=["code", "date", "delta"]) for f in greek_files],
            ignore_index=True,
        )
        info = pd.read_parquet(info_path)
        return daily, greeks, info

    def build(
        self, *, r: float = 0.02, min_t: float = 0.02, recent_days: int | None = None
    ) -> OptionVolPanel:
        daily, greeks, info = self._load_raw()
        return option_vol_panels(daily, greeks, info, r=r, min_t=min_t, recent_days=recent_days)
