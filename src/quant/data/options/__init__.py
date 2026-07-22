"""CN exchange-traded options — implied-vol / VRP / put-call-skew provider and overlay.

The option book is not a tradable sell-side venue in this framework (no CN option
market-maker book), so this subpackage is deliberately scoped as an *overlay* input:
:class:`OptionVolProvider` turns the raw fornax option archive into ATM implied-vol,
put-call-skew and (with an underlying's realized vol) variance-risk-premium panels;
:mod:`quant.data.options.signals` turns those into a causal regime gate that scales an
underlying index / ETF book. Never a naked option-seller backtest.
"""

from __future__ import annotations

from quant.data.options.black_scholes import (
    Greeks,
    black_scholes_greeks,
    black_scholes_price,
    implied_vol,
)
from quant.data.options.instrument import (
    OptionContract,
    parse_option_code,
    parse_option_symbol,
)
from quant.data.options.provider import (
    OptionVolPanel,
    OptionVolProvider,
    bs_implied_vol,
    option_vol_panels,
)
from quant.data.options.signals import (
    VrpRegimeOverlay,
    putcall_skew,
    vrp_from_iv,
    vrp_risk_off_score,
)

__all__ = [
    "Greeks",
    "OptionContract",
    "OptionVolPanel",
    "OptionVolProvider",
    "VrpRegimeOverlay",
    "black_scholes_greeks",
    "black_scholes_price",
    "bs_implied_vol",
    "implied_vol",
    "option_vol_panels",
    "parse_option_code",
    "parse_option_symbol",
    "putcall_skew",
    "vrp_from_iv",
    "vrp_risk_off_score",
]
