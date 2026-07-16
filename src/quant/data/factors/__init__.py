"""Factor-return data family: source-agnostic acquisition of factor return series.

A factor return is a single decimal-return-per-date for a zero-cost factor
portfolio (HML, SMB, MOM, the market excess return, ...). Unlike OHLCV bars it has
no open/high/low and unlike fundamentals it has no as-reported versioning — it is,
like a macro series, the cleanest possible time series: ``(factor_id, date) -> ret``.

Layers mirror the macro/bar stack: ``FactorReturnSource`` (vendor adapters) ->
``FactorReturnStore`` (git-friendly CSV) -> ``load_factors`` / ``factor_panel``
(cache-first incremental load). The reference vendor is the Ken French Data Library
(:class:`KenFrenchSource`); the catalog is extensible to the JKP 131-factor library."""

from quant.data.factors.base import FACTOR_COLS, FactorReturnSource, empty_factors
from quant.data.factors.catalog import (
    FF4_FACTORS,
    FF5_TIMING_FACTORS,
    HIGH_DIM_FACTORS,
    SPREAD_FACTORS,
    FactorSeries,
    get_factor,
)
from quant.data.factors.ingest import (
    default_factor_source,
    factor_panel,
    load_factors,
)
from quant.data.factors.sources.jkp_src import JKPFactorSource, JKPUnavailableError
from quant.data.factors.sources.ken_french_src import KenFrenchSource, parse_ken_french_csv
from quant.data.factors.store import FactorReturnStore

__all__ = [
    "FACTOR_COLS",
    "FF4_FACTORS",
    "FF5_TIMING_FACTORS",
    "HIGH_DIM_FACTORS",
    "SPREAD_FACTORS",
    "FactorReturnSource",
    "FactorReturnStore",
    "FactorSeries",
    "JKPFactorSource",
    "JKPUnavailableError",
    "KenFrenchSource",
    "default_factor_source",
    "empty_factors",
    "factor_panel",
    "get_factor",
    "load_factors",
    "parse_ken_french_csv",
]
