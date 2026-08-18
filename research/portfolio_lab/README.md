# portfolio_lab — retired portfolio-optimizer zoo

Optimizers with 0 src callers beyond `quant.portfolio.__init__` re-exports (qs-6yyk.15):
HRP, min-variance, max-diversification, risk-budget, bounded-max-Sharpe alpha blend,
Edge-style expectancy weighting, Black-Litterman, Kelly, Garleanu-Pedersen dynamic
trading, timing-luck, and the robust (Michaud/CVaR) optimizers. Untested by research
convention; import kept helpers (`vol_target`/`risk_parity`/`allocate`/`erc_weights`/
`optimize_portfolio`) from `quant.portfolio` as usual.
