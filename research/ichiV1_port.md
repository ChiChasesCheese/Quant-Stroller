# Porting a freqtrade strategy: ichiV1 (2026-06-28)

Proof that the framework can now run a **real freqtrade strategy end-to-end** —
its indicators + entry/exit signal + declarative exit management (`minimal_roi`
table + stoploss) + multi-pair — and backtest it honestly. This is the payoff of
the freqtrade-parity slice (indicators via the `[ta]` extra; exits via
`quant.strategy.exits`; multi-pair via `quant.backtest.exit_backtest.run_universe`).

## What ported, verbatim

- **Indicators**: Heikin-Ashi (helper), the EMA trend fan (TA-Lib `EMA` on 5m→8h),
  `fan_magnitude`, and Ichimoku (`technical.indicators.ichimoku`, same params) —
  exactly ichiV1's `populate_indicators`.
- **Entry**: trend above the cloud + 6-level bullish fan + rising fan magnitude
  (ichiV1's `buy_params` defaults).
- **Exit signal**: `crossed_below(trend_close_5m, trend_close_2h)`.
- **Exit management**: ichiV1's `minimal_roi = {0:0.059, 10:0.037, 41:0.012, 114:0}`
  and `stoploss = -0.275`, run by `simulate_exits`.

## Result (BTC/ETH/SOL, 5m, ~180 days, 6 bps/leg)

| metric | value |
|---|---|
| trades | 93 |
| win rate | 30% |
| total return | **−7.1%** |
| avg / trade | −0.12% |
| profit factor | 0.75 |
| max drawdown | −7.3% |
| exit reasons | roi 54, signal 38, eod 1 (stop never hit — −27.5% is very wide) |

## Reading

- **The capability is the deliverable** and it works: a real freqtrade strategy's
  signal *and* its ROI/stop exit management run end-to-end, multi-pair, with cost.
  The exit-reason mix (ROI-dominated, stop never triggered) reproduces freqtrade's
  exit behavior — the piece the framework previously couldn't express.
- **The strategy itself is mildly negative here** (−7.1%, PF 0.75) on this recent
  ~180-day sample net of cost. That is an honest single-period read, not a verdict
  on ichiV1 — freqtrade strategies are tuned per market/period and this is a short,
  recent, cost-charged window. To judge it would need a longer (forward-
  accumulated) sample and the disciplined gates; this script is the *capability
  proof*, not an edge claim.
- **Note vs freqtrade's own backtest**: entries fill next-bar-open, ROI/stop fill
  intrabar at the trigger level, signal exits at the bar close — documented in
  `quant/strategy/exits.py`. Minor fill-convention differences from freqtrade's
  engine are expected.

Next (separate sub-projects): the market-structure layer (US extended hours,
China A-share T+1/price-limits) to run equity strategies overnight; routing
exit-managed strategies through the full gated harness; hardening the per-symbol
lifecycle runner.
