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


@dataclass(frozen=True)
class FactorSeries:
    id: str
    ken_french: tuple[str, str] | None  # (dataset stem, column header) or None
    is_excess: bool  # already a zero-cost / excess-return series (all FF factors are)
    description: str = ""


_SERIES = [
    FactorSeries("MKT", (_FF5, "Mkt-RF"), True, "Market excess return (Mkt-RF), FF5"),
    FactorSeries("SMB", (_FF5, "SMB"), True, "Size factor (small minus big), FF5"),
    FactorSeries("HML", (_FF5, "HML"), True, "Value factor (high minus low B/M), FF5"),
    FactorSeries("RMW", (_FF5, "RMW"), True, "Profitability factor (robust minus weak), FF5"),
    FactorSeries("CMA", (_FF5, "CMA"), True, "Investment factor (conservative minus aggressive)"),
    FactorSeries("MOM", (_MOM, "Mom"), True, "Momentum factor (winners minus losers, UMD)"),
    FactorSeries("RF", (_FF5, "RF"), False, "US 1-month risk-free rate (T-bill)"),
]

SERIES: dict[str, FactorSeries] = {s.id: s for s in _SERIES}

# The FF (2015) four non-market factors — the paper's "small set" to be timed.
FF4_FACTORS = ("SMB", "HML", "RMW", "CMA")
# A slightly larger canonical set (adds momentum) used by the reproduction as the
# demonstrative multi-factor book.
FF5_TIMING_FACTORS = ("SMB", "HML", "RMW", "CMA", "MOM")


def get_factor(factor_id: str) -> FactorSeries:
    if factor_id not in SERIES:
        raise KeyError(f"unknown factor {factor_id!r}; known: {sorted(SERIES)}")
    return SERIES[factor_id]
