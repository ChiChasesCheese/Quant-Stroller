"""Per-leg carry inputs for books built on raw ``INDX`` price indices (qs-kuuy.9).

The data-layer half of :class:`quant.core.financing.CarryConvention`. That class is pure
arithmetic — given a class per leg and an annual credit per leg, it charges the book. *Which*
class an index belongs to and *what* its credit was on a given day are data questions: they read
the raw zone (fornax-only) and the committed macro store, so they live here.

What each ``INDX`` leg actually is (verified against the archive, not assumed):

* most country indices (``GSPC``, ``N225``, ``HSI``, ``KS11``, ``TWII``, ``AORD``, ``GSPTSE``,
  ``AEX``) are **price** indices — a future on them earns the dividend the series omits;
* ``GDAXI`` is the DAX **performance** (total-return) index — ``GDAXIP`` is its price sibling — so
  it earns no extra dividend credit;
* ``SPGSCI`` is the S&P GSCI **spot** index, not the excess-return index: it ends 2024 at 549.6
  against 3656.0 for ``SPGSCITR``, and between 1990 and 2024 the spot index rose 2.5x while the
  TR rose 1.5x — impossible for an ER index (TR = ER + T-bill > ER). A future earns spot + roll,
  so the leg's credit is ``TR - spot`` (collateral yield + roll yield), financed like any long;
* ``NYICDX`` is the ICE US Dollar Index (spot). Held through forwards it pays no financing and
  earns the USD-minus-basket short-rate differential.

Credits come from the best source the archive holds per leg, in this order: an ``INDX``
total-return sibling (exact, per bar), a US-listed country ETF's realized distribution yield
(trailing year; a lower bound — distributions are net of the fund's fee and of withholding tax),
or the macro store's per-currency short rates. Where none covers a date the credit is ``NaN``:
the charge treats it as zero and the ledger reports the coverage — it is never imputed here.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Literal

import numpy as np
import pandas as pd

from quant.core.financing import CarryConvention, year_fractions

if TYPE_CHECKING:  # pragma: no cover - annotation only; the runtime import stays lazy
    from quant.data.macro.store import MacroStore

#: ICE US Dollar Index basket weights (fixed since 1999; EUR inherited its legacy members'
#: combined weight). Base currency USD, so a LONG unit earns ``r_USD - Σ w·r_ccy``.
DXY_WEIGHTS: dict[str, float] = {
    "EUR": 0.576,
    "JPY": 0.136,
    "GBP": 0.119,
    "CAD": 0.091,
    "SEK": 0.042,
    "CHF": 0.036,
}

#: A per-bar ``TR - price`` gap above this is a vendor misprint, not income. Generous on purpose:
#: the GSCI spot index jumps on its monthly contract switch while the TR does not, and that jump
#: IS the roll yield — a tight screen would delete the very carry it is meant to measure.
_MAX_BAR_GAP = 0.10
#: A one-day adjusted-vs-raw gap above this on an ETF is a split, not a distribution.
_MAX_DISTRIBUTION = 0.15


@dataclass(frozen=True)
class LegSpec:
    """How one ``INDX`` leg's carry is measured."""

    carry_class: str
    total_return: str | None = None  # INDX total-return sibling: credit = TR - price, per bar
    tr_price: str | None = None  # the sibling's own price index, when it is not the leg itself
    etf: str | None = None  # US-listed ETF whose distribution yield proxies the dividend
    fx_basket: Mapping[str, float] | None = None  # quote-currency weights; base is USD
    #: Long-history fills (qs-2ytu.7), in precedence order, applied ONLY to dates the primary
    #: source above leaves unmeasured — never over a measured value. Tokens:
    #: ``"INDX:<code>"`` (a TR sibling of this same index, per bar), ``"shiller"`` (S&P D/P),
    #: ``"french:<Country>"`` (French's country market dividend return, monthly).
    history: tuple[str, ...] = ()


#: The registry. Only legs whose identity was checked against the archive belong here.
INDX_CARRY_SPECS: dict[str, LegSpec] = {
    "GSPC": LegSpec("equity_price", total_return="SP500TR", history=("shiller",)),
    "GSPTSE": LegSpec("equity_price", total_return="TRGSPTSE"),
    # ASX 200 accumulation vs ASX 200 price: the All Ords' closest archived dividend measure
    "AORD": LegSpec(
        "equity_price", total_return="AXJOA", tr_price="AXJO", history=("french:Austrlia",)
    ),
    "N225": LegSpec("equity_price", etf="EWJ", history=("french:Japan",)),
    # HSIDV is the Hang Seng Total Return Index (1990->), the HSI's own TR sibling
    "HSI": LegSpec("equity_price", etf="EWH", history=("INDX:HSIDV", "french:HongKong")),
    # Korea / Taiwan: no long-history dividend series in any archived or keyless public source
    # (French covers developed markets only; MSCI's public endpoint starts 1997-01-01)
    "KS11": LegSpec("equity_price", etf="EWY"),
    "TWII": LegSpec("equity_price", etf="EWT"),
    "AEX": LegSpec("equity_price", etf="EWN", history=("french:Nethrlnd",)),
    "GDAXI": LegSpec("total_return"),
    "SPGSCI": LegSpec("commodity_spot", total_return="SPGSCITR"),
    "NYICDX": LegSpec("fx_spot", fx_basket=DXY_WEIGHTS),
}


