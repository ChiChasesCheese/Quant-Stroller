"""Sentiment factorization - pure, strictly-causal transforms on sentiment series.

The collection layer lives in :mod:`quant.data.sentiment`; this package is
the factorization layer: normalize raw proxies (z / percentile), aggregate into a
Fear & Greed-style composite, and turn extremes into a contrarian signal. Mirrors
:mod:`quant.macro.indicators` in spirit - every decision input is lagged so a
value at ``t`` is knowable at the close of ``t-1``."""
