"""CN ETF-option **variance harvesting** — the sell-side book pod A said it could not build.

Pod A (``research/pods/podA_cn_vrp``) measured a real, positive variance risk premium on the
A-share index ETFs (mean VRP ≈ +0.03, IV systematically above subsequent realized vol) and then
REJECTed the only trade it could express with the machinery it had: a *de-risking overlay* that
scaled a long-ETF book up and down. Its post-mortem named the missing piece exactly — "the
harvestable form of the premium is a **seller** (short straddle / variance swap), not a
rebalancing switch". This module is that missing piece: a self-contained, causal simulator for
systematically short (or long) CN ETF-option books, priced off the fornax
``~/dataset/cn_options`` archive and charged option-realistic costs.

Why it lives in ``alpha/`` and not ``data/options/``: :mod:`quant.data.options` is deliberately
scoped as a *panel provider* (ATM IV / skew / VRP inputs to an overlay). This module produces a
**tradable book's return stream** — a strategy, not a feature — which is the ``alpha`` stack's
job. It reuses ``data.options.black_scholes`` for pricing rather than re-deriving it.

What it does, in one pass
-------------------------
1. **Implied vol from settle prices.** The archive's ``greeks_<year>.parquet`` ships
   delta/gamma/vega/theta/rho but *no IV*, so :func:`implied_vol` inverts Black-Scholes on the
   settlement price with a fully vectorized bracketed bisection (the vectorized cousin of Brent
   — monotone in sigma, so bracketing is unconditionally safe where Newton can diverge on deep
   wings). Unlike ``provider.bs_implied_vol`` this takes the *genuine* spot, so away-from-money
   strikes — the entire strangle book — invert correctly.
2. **Contract hygiene.** :func:`standard_contracts` drops the dividend-adjusted (``is_adjust``)
   contracts, which have off-grid strikes and unit sizes and would silently corrupt any
   delta/strike-based selection.
3. **Honest capital.** :func:`short_option_margin` implements the SSE/SZSE initial-margin
   formula. A short-option book's return denominator MUST be posted margin plus a buffer — using
   premium collected instead inflates Sharpe by an order of magnitude.
4. **Honest cost.** :class:`OptionCostTier` models what actually kills option sellers: a fixed
   per-contract commission **plus a relative bid/ask spread that widens with moneyness**.
   Marking and trading at ``settle_price`` with no spread is the optimistic fiction; three tiers
   (``optimistic``/``central``/``pessimistic``) are reported side by side so a strategy that only
   survives the fiction is visibly dead.
5. **The book.** :func:`simulate_variance_harvest` runs a daily loop: mark to settle, roll on a
   time trigger, size to a margin-utilization target, optionally delta-hedge with the underlying
   ETF, optionally gate entry on a causal VRP percentile. It returns a daily return series ready
   to be fed to ``run_experiment`` as a one-column book NAV.

Causality contract (the harness cannot see inside a NAV, so it is enforced here and unit-tested):
every decision taken on date ``d`` uses only rows dated ``<= d``; the resulting position earns
the ``d -> d+1`` mark-to-market. Realized vol, ATM IV and the VRP percentile are all trailing.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Literal

import numpy as np
import pandas as pd
from numpy.typing import NDArray

from quant.data.options.black_scholes import black_scholes_greeks, black_scholes_price

__all__ = [
    "COST_TIERS",
    "CRASH_WINDOWS",
    "ETF_OPTION_MARGIN",
    "INDEX_COST_TIERS",
    "INDEX_OPTION_MARGIN",
    "HarvestConfig",
    "HarvestResult",
    "LegSpec",
    "MarginRule",
    "OptionCostTier",
    "atm_implied_vol",
    "chain_with_iv",
    "close_to_close_vol",
    "implied_vol",
    "option_quotes",
    "option_trade_cost",
    "parity_spot",
    "parkinson_vol",
    "short_option_margin",
    "simulate_variance_harvest",
    "standard_contracts",
    "vrp_percentile",
]

Right = Literal["C", "P"]

#: A-share crash windows the tail of a short-vol book must be reported over.
CRASH_WINDOWS: Mapping[str, tuple[str, str]] = {
    "2015_crash": ("2015-06-12", "2015-09-30"),
    "2016_circuit_breaker": ("2016-01-01", "2016-02-29"),
    "2018_bear": ("2018-01-01", "2018-12-31"),
    "2020_covid": ("2020-02-01", "2020-04-30"),
    "2024_microcap_crash": ("2024-01-01", "2024-02-29"),
}


# --------------------------------------------------------------------------- implied vol ---------
def implied_vol(
    spot: NDArray[np.float64] | pd.Series | Sequence[float] | float,
    strike: NDArray[np.float64] | pd.Series | Sequence[float] | float,
    t: NDArray[np.float64] | pd.Series | Sequence[float] | float,
    price: NDArray[np.float64] | pd.Series | Sequence[float] | float,
    *,
    is_call: NDArray[np.bool_] | pd.Series | Sequence[bool] | bool,
    r: float = 0.02,
    lo: float = 1e-4,
    hi: float = 5.0,
    n_iter: int = 80,
) -> NDArray[np.float64]:
    """Invert Black-Scholes for sigma by **vectorized bracketed bisection**.

    The BS price is strictly increasing in sigma, so a bisection on ``[lo, hi]`` converges
    unconditionally — the property Brent's method exploits, kept here in a form that runs on the
    whole option chain at once instead of one ``scipy.optimize.brentq`` call per contract
    (the tests pin this against ``brentq`` element-wise). ``n_iter=80`` bisections shrink the
    5.0-wide bracket below 1e-15, i.e. to float resolution.

    Returns ``NaN`` where sigma is **not identifiable**: expired (``t <= 0``), non-positive price,
    a price outside the no-arbitrage band ``[intrinsic, upper bound]`` (stale/limit prints), or a
    price sitting within float noise of a band edge — a deep-ITM short-dated contract trades at
    intrinsic to machine precision, so *every* sigma reprices it and any number returned there
    would be fiction. Clipping instead of NaN-ing is how a wing IV of 0.0001 or 5.0 sneaks into a
    VRP average and manufactures a premium.
    """
    s = np.asarray(spot, dtype=float)
    k = np.asarray(strike, dtype=float)
    tt = np.asarray(t, dtype=float)
    target = np.asarray(price, dtype=float)
    call = np.asarray(is_call, dtype=bool)
    shape = np.broadcast(s, k, tt, target, call).shape
    s, k, tt, target, call = (
        np.broadcast_to(s, shape).astype(float),
        np.broadcast_to(k, shape).astype(float),
        np.broadcast_to(tt, shape).astype(float),
        np.broadcast_to(target, shape).astype(float),
        np.broadcast_to(call, shape),
    )

    with np.errstate(invalid="ignore", divide="ignore"):
        p_lo = black_scholes_price(s, k, tt, np.full(shape, lo), is_call=call, r=r)
        p_hi = black_scholes_price(s, k, tt, np.full(shape, hi), is_call=call, r=r)
    # identifiability tolerance, scaled to the underlying's price level (CNY-denominated ETFs
    # trade near 3, crypto forwards near 1e4 — a fixed absolute epsilon would be wrong for one).
    eps = 1e-10 * np.maximum(s, 1.0)
    ok = (
        np.isfinite(target)
        & np.isfinite(s)
        & np.isfinite(k)
        & (tt > 0.0)
        & (s > 0.0)
        & (k > 0.0)
        & (target > 0.0)
        & (target - p_lo > eps)
        & (p_hi - target > eps)
    )

    a = np.full(shape, lo)
    b = np.full(shape, hi)
    for _ in range(int(n_iter)):
        mid = 0.5 * (a + b)
        with np.errstate(invalid="ignore", divide="ignore"):
            pm = black_scholes_price(s, k, tt, mid, is_call=call, r=r)
        too_cheap = pm < target
        a = np.where(too_cheap, mid, a)
        b = np.where(too_cheap, b, mid)
    out = 0.5 * (a + b)
    return np.asarray(np.where(ok, out, np.nan), dtype=np.float64)


def close_to_close_vol(close: pd.Series, window: int, periods_per_year: int) -> pd.Series:
    """Trailing annualized close-to-close realized vol. ``fill_method=None`` — never bridge gaps."""
    rets = close.pct_change(fill_method=None)
    return rets.rolling(window, min_periods=max(5, window // 2)).std() * math.sqrt(periods_per_year)


def parkinson_vol(high: pd.Series, low: pd.Series, window: int, periods_per_year: int) -> pd.Series:
    """Trailing annualized Parkinson (high/low range) vol — ~5x more efficient than close-to-close.

    ``sigma^2 = mean(ln(H/L)^2) / (4 ln 2)`` per bar, annualized. Undefined bars (H<=0, L<=0,
    H<L) drop out rather than contaminating the window."""
    ratio = np.log(high.where(high > 0) / low.where(low > 0))
    sq = (ratio**2).where(ratio.notna() & (ratio >= 0))
    var = sq.rolling(window, min_periods=max(5, window // 2)).mean() / (4.0 * math.log(2.0))
    return np.sqrt(var * periods_per_year)


def vrp_percentile(vrp: pd.Series, window: int) -> pd.Series:
    """Causal trailing percentile rank of the VRP series in ``[0, 1]`` (NaN during warm-up).

    Rank of today's value among the trailing ``window`` observations *including today* — all of
    which are known at today's close, so the gate it feeds is causal."""

    def _rank(values: NDArray[np.float64]) -> float:
        last = values[-1]
        if not np.isfinite(last):
            return float("nan")
        finite = values[np.isfinite(values)]
        if len(finite) < 2:
            return float("nan")
        return float((finite <= last).mean())

    return vrp.rolling(window, min_periods=max(20, window // 4)).apply(_rank, raw=True)


# ------------------------------------------------------------------------ contract hygiene -------
def standard_contracts(
    info: pd.DataFrame, *, underlying: str | None = None, drop_adjusted: bool = True
) -> pd.DataFrame:
    """The tradable, *standard* slice of ``contract_info.parquet``.

    ``is_adjust != 0`` marks a dividend-adjusted contract: the exchange re-strikes and re-sizes
    it after an ETF distribution, so its strike is off-grid and its ``contract_unit`` is no
    longer 10000. Selecting by delta or moneyness across a mixed pool silently mixes two
    instruments, so these are dropped by default (the flag exists so a robustness arm can
    measure how much of the chain that removes). Dates are normalized to tz-aware UTC and the
    schema is reduced to the columns the simulator needs.
    """
    df = info.copy()
    if drop_adjusted and "is_adjust" in df.columns:
        adj = pd.to_numeric(df["is_adjust"], errors="coerce").fillna(0.0)
        df = df[adj == 0.0]
    if underlying is not None and "underlying_symbol" in df.columns:
        base = str(underlying).split(".")[0]
        df = df[df["underlying_symbol"].astype(str).str.split(".").str[0] == base]
    for col in ("list_date", "expire_date", "last_trade_date", "exercise_date", "delist_date"):
        if col in df.columns:
            df[col] = pd.to_datetime(df[col], errors="coerce", utc=True)
    if "contract_type" in df.columns:
        text = df["contract_type"].astype(str).str.upper()
        df["right"] = np.where(
            text.str.startswith("C") | text.str.contains("认购"),
            "C",
            np.where(text.str.startswith("P") | text.str.contains("认沽"), "P", ""),
        )
        df = df[df["right"].isin(["C", "P"])]
    if "exercise_price" in df.columns:
        df["strike"] = pd.to_numeric(df["exercise_price"], errors="coerce")
    if "contract_unit" in df.columns:
        df["unit"] = pd.to_numeric(df["contract_unit"], errors="coerce").fillna(10000.0)
    else:
        df["unit"] = 10000.0
    df = df[df["strike"].notna() & (df["strike"] > 0)]
    return df.reset_index(drop=True)


def option_quotes(
    daily: pd.DataFrame,
    info: pd.DataFrame,
    *,
    underlying: str | None = None,
    price_col: str = "settle_price",
) -> pd.DataFrame:
    """Daily option quotes joined to their (standard, non-dividend-adjusted) contract terms.

    The half of :func:`chain_with_iv` that needs no underlying price — split out because the
    put-call-parity spot solver (:func:`parity_spot`) must run *before* a spot exists.
    """
    q = daily.copy()
    q["date"] = pd.to_datetime(q["date"], errors="coerce", utc=True)
    q = q[q["date"].notna()]
    q["settle"] = pd.to_numeric(q.get(price_col, q.get("close")), errors="coerce")
    for col in ("volume", "money", "open_interest", "position"):
        if col in q.columns:
            q[col] = pd.to_numeric(q[col], errors="coerce")
    if "open_interest" not in q.columns and "position" in q.columns:
        q["open_interest"] = q["position"]
    terms = standard_contracts(info, underlying=underlying)
    last_trade = terms.get("last_trade_date")
    if last_trade is None:
        last_trade = terms["expire_date"]
    terms = terms.assign(last_trade=pd.to_datetime(last_trade, utc=True))
    keep = ["code", "right", "strike", "unit", "expire_date", "last_trade"]
    out = q.merge(terms[keep], on="code", how="inner")
    return out[out["settle"].notna()].reset_index(drop=True)


def parity_spot(
    quotes: pd.DataFrame, *, r: float = 0.02, min_strikes: int = 3, calendar_year: float = 365.0
) -> pd.DataFrame:
    """Put-call-parity **implied spot**, per ``(date, expiry)`` — the self-consistent underlying.

    On fornax the ETF underlyings of the option archive (``510050.XSHG`` …) are *absent* from
    ``cn_stock/daily/price`` (that directory holds the 5511 single stocks only), and ``fund_nav``
    is NAV, not the traded secondary price. Parity solves the problem with the option data alone:

        ``C - K_disc·(...)`` … precisely, ``C - P = S·e^{-qT} - K·e^{-rT}``

    so regressing ``C - P`` on ``K`` across the strikes of one ``(date, expiry)`` slice gives an
    intercept ``a = S·e^{-qT}`` (the dividend-adjusted spot) and slope ``b = -e^{-rT}``. The
    intercept is exactly the "spot" Black-Scholes wants — dividends already netted out — so
    downstream IV/delta are internally consistent by construction, with no exchange-suffix,
    adjustment-factor or NAV-vs-price mismatch to get wrong.

    Returns ``date, last_trade, spot_eff, n_strikes, implied_disc, disc_err``: ``implied_disc`` is
    the fitted ``-b`` (should equal ``e^{-rT}``) and ``disc_err`` its deviation — a free
    data-quality receipt. Slices with fewer than ``min_strikes`` matched call/put pairs are
    dropped.
    """
    q = quotes[["date", "last_trade", "right", "strike", "settle"]].copy()
    wide = q.pivot_table(
        index=["date", "last_trade", "strike"], columns="right", values="settle", aggfunc="first"
    )
    if "C" not in wide.columns or "P" not in wide.columns:
        return pd.DataFrame(
            columns=["date", "last_trade", "spot_eff", "n_strikes", "implied_disc", "disc_err"]
        )
    wide = wide.dropna(subset=["C", "P"]).reset_index()
    wide["y"] = wide["C"] - wide["P"]
    rows: list[dict[str, object]] = []
    for (d, exp), g in wide.groupby(["date", "last_trade"], sort=True):
        if len(g) < min_strikes:
            continue
        x = g["strike"].to_numpy(dtype=float)
        y = g["y"].to_numpy(dtype=float)
        b, a = np.polyfit(x, y, 1)
        ttm = max((pd.Timestamp(exp) - pd.Timestamp(d)).days, 0) / calendar_year
        rows.append(
            {
                "date": pd.Timestamp(d),
                "last_trade": pd.Timestamp(exp),
                "spot_eff": float(a),
                "n_strikes": len(g),
                "implied_disc": float(-b),
                "disc_err": float(-b - math.exp(-r * ttm)),
            }
        )
    return pd.DataFrame(rows)


def chain_with_iv(
    daily: pd.DataFrame,
    info: pd.DataFrame,
    spot: pd.Series | pd.DataFrame,
    *,
    greeks: pd.DataFrame | None = None,
    underlying: str | None = None,
    r: float = 0.02,
    price_col: str = "settle_price",
    calendar_year: float = 365.0,
) -> pd.DataFrame:
    """Join daily option quotes + contract terms + (optional) archive greeks into one tidy chain.

    Output columns: ``date, code, right, strike, unit, expiry, last_trade, settle, volume, money,
    open_interest, spot, ttm, iv, delta, moneyness``. ``ttm`` is calendar year-fraction to the
    last trading date; ``iv`` is the :func:`implied_vol` inversion off the genuine spot; ``delta``
    prefers the archive's own greek and falls back to the BS delta implied by ``iv`` (so a chain
    with no greeks table still selects by delta). ``moneyness = ln(strike / spot)``.

    ``spot`` is either a date-indexed Series (an index level from ``index_daily``) **or** the
    per-``(date, last_trade)`` frame returned by :func:`parity_spot` — the latter is the
    preferred source for ETF options, whose underlying price is not in the fornax stock archive.
    """
    chain = option_quotes(daily, info, underlying=underlying, price_col=price_col)
    if isinstance(spot, pd.DataFrame):
        cols = ["date", "last_trade", "spot_eff"]
        chain = chain.merge(spot[cols], on=["date", "last_trade"], how="left")
        chain["spot"] = chain.pop("spot_eff")
    else:
        sp = spot.copy()
        sp.index = pd.to_datetime(sp.index, utc=True)
        chain["spot"] = chain["date"].map(sp.to_dict())
    chain = chain[chain["spot"].notna() & (chain["spot"] > 0) & chain["settle"].notna()]
    ttm = (chain["last_trade"] - chain["date"]).dt.days.astype(float) / calendar_year
    chain["ttm"] = ttm
    is_call = (chain["right"] == "C").to_numpy()
    chain["iv"] = implied_vol(
        chain["spot"].to_numpy(dtype=float),
        chain["strike"].to_numpy(dtype=float),
        chain["ttm"].to_numpy(dtype=float),
        chain["settle"].to_numpy(dtype=float),
        is_call=is_call,
        r=r,
    )
    bs_delta = black_scholes_greeks(
        chain["spot"].to_numpy(dtype=float),
        chain["strike"].to_numpy(dtype=float),
        chain["ttm"].to_numpy(dtype=float),
        np.nan_to_num(chain["iv"].to_numpy(dtype=float), nan=0.25),
        is_call=is_call,
        r=r,
    ).delta
    if greeks is not None and not greeks.empty and "delta" in greeks.columns:
        g = greeks.copy()
        g["date"] = pd.to_datetime(g["date"], errors="coerce", utc=True)
        chain = chain.merge(g[["code", "date", "delta"]], on=["code", "date"], how="left")
        chain["delta"] = pd.to_numeric(chain["delta"], errors="coerce").fillna(
            pd.Series(bs_delta, index=chain.index)
        )
    else:
        chain["delta"] = bs_delta
    chain["moneyness"] = np.log(
        chain["strike"].to_numpy(dtype=float) / chain["spot"].to_numpy(dtype=float)
    )
    cols = [
        "date",
        "code",
        "right",
        "strike",
        "unit",
        "expire_date",
        "last_trade",
        "settle",
        "spot",
        "ttm",
        "iv",
        "delta",
        "moneyness",
    ]
    for extra in ("volume", "money", "open_interest"):
        if extra in chain.columns:
            cols.append(extra)
    return chain[cols].sort_values(["date", "code"]).reset_index(drop=True)


def atm_implied_vol(chain: pd.DataFrame, *, ttm_window: tuple[float, float]) -> pd.Series:
    """Per-date ATM implied vol: the mean IV of the most-ATM call and put in the ttm window.

    "Most ATM" = smallest ``|delta| - 0.5``, matching ``data.options.provider``'s convention so
    this pod's VRP is directly comparable to pod A's.
    """
    lo, hi = ttm_window
    sub = chain[(chain["ttm"] >= lo) & (chain["ttm"] <= hi) & chain["iv"].notna()].copy()
    if sub.empty:
        return pd.Series(dtype=float)
    sub["atm_dist"] = (sub["delta"].abs() - 0.5).abs()
    picked = sub.sort_values("atm_dist").groupby(["date", "right"], as_index=False).first()
    return picked.groupby("date")["iv"].mean().sort_index()


# ------------------------------------------------------------------------------ margin -----------
@dataclass(frozen=True)
class MarginRule:
    """An exchange's short-option initial-margin parameters.

    Both CN venues use the same shape — ``premium + max(pct·S - OTM, floor)`` — with different
    constants, so one rule object covers both instead of two near-duplicate formulas.
    """

    name: str
    spot_pct: float  #: the ``12%`` (SSE ETF) / ``10%`` (CFFEX index) coefficient on spot
    floor_pct: float  #: the ``7%`` (SSE) / ``5%`` (CFFEX) minimum-guarantee coefficient
    put_floor_on_strike: bool = True  #: SSE prices the put floor off K, CFFEX off S
    cap_put_at_strike: bool = True  #: SSE caps a short put at full exercise cash; CFFEX does not


#: SSE / SZSE ETF options (510050, 510300, 159919 …).
ETF_OPTION_MARGIN = MarginRule("sse_etf", 0.12, 0.07, True, True)
#: CFFEX index options (IO on 000300, MO on 000852, HO on 000016) — cash-settled.
INDEX_OPTION_MARGIN = MarginRule("cffex_index", 0.10, 0.05, False, False)


def short_option_margin(
    premium: NDArray[np.float64] | pd.Series | float,
    spot: NDArray[np.float64] | pd.Series | float,
    strike: NDArray[np.float64] | pd.Series | float,
    *,
    is_call: NDArray[np.bool_] | pd.Series | bool,
    unit: float = 10000.0,
    rule: MarginRule = ETF_OPTION_MARGIN,
) -> NDArray[np.float64]:
    """Exchange **initial margin** for one short option contract, in CNY.

    SSE/SZSE ETF options (:data:`ETF_OPTION_MARGIN`, the default):

    * short call: ``[premium + max(12%·S - OTM, 7%·S)] · unit``
    * short put:  ``min{premium + max(12%·S - OTM, 7%·K), K} · unit``

    CFFEX index options (:data:`INDEX_OPTION_MARGIN`) use ``10%`` / ``5%``, price the put floor
    off spot, and have no cash-secured cap (they are cash-settled).

    ``OTM`` is the out-of-the-money amount (``max(K - S, 0)`` for a call, ``max(S - K, 0)`` for a
    put). This is the number that belongs in a short-vol book's return denominator — quoting
    returns on premium *collected* instead is the single most common way option-selling Sharpes
    get inflated by an order of magnitude.
    """
    p = np.asarray(premium, dtype=float)
    s = np.asarray(spot, dtype=float)
    k = np.asarray(strike, dtype=float)
    call = np.asarray(is_call, dtype=bool)
    otm = np.where(call, np.maximum(k - s, 0.0), np.maximum(s - k, 0.0))
    put_base = k if rule.put_floor_on_strike else s
    floor = np.where(call, rule.floor_pct * s, rule.floor_pct * put_base)
    core = p + np.maximum(rule.spot_pct * s - otm, floor)
    capped = np.where(call | (not rule.cap_put_at_strike), core, np.minimum(core, k))
    return np.asarray(capped * float(unit), dtype=np.float64)


# ------------------------------------------------------------------------------- costs -----------
@dataclass(frozen=True)
class OptionCostTier:
    """What it actually costs to trade a CN ETF option, one side.

    Options are **spread-dominated**, not commission-dominated: a 0.02-CNY-wide market on a
    0.03-CNY deep-OTM put is a ~33% half-spread. Marking and transacting at ``settle_price``
    (as the raw archive invites) prices that at zero. This tier therefore charges

        ``per_contract_fee`` (CNY, flat)  +  ``spread_pct * premium * unit``

    with ``spread_pct = clip(atm_spread_pct + moneyness_slope * |ln(K/S)|, atm, max_spread_pct)``
    — i.e. the relative half-spread widens as the contract goes further out of the money, which
    is exactly where a strangle seller lives. ``hedge_bps`` is the single-side cost of the
    underlying-ETF delta hedge (A-share measured central = 21.1 bps).
    """

    name: str
    per_contract_fee: float
    atm_spread_pct: float
    max_spread_pct: float
    moneyness_slope: float
    hedge_bps: float

    def spread_pct(self, moneyness: NDArray[np.float64] | pd.Series | float) -> NDArray[np.float64]:
        """Relative half-spread (fraction of premium) at each ``ln(K/S)``."""
        m = np.abs(np.asarray(moneyness, dtype=float))
        return np.asarray(
            np.clip(
                self.atm_spread_pct + self.moneyness_slope * m,
                self.atm_spread_pct,
                self.max_spread_pct,
            ),
            dtype=np.float64,
        )


#: Three cost tiers for **SSE/SZSE ETF options**, reported side by side. ``central`` is the honest
#: default; a strategy that only lives under ``optimistic`` (near-zero spread) is a REJECT, not a
#: discovery. ``hedge_bps`` is the ETF delta-hedge leg (A-share measured 10 / 21.1 / 45 bps).
COST_TIERS: Mapping[str, OptionCostTier] = {
    "optimistic": OptionCostTier("optimistic", 1.7, 0.02, 0.06, 0.30, 10.0),
    "central": OptionCostTier("central", 2.0, 0.05, 0.15, 0.75, 21.1),
    "pessimistic": OptionCostTier("pessimistic", 5.0, 0.10, 0.30, 1.50, 45.0),
}

#: Three cost tiers for **CFFEX index options** (IO / MO / HO). Commission is per-lot and much
#: larger in CNY (the multiplier is 100 CNY per index point, so one lot is a ~1e5-CNY notional),
#: while the delta hedge is an index *future* (IF/IC/IM) — cheap: commission ~0.23bps plus one
#: tick of impact, so 3 / 6 / 12 bps single side. Basis risk of the futures hedge is NOT modeled.
INDEX_COST_TIERS: Mapping[str, OptionCostTier] = {
    "optimistic": OptionCostTier("optimistic", 15.0, 0.02, 0.06, 0.30, 3.0),
    "central": OptionCostTier("central", 30.0, 0.05, 0.15, 0.75, 6.0),
    "pessimistic": OptionCostTier("pessimistic", 60.0, 0.10, 0.30, 1.50, 12.0),
}


def option_trade_cost(
    n_contracts: float,
    premium: float,
    moneyness: float,
    unit: float,
    tier: OptionCostTier,
) -> float:
    """Cost in CNY of trading ``n_contracts`` of one option leg, one side."""
    n = abs(float(n_contracts))
    if n <= 0:
        return 0.0
    spread = float(tier.spread_pct(moneyness))
    return n * (tier.per_contract_fee + spread * max(float(premium), 0.0) * float(unit))


# ------------------------------------------------------------------------------ the book ---------
@dataclass(frozen=True)
class LegSpec:
    """One option leg of the repeating structure: which right, which delta, long or short."""

    right: Right
    target_delta: float
    qty: int  #: +1 long / -1 short, per unit of the structure


@dataclass(frozen=True)
class HarvestConfig:
    """A variance-harvest book. Defaults = the pre-registered delta-neutral short strangle."""

    legs: tuple[LegSpec, ...]
    delta_hedge: bool = True
    hedge_band: float = 0.03  #: rebalance when |hedge drift| exceeds this fraction of equity
    roll_ttm_days: int = 5  #: roll out when the front structure has this many days left
    target_ttm_days: int = 30
    ttm_window_days: tuple[int, int] = (16, 60)
    margin_util: float = 0.30  #: fraction of equity posted as initial margin at entry
    margin_buffer: float = 0.50  #: extra capital held per CNY of margin (variation-margin cushion)
    min_open_interest: float = 100.0
    rv_window: int = 21
    vrp_window: int = 252
    vrp_entry_percentile: float | None = None  #: gate entries on the trailing VRP rank
    initial_capital: float = 1_000_000.0
    hedge_lot: float = 100.0  #: hedge granularity — A-share ETF lot 100; IF future 300 index units
    margin_rule: MarginRule = ETF_OPTION_MARGIN
    ruin_floor: float = 0.05  #: stop trading below this fraction of initial capital
    risk_free: float = 0.02


@dataclass
class _Leg:
    code: str
    right: Right
    strike: float
    unit: float
    qty: float  #: signed contracts actually held
    last_trade: pd.Timestamp
    mark: float
    moneyness: float


#: Dated observations the book needs before its return stream may be read as a *verdict*.
#: Below this the estimator is not merely noisy, it is uninformative — see
#: ``research/crypto_sellvol_sample_size.py`` for the standard-error arithmetic. Callers may
#: lower the floor via ``min_span_days`` to obtain *diagnostic* quantities (dispersion, tail
#: shape, roll mechanics), and every such run is stamped ``diagnostics["exploratory"] = True``
#: so a short-sample number can never be quoted as a decision.
VERDICT_SPAN_DAYS = 60


@dataclass(frozen=True)
class HarvestResult:
    """A simulated book: daily returns on posted capital + the diagnostics that judge it."""

    returns: pd.Series
    nav: pd.Series
    trades: pd.DataFrame
    diagnostics: dict[str, object] = field(default_factory=dict)


def _intrinsic(right: Right, spot: float, strike: float) -> float:
    return max(spot - strike, 0.0) if right == "C" else max(strike - spot, 0.0)


def _pick_leg(
    day: pd.DataFrame, spec: LegSpec, expiry: pd.Timestamp, min_oi: float
) -> pd.Series | None:
    """The contract on ``expiry`` whose delta is closest to ``spec.target_delta``."""
    sub = day[(day["right"] == spec.right) & (day["last_trade"] == expiry)]
    sub = sub[(sub["settle"] > 0.0) & sub["delta"].notna()]
    if "open_interest" in sub.columns:
        oi = pd.to_numeric(sub["open_interest"], errors="coerce").fillna(0.0)
        liquid = sub[oi >= min_oi]
        if not liquid.empty:
            sub = liquid
    if sub.empty:
        return None
    idx = (sub["delta"] - spec.target_delta).abs().idxmin()
    row = sub.loc[idx]
    assert isinstance(row, pd.Series)
    return row


def simulate_variance_harvest(
    chain: pd.DataFrame,
    spot: pd.Series,
    config: HarvestConfig,
    *,
    tier: OptionCostTier,
    periods_per_year: int = 243,
    min_span_days: int = VERDICT_SPAN_DAYS,
) -> HarvestResult:
    """Run the daily variance-harvest book and return its return stream + tail diagnostics.

    The loop, per date ``d`` (everything read is dated ``<= d``; the position earns ``d -> d+1``):

    1. mark held legs to today's ``settle`` (or intrinsic if the quote vanished / it expired) and
       the ETF hedge to today's spot -> today's P&L, booked against yesterday's equity;
    2. if the structure is inside ``roll_ttm_days`` of its last trading day, close every leg
       (paying commission + moneyness-scaled spread);
    3. if flat and the VRP gate (if any) is open, pick the expiry nearest ``target_ttm_days``,
       select each leg by target delta, size ``n`` contracts so posted margin x
       ``(1 + margin_buffer)`` equals ``margin_util`` x equity, and pay entry cost;
    4. if ``delta_hedge``, move the ETF hedge to ``-Σ q·unit·δ`` rounded to lots, whenever the
       drift exceeds ``hedge_band`` x equity, paying ``hedge_bps``.

    Ruin is *reported*, not hidden: if equity falls below ``ruin_floor`` x initial capital the
    book stops trading and ``diagnostics["ruined"]`` is True.

    ``min_span_days`` is the refusal floor: below it no book is produced at all
    (``diagnostics["error"] == "short span"``). It defaults to :data:`VERDICT_SPAN_DAYS` and may
    be lowered only to extract *diagnostics* from a short sample — dispersion, tail shape, roll
    mechanics — never a verdict. Any run below :data:`VERDICT_SPAN_DAYS` carries
    ``diagnostics["exploratory"] = True`` so the distinction survives into whatever reads it.
    """
    if chain.empty:
        return HarvestResult(
            pd.Series(dtype=float), pd.Series(dtype=float), pd.DataFrame(), {"error": "empty chain"}
        )

    sp = spot.copy()
    sp.index = pd.to_datetime(sp.index, utc=True)
    sp = sp.sort_index().dropna()
    dates = pd.DatetimeIndex(sorted(set(chain["date"].unique()) & set(sp.index)))
    if len(dates) < min_span_days:
        return HarvestResult(
            pd.Series(dtype=float),
            pd.Series(dtype=float),
            pd.DataFrame(),
            {"error": "short span", "span_days": len(dates), "min_span_days": min_span_days},
        )
    exploratory = len(dates) < VERDICT_SPAN_DAYS

    by_date: dict[pd.Timestamp, pd.DataFrame] = {
        pd.Timestamp(d): g for d, g in chain.groupby("date", sort=True)
    }
    rv = close_to_close_vol(sp, config.rv_window, periods_per_year)
    ttm_lo, ttm_hi = (config.ttm_window_days[0] / 365.0, config.ttm_window_days[1] / 365.0)
    atm_iv = atm_implied_vol(chain, ttm_window=(ttm_lo, ttm_hi)).reindex(dates)
    vrp = (atm_iv - rv.reindex(dates)).astype(float)
    vrp_rank = vrp_percentile(vrp, config.vrp_window)

    equity = float(config.initial_capital)
    legs: list[_Leg] = []
    hedge_shares = 0.0
    prev_spot = float(sp.loc[dates[0]])
    ruined = False
    rets: list[float] = []
    navs: list[float] = []
    trade_rows: list[dict[str, object]] = []
    n_rolls = 0
    n_gate_blocked = 0
    margin_used: list[float] = []
    capacity_cny: list[float] = []

    for d in dates:
        day = by_date.get(pd.Timestamp(d))
        spot_t = float(sp.loc[d])
        pnl = 0.0

        # --- 1. mark to market -------------------------------------------------------------
        quotes = (
            day.set_index("code") if day is not None and not day.empty else pd.DataFrame().head(0)
        )
        for leg in legs:
            if leg.code in quotes.index:
                mark = float(quotes.loc[leg.code, "settle"])
            else:
                mark = _intrinsic(leg.right, spot_t, leg.strike)
            pnl += leg.qty * leg.unit * (mark - leg.mark)
            leg.mark = mark
        pnl += hedge_shares * (spot_t - prev_spot)
        prev_spot = spot_t

        prev_equity = equity
        equity += pnl
        if not ruined and equity <= config.ruin_floor * config.initial_capital:
            ruined = True

        # --- 2. roll / close ----------------------------------------------------------------
        cost = 0.0
        if legs:
            days_left = min((leg.last_trade - d).days for leg in legs)
            if days_left <= config.roll_ttm_days or ruined:
                for leg in legs:
                    cost += option_trade_cost(leg.qty, leg.mark, leg.moneyness, leg.unit, tier)
                legs = []

        # --- 3. open --------------------------------------------------------------------
        if not legs and not ruined and day is not None and not day.empty:
            rank = float(vrp_rank.get(d, float("nan")))
            gate_ok = config.vrp_entry_percentile is None or (
                np.isfinite(rank) and rank >= config.vrp_entry_percentile
            )
            if not gate_ok:
                n_gate_blocked += 1
            else:
                cand = day[(day["ttm"] >= ttm_lo) & (day["ttm"] <= ttm_hi)]
                if not cand.empty:
                    target = config.target_ttm_days / 365.0
                    expiries = cand.groupby("last_trade")["ttm"].first()
                    expiry = pd.Timestamp((expiries - target).abs().idxmin())
                    picks: list[tuple[LegSpec, pd.Series]] = []
                    for spec in config.legs:
                        row = _pick_leg(cand, spec, expiry, config.min_open_interest)
                        if row is None:
                            picks = []
                            break
                        picks.append((spec, row))
                    if picks:
                        per_unit_capital = 0.0
                        for spec, row in picks:
                            prem = float(row["settle"])
                            unit = float(row["unit"])
                            if spec.qty < 0:
                                per_unit_capital += float(
                                    short_option_margin(
                                        prem,
                                        spot_t,
                                        float(row["strike"]),
                                        is_call=(spec.right == "C"),
                                        unit=unit,
                                        rule=config.margin_rule,
                                    )
                                )
                            else:
                                per_unit_capital += prem * unit
                        need = per_unit_capital * (1.0 + config.margin_buffer)
                        n = math.floor(equity * config.margin_util / need) if need > 0 else 0
                        if n >= 1:
                            n_rolls += 1
                            margin_used.append(n * per_unit_capital / equity)
                            for spec, row in picks:
                                qty = float(n * spec.qty)
                                unit = float(row["unit"])
                                prem = float(row["settle"])
                                mny = float(row["moneyness"])
                                cost += option_trade_cost(qty, prem, mny, unit, tier)
                                legs.append(
                                    _Leg(
                                        code=str(row["code"]),
                                        right=spec.right,
                                        strike=float(row["strike"]),
                                        unit=unit,
                                        qty=qty,
                                        last_trade=pd.Timestamp(row["last_trade"]),
                                        mark=prem,
                                        moneyness=mny,
                                    )
                                )
                                trade_rows.append(
                                    {
                                        "date": d,
                                        "code": str(row["code"]),
                                        "right": spec.right,
                                        "strike": float(row["strike"]),
                                        "qty": qty,
                                        "premium": prem,
                                        "delta": float(row["delta"]),
                                        "iv": float(row["iv"]) if pd.notna(row["iv"]) else np.nan,
                                        "ttm": float(row["ttm"]),
                                    }
                                )
                                money = float(row.get("money", np.nan))
                                if np.isfinite(money) and money > 0 and per_unit_capital > 0:
                                    # 1% participation in this contract's own daily turnover ->
                                    # max structures tradable -> max equity the book supports.
                                    max_contracts = 0.01 * money / max(prem * unit, 1e-9)
                                    capacity_cny.append(
                                        max_contracts
                                        * per_unit_capital
                                        * (1.0 + config.margin_buffer)
                                        / config.margin_util
                                    )

        # --- 4. delta hedge ----------------------------------------------------------------
        if config.delta_hedge and not ruined:
            target_shares = 0.0
            if legs and day is not None and not day.empty:
                for leg in legs:
                    if leg.code in quotes.index:
                        dlt = float(quotes.loc[leg.code, "delta"])
                    else:
                        dlt = 1.0 if _intrinsic(leg.right, spot_t, leg.strike) > 0 else 0.0
                        dlt = dlt if leg.right == "C" else -dlt
                    target_shares -= leg.qty * leg.unit * dlt
            target_shares = float(np.round(target_shares / config.hedge_lot) * config.hedge_lot)
            drift = abs(target_shares - hedge_shares) * spot_t
            if drift > config.hedge_band * equity or (not legs and hedge_shares != 0.0):
                cost += drift * tier.hedge_bps / 10_000.0
                hedge_shares = target_shares
        elif hedge_shares != 0.0:
            cost += abs(hedge_shares) * spot_t * tier.hedge_bps / 10_000.0
            hedge_shares = 0.0

        equity -= cost
        pnl -= cost
        rets.append(pnl / prev_equity if prev_equity > 0 else 0.0)
        navs.append(max(equity, 0.0))

    ret = pd.Series(rets, index=dates, name="ret")
    # A daily loss worse than -95% is ruin, not a return: clip so the NAV stays well-defined and
    # the clip count is surfaced rather than smoothed away.
    n_clipped = int((ret < -0.95).sum())
    ret = ret.clip(lower=-0.95)
    nav = pd.Series(navs, index=dates, name="nav")

    diag: dict[str, object] = {
        "n_days": len(ret),
        "exploratory": exploratory,
        "n_rolls": n_rolls,
        "n_gate_blocked_days": n_gate_blocked,
        "ruined": bool(ruined),
        "n_daily_clipped": n_clipped,
        "final_equity_mult": float(nav.iloc[-1] / config.initial_capital) if len(nav) else np.nan,
        "mean_margin_util": float(np.mean(margin_used)) if margin_used else float("nan"),
        "worst_day": float(ret.min()) if len(ret) else float("nan"),
        "best_day": float(ret.max()) if len(ret) else float("nan"),
        "mean_vrp": float(vrp.mean(skipna=True)),
        "vrp_positive_frac": float((vrp > 0).mean()),
        "capacity_cny_p05": float(np.percentile(capacity_cny, 5)) if capacity_cny else float("nan"),
        "capacity_cny_median": float(np.median(capacity_cny)) if capacity_cny else float("nan"),
    }
    return HarvestResult(returns=ret, nav=nav, trades=pd.DataFrame(trade_rows), diagnostics=diag)
