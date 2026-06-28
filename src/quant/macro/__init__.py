"""Macro domain: indicators derived from the macro data layer, plus a position
overlay that turns macro state into bull/bear regime + risk scaling.

The data feed lives in :mod:`quant.data.macro`; this package consumes it. The
indicators are pure, strictly-causal functions designed to be reused as an
*indicator source* feeding higher-complexity strategy signals/factors."""
