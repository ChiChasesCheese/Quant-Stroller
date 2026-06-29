# REJECTED — A-share PEAD (deployable form): the premium lives in the unshortable short leg

**Date:** 2026-06-29   **Script:** `research/cn_pead_strategy_e2e.py` (CNStockSource + MarketStructure pipeline)
**Verdict:** REJECT as a deployable A-share strategy. The academic premium is real but **not tradeable**.

## What we tried

PEAD (post-earnings-announcement drift) was the standout of the 5-factor A-share scan
(`cn_factors_e2e.py`): a dollar-neutral cross-sectional L/S on net-profit YoY surprise scored
**OOS Sharpe 0.74–0.79** (de-levered), cost-robust to 2×, MaxDD −26%, and crucially beat
buy-and-hold over the "lost decade" (2016→ B&H −2.8% vs PEAD +41%). It looked like the
project's strongest A-share lead.

This round rebuilt it **on the real framework pipeline** to make it deployable:
- **Signal:** standardized unexpected earnings (SUE) — each firm's YoY surprise z-scored by its
  own trailing 8-quarter history (textbook PEAD), PIT-aligned by `pubDate`. Compared vs raw YoY.
- **Frictions:** `MarketStructure.from_market("cn.stock")` (`allow_short=False`, `price_limit=0.1`,
  `same_day_resell=False`) as a `construct=` hook — the real A-share rules, causally gated.
- **Structure:** since A-share retail **cannot short single stocks**, the deployable form is
  LONG the top-SUE basket + SHORT the index (IF/IC futures, which *are* shortable) to hedge beta.

## Result — deployable PEAD is dead

| variant (long top-SUE basket − index hedge, cn.stock frictions) | Sharpe | CAGR | MaxDD |
|---|---|---|---|
| raw YoY @10bps | 0.01 | −0.5% | −37.9% |
| firm SUE @10bps | 0.08 | 0.2% | −36.4% |
| firm SUE @20bps (2×) | −0.02 | −0.8% | −38.2% |
| **firm SUE @10bps — forward OOS (2023-06→, params untouched)** | **−0.92** | −9.5% | −24.7% |

Full-sample DSR P = 0.40 (n_trials=1, pre-registered) — nowhere near the 0.95 gate. SUE marginally
beat raw YoY (0.08 vs 0.01) but both are ~zero. **Forward OOS is firmly negative.**

## Why — the alpha is in the leg you can't trade

The earlier 0.74–0.79 was a **single-stock dollar-neutral L/S**: long the best earnings surprises
AND **short the worst**. Decomposing:
- **Long leg alone** (top-SUE basket, beta-hedged with index) → **Sharpe 0.08**. No excess over market.
- The earlier long-only test (no hedge) was 0.11 — drowned by beta; hedging beta reveals the long
  leg has ~0 idiosyncratic alpha.
- ⇒ **essentially the entire PEAD premium came from the SHORT leg** (shorting negative-surprise
  stocks). In A-share, single-stock shorting is unavailable to retail and tightly limited even for
  institutions (融券 covers few names, is expensive, and recallable). **The tradeable half is empty.**

This is exactly what the `MarketStructure` layer exists to catch: an academic factor premium that
is an artifact of assuming a short you can't actually put on. Apply the real constraint and the edge
evaporates.

## When it would be worth revisiting

- **Real 融券 borrow data** for a defined institutional universe — if a market-neutral A-share fund
  can actually short the bottom-SUE names within borrow limits, re-test on the borrowable subset.
- **A genuinely long-only PEAD enhancement** that adds excess over the index (the long leg here did
  not). Would need a different/stronger long-side construction, not just the L/S top quintile.
- Do **not** re-quote the 0.74–0.79 number as a result — it requires single-stock shorting that
  this market does not allow.