def _asof(series: pd.Series, index: pd.DatetimeIndex) -> pd.Series:
    """As-of alignment: last known value at or before each index date (NaN before the first)."""
    s = series[~series.index.duplicated(keep="last")].sort_index()
    return s.reindex(index.union(s.index)).ffill().reindex(index)


def _close(
    exchange: str,
    code: str,
    root: Path | str | None,
    basis: Literal["adjusted", "raw"] = "adjusted",
) -> pd.Series:
    from quant.data.raw import raw_bars

    bars = raw_bars(exchange, code, root=root, basis=basis)
    if bars.empty:
        return pd.Series(dtype=float)
    return bars.set_index("ts")["close"].astype(float)


def tr_pair_credit(
    price_code: str,
    total_code: str,
    index: pd.DatetimeIndex,
    *,
    exchange: str = "INDX",
    root: Path | str | None = None,
) -> pd.Series:
    """Annual credit ``(TR return - price return) / Δt`` on ``index`` — exact, bar by bar.

    Charged back at ``credit · Δt`` it reproduces the TR series' extra return exactly, so a
    leg credited this way earns its total return. ``NaN`` where either series is absent.
    """
    px, tr = _close(exchange, price_code, root), _close(exchange, total_code, root)
    if px.empty or tr.empty:
        return pd.Series(np.nan, index=index, dtype=float)
    start = max(px.index[0], tr.index[0])
    end = min(px.index[-1], tr.index[-1])
    gap = _asof(tr, index).pct_change(fill_method=None) - _asof(px, index).pct_change(
        fill_method=None
    )
    gap = gap.where((index > start) & (index <= end))
    gap = gap.where(gap.abs() <= _MAX_BAR_GAP)
    dt = year_fractions(index).replace(0.0, np.nan)
    return (gap / dt).astype(float)


def etf_distribution_yield(
    etf: str,
    index: pd.DatetimeIndex,
    *,
    window: int = 252,
    root: Path | str | None = None,
) -> pd.Series:
    """Trailing-year realized distribution yield of a US ETF, as-of ``index`` (annual decimal).

    ``adjusted - raw`` daily return is the distribution; a gap beyond a split-sized move is
    dropped. ``NaN`` until a full trailing year exists.
    """
    adj, raw = _close("US", etf, root), _close("US", etf, root, basis="raw")
    if adj.empty or raw.empty:
        return pd.Series(np.nan, index=index, dtype=float)
    both = pd.concat({"adj": adj, "raw": raw}, axis=1).dropna()
    gap = both["adj"].pct_change(fill_method=None) - both["raw"].pct_change(fill_method=None)
    gap = gap.where(gap.abs() <= _MAX_DISTRIBUTION, 0.0)
    trailing = gap.rolling(window, min_periods=window).sum()
    return _asof(trailing.dropna(), index).astype(float)


def fx_rate_differential(
    index: pd.DatetimeIndex,
    basket: Mapping[str, float] = DXY_WEIGHTS,
    *,
    base: str = "USD",
    min_weight: float = 0.8,
    store: MacroStore | None = None,
) -> pd.Series:
    """``r_base - Σ w·r_ccy`` (annual decimal) from the macro store's ``SR_<ccy>`` short rates.

    Quote currencies missing on a date are dropped and the rest re-weighted, but only while the
    covered weight is at least ``min_weight``; below that the differential is ``NaN`` rather
    than a number dominated by whichever currency happened to be archived.
    """
    if len(index) == 0:
        return pd.Series(dtype=float)
    from quant.data.macro.ingest import macro_panel
    from quant.data.macro.store import MacroStore

    ids = [f"SR_{base}", *(f"SR_{c}" for c in basket)]
    try:
        panel = macro_panel(
            ids,
            (index[0] - pd.Timedelta(days=62)).to_pydatetime(),
            index[-1].to_pydatetime(),
            store=store or MacroStore(),
            offline=True,
        )
    except Exception:
        return pd.Series(np.nan, index=index, dtype=float)
    if panel.empty:
        return pd.Series(np.nan, index=index, dtype=float)
    rates = pd.DataFrame({c: _asof(panel[c].dropna() / 100.0, index) for c in ids})
    w = pd.Series({f"SR_{c}": v for c, v in basket.items()}, dtype=float)
    quote = rates[w.index]
    have = quote.notna().mul(w, axis=1).sum(axis=1)
    foreign = quote.fillna(0.0).mul(w, axis=1).sum(axis=1) / have.replace(0.0, np.nan)
    diff = rates[f"SR_{base}"] - foreign
    return diff.where(have >= min_weight).astype(float)


