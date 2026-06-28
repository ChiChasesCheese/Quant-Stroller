"""Macro data family: source-agnostic acquisition of macro time series.

A macro series is a single value-per-date level (a Treasury yield, the VIX, the
dollar index, a credit-ETF price). Unlike OHLCV bars it has no open/high/low and
unlike fundamentals it has no as-reported/filed-date versioning — it is the
cleanest possible time series: ``(series_id, date) -> value``.

Layers mirror the bar stack: ``MacroSource`` (vendor adapters) -> ``MacroStore``
(git-friendly CSV) -> ``load_macro`` (cache-first incremental load)."""
