# REJECTED — Pairs trading / cointegration on US large caps (2026-05-27)

**Idea**: Engle-Granger cointegration pairs (market-neutral spread reversion).
Distinct from everything in the lineup; explicitly in the round's idea list.

**Why rejected**: on the reachable 14-name universe (`research/equity_universe.py`),
**no pair clears the ~-3.34 Engle-Granger 5% cointegration critical value** (best
residual ADF t = -3.17, and the top "cointegrated" pairs are economically
meaningless, e.g. KO/BRK, ACN/DELL). Fixed-parameter IS(2018-22)/OOS(2023-26)
spread reversion shows no IS↔OOS consistency: economically-motivated pairs
(MSFT/CRM, ACN/CRM, AAPL/MSFT) have IS Sharpe < 0.5 and OOS ≈ 0; the one strong
OOS line (ACN/AAPL, 1.06) has IS Sharpe 0.21 — unpredicted by IS, i.e. a lucky
draw, not an edge. Mega-cap tech names trend at different rates → not genuinely
cointegrated.

**Retry when**: a diversified multi-asset ETF panel (GLD/GDX, TLT/IEF, sector
SPDRs) through 2024+ is reachable, and `statsmodels` is installed for proper
`coint`/Johansen tests.

Evidence + numbers: `research/meta/2026-05-27-equity-statarb-universe-bottleneck.md`
(§4). Reproduce: `uv run python research/equity_statarb_screen.py`.