def irx_short_rate(index: pd.DatetimeIndex, *, root: Path | str | None = None) -> pd.Series:
    """The 13-week T-bill yield (``INDX/IRX``, 1960->) as an annual decimal, as-of ``index``."""
    irx = _close("INDX", "IRX", root)
    if irx.empty:
        return pd.Series(np.nan, index=index, dtype=float)
    return (_asof(irx, index) / 100.0).astype(float)


def _history_series(
    code: str, token: str, index: pd.DatetimeIndex, *, root: Path | str | None
) -> pd.Series:
    """One long-history fill source as an annual credit on ``index`` (``NaN`` where absent)."""
    from quant.data import raw_carry

    vendor, _, arg = token.partition(":")
    if vendor == "INDX" and arg:
        return tr_pair_credit(code, arg, index, root=root)
    if vendor == "shiller":
        return raw_carry.shiller_dividend_yield(index, root=root)
    if vendor == "french" and arg:
        return raw_carry.french_country_dividend_credit(arg, index, root=root)
    raise ValueError(f"unknown history source {token!r} for {code}")


def _fill_history(
    code: str,
    tokens: Sequence[str],
    base: pd.Series,
    index: pd.DatetimeIndex,
    *,
    root: Path | str | None,
) -> tuple[pd.Series, list[str]]:
    """Fill ``base``'s ``NaN`` dates from ``tokens`` in order; never overwrite a measured value."""
    out = base.reindex(index).astype(float)
    notes: list[str] = []
    for token in tokens:
        gap = out.isna()
        if not bool(gap.any()):
            break
        fill = _history_series(code, token, index, root=root)
        took = gap & fill.notna()
        if bool(took.any()):
            out = out.where(~took, fill)
            notes.append(f"{token}({float(took.mean()):.0%})")
        else:
            notes.append(f"{token}(unarchived)")
    return out, notes


def indx_carry_convention(
    codes: Sequence[str],
    index: pd.DatetimeIndex,
    *,
    root: Path | str | None = None,
    store: MacroStore | None = None,
    history: bool = False,
) -> CarryConvention:
    """A :class:`~quant.core.financing.CarryConvention` for ``INDX`` legs from the registry.

    Codes absent from :data:`INDX_CARRY_SPECS` are left as ``"price"`` (the legacy convention),
    which the ledger's per-leg record then shows.

    ``history=True`` (qs-2ytu.7) applies each leg's :attr:`LegSpec.history` fills to the dates
    its primary source leaves unmeasured, in the declared order, and appends what each filled
    (share of ``index``) to the leg's source. ``False`` is the qs-kuuy.9 convention, unchanged.
    """
    legs: dict[str, str] = {}
    credit: dict[str, pd.Series] = {}
    sources: dict[str, str] = {}
    for code in codes:
        spec = INDX_CARRY_SPECS.get(code)
        if spec is None:
            continue
        legs[code] = spec.carry_class
        if spec.total_return is not None:
            credit[code] = tr_pair_credit(
                spec.tr_price or code, spec.total_return, index, root=root
            )
            sources[code] = f"INDX {spec.total_return} - {spec.tr_price or code} (per bar)"
        elif spec.etf is not None:
            credit[code] = etf_distribution_yield(spec.etf, index, root=root)
            sources[code] = f"US {spec.etf} trailing-252 distribution yield (lower bound)"
        elif spec.fx_basket is not None:
            credit[code] = fx_rate_differential(index, spec.fx_basket, store=store)
            sources[code] = "SR_USD - DXY-weighted SR_<ccy> (macro store, monthly as-of)"
        else:
            sources[code] = "income in series" if spec.carry_class == "total_return" else "none"
        if code in credit and bool(credit[code].isna().all()):
            # the intended source is not archived here: say so rather than name a series that
            # contributed nothing (the charge books an unmeasured credit as zero)
            sources[code] = f"unmeasured (wanted: {sources[code]})"
        if history and spec.history:
            base = credit.get(code, pd.Series(np.nan, index=index, dtype=float))
            filled, notes = _fill_history(code, spec.history, base, index, root=root)
            credit[code] = filled
            if notes:
                sources[code] = f"{sources[code]}; fill " + ", ".join(notes)
    frame = pd.DataFrame(credit, index=index) if credit else None
    return CarryConvention(legs=legs, credit=frame, sources=sources)
