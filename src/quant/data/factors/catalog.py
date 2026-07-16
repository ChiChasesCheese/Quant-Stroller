"""Canonical factor-return catalog: one id, mapped to each vendor's series.

The canonical id (``MKT``, ``SMB``, ``HML``, ``RMW``, ``CMA``, ``MOM``, ``RF``)
is what the rest of the codebase keys off; the catalog translates it to the
per-vendor location. For the Ken French Data Library that is a ``(dataset, column)``
pair — ``dataset`` is the download stem (the zip is ``<dataset>_CSV.zip`` and the
member CSV is ``<dataset>.csv``), ``column`` is the header inside that CSV.

The four Fama-French (2015) non-market factors — ``SMB``/``HML``/``RMW``/``CMA`` —
plus ``MOM`` are the "small set" of factors timed in Lehnherr, Mehta & Nagel
(2025); ``MKT`` (market excess return) and ``RF`` (risk-free) round out the FF5
context. Adding another vendor (e.g. the JKP 131-factor library) = a new field on
:class:`FactorSeries` + a new :class:`FactorReturnSource` adapter; the rest of the
stack is vendor-agnostic from :data:`FACTOR_COLS` on."""

from __future__ import annotations

from dataclasses import dataclass

_FF5 = "F-F_Research_Data_5_Factors_2x3"
_MOM = "F-F_Momentum_Factor"


def _pf(stem: str) -> str:
    """A univariate `Portfolios_Formed_on_<stem>` dataset (deep-history decile sorts)."""
    return f"Portfolios_Formed_on_{stem}"


@dataclass(frozen=True)
class FactorSeries:
    id: str
    ken_french: tuple[str, str] | None  # (dataset stem, column header) for a single-column series
    is_excess: bool  # already a zero-cost / excess-return series (all FF factors are)
    description: str = ""
    # (dataset stem, high column, low column): a long-short spread the source computes
    # as ``hi - lo`` from a Ken French sorted-portfolio file. Mutually exclusive with
    # ``ken_french`` — a factor is either a published column or a decile spread.
    ken_french_spread: tuple[str, str, str] | None = None


# The Fama-French factors (published zero-cost series).
_FF_SERIES = [
    FactorSeries("MKT", (_FF5, "Mkt-RF"), True, "Market excess return (Mkt-RF), FF5"),
    FactorSeries("SMB", (_FF5, "SMB"), True, "Size factor (small minus big), FF5"),
    FactorSeries("HML", (_FF5, "HML"), True, "Value factor (high minus low B/M), FF5"),
    FactorSeries("RMW", (_FF5, "RMW"), True, "Profitability factor (robust minus weak), FF5"),
    FactorSeries("CMA", (_FF5, "CMA"), True, "Investment factor (conservative minus aggressive)"),
    FactorSeries("MOM", (_MOM, "Mom"), True, "Momentum factor (winners minus losers, UMD)"),
    FactorSeries("RF", (_FF5, "RF"), False, "US 1-month risk-free rate (T-bill)"),
]


# Deep-history anomaly factors built as Hi-minus-Lo decile spreads from Ken French
# `Portfolios_Formed_on_<X>` univariate sorts — a free, reachable way to reach a
# high-dimensional factor book (the JKP 131-factor universe is the paid twin;
# see `quant.data.factors.sources.jkp_src`).
def _hl(dataset: str) -> tuple[str, str, str]:
    return (dataset, "Hi 10", "Lo 10")


_SPREAD_SERIES = [
    FactorSeries("BEME_HL", None, True, "B/M decile spread (Hi-Lo)", _hl(_pf("BE-ME"))),
    FactorSeries("OP_HL", None, True, "Operating-profitability decile spread", _hl(_pf("OP"))),
    FactorSeries("INV_HL", None, True, "Investment decile spread", _hl(_pf("INV"))),
    FactorSeries("EP_HL", None, True, "Earnings/price decile spread", _hl(_pf("E-P"))),
    FactorSeries("CFP_HL", None, True, "Cashflow/price decile spread", _hl(_pf("CF-P"))),
    FactorSeries("DP_HL", None, True, "Dividend/price decile spread", _hl(_pf("D-P"))),
    FactorSeries("BETA_HL", None, True, "Market-beta decile spread", _hl(_pf("BETA"))),
    FactorSeries("NI_HL", None, True, "Net-share-issuance decile spread", _hl(_pf("NI"))),
    FactorSeries("AC_HL", None, True, "Accruals decile spread", _hl(_pf("AC"))),
    FactorSeries("VAR_HL", None, True, "Total-variance decile spread", _hl(_pf("VAR"))),
    FactorSeries("RESVAR_HL", None, True, "Residual-variance decile spread", _hl(_pf("RESVAR"))),
    FactorSeries("ME_HL", None, True, "Size (ME) decile spread", _hl(_pf("ME"))),
    FactorSeries(
        "PRIOR_HL",
        None,
        True,
        "Prior 12-2 momentum decile spread",
        ("10_Portfolios_Prior_12_2", "Hi PRIOR", "Lo PRIOR"),
    ),
    FactorSeries(
        "STREV_HL",
        None,
        True,
        "Short-term (1-0) reversal decile spread",
        ("10_Portfolios_Prior_1_0", "Hi PRIOR", "Lo PRIOR"),
    ),
    FactorSeries(
        "LTREV_HL",
        None,
        True,
        "Long-term (60-13) reversal decile spread",
        ("10_Portfolios_Prior_60_13", "Hi PRIOR", "Lo PRIOR"),
    ),
]

_SERIES = [*_FF_SERIES, *_SPREAD_SERIES]

SERIES: dict[str, FactorSeries] = {s.id: s for s in _SERIES}

# The FF (2015) four non-market factors — the paper's "small set" to be timed.
FF4_FACTORS = ("SMB", "HML", "RMW", "CMA")
# A slightly larger canonical set (adds momentum) used by the reproduction as the
# demonstrative multi-factor book.
FF5_TIMING_FACTORS = ("SMB", "HML", "RMW", "CMA", "MOM")
# The deep-history anomaly spreads — the reachable high-dimensional factor book
# (FF5+MOM plus these ≈ 20 factors, enough to cross the paper's thousand-plus
# managed-portfolio scale once crossed with a predictor bank).
SPREAD_FACTORS = tuple(s.id for s in _SPREAD_SERIES)
HIGH_DIM_FACTORS = (*FF5_TIMING_FACTORS, *SPREAD_FACTORS)


def get_factor(factor_id: str) -> FactorSeries:
    if factor_id not in SERIES:
        raise KeyError(f"unknown factor {factor_id!r}; known: {sorted(SERIES)}")
    return SERIES[factor_id]
