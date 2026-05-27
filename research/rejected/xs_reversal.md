# REJECTED — Cross-sectional short-horizon reversal (2026-05-27)

**Idea**: Lehmann/Jegadeesh (1990) contrarian. Dollar-neutral, long the trailing
`lookback`-day loser tercile / short the winner tercile, hold `hold` days.
Distinct from `cs_momentum` (long-horizon, buy winners) and `bb_reversion`
(single-asset Bollinger).

**Why rejected**: on the only reachable traditional universe (14 co-trending
US large caps, see `research/equity_universe.py`), the net Sharpe is **negative
across the entire `lookback ∈ {3,5,10,21} × hold ∈ {3,5,10}` grid** — the signal
is the wrong sign (short-term continuation, not reversal). Short-term reversal is
arbitraged out of liquid large caps; 14 tech-heavy names are too few/correlated.

**Retry when**: a broad (≥ ~50), diversified daily equity panel is available.
Breadth is the missing ingredient, not parameters.

Evidence + numbers: `research/meta/2026-05-27-equity-statarb-universe-bottleneck.md`
(§3). Reproduce: `uv run python research/equity_statarb_screen.py`.
