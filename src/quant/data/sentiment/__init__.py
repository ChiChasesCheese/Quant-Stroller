"""Sentiment data layer - the ``MacroSource`` twin for *market-sentiment* series.

A sentiment series is the same clean shape as a macro series: ``(series_id, date)
-> value``. This package is deliberately structured 1:1 with
:mod:`quant.data.macro` (base / catalog / store / ingest / sources) so the
cache-first + PIT plumbing is shared knowledge, not a second dialect.

Free-tier first: the only wired external source today is the keyless
Alternative.me crypto Fear & Greed index. Everything else in the catalog is
either *derived* from data we already own (see
:func:`quant.sentiment.indicators.fear_greed_from_macro`) or a paved stub for a
future paid/gated feed (AAII, CNN, put/call)."""
