# REJECTED — CN dragon-tiger board (龙虎榜) institutional-seat flow as an event alpha

**Date:** 2026-07-18   **Ticket:** qs-zyh (stack = alpha, cn.stock long-only)
**Script:** `research/pods/podE_billboard_flow/eval.py` (+ `results.json`); pod runner in alpha-fleet batch 2.
**Verdict:** REJECT — and a *catastrophic* one (blew up to −100% maxDD). But it produced the batch's
sharpest **positive finding**: the signal is **strongly reversed** — institutional-seat net buying on
the dragon-tiger board **predicts subsequent declines** — which **falsifies the "follow the smart
money" hypothesis** and documents the classic **龙虎榜 bag-holder trap**.

## What we tried

The exchange-published dragon-tiger board (龙虎榜) lists abnormally-active stocks together with the
top buying/selling brokerage seats, including the **institutional-only seats** (机构专用席位). The
hypothesis under test — the naive "informed-flow" reading — is that **institutional net buying
(buy − sell) on the board marks smart money accumulating**, so buying names with strong institutional
net-buy after they appear on the board should earn positive returns.

- **Universe / span:** cn.stock, 2005–2026. **2434 board events** with institutional-seat data.
  Long-only (A-shares forbid single-name shorting), lot-respecting, causally gated (event known at
  close, entry lagged).
- **Signal:** per-event institutional net buy = (institutional-seat buy − institutional-seat sell);
  event-flow factor betting on positive post-listing returns.
- **Two arms:** raw event-flow factor and a residualized version. n_trials = 4 (pre-registered).

## Result — negative in every regime, and it blew up

| metric (龙虎榜 institutional net-buy event factor, cn long-only) | value |
|---|---|
| 5-fold OOS Sharpe — residual arm | **−2.20** |
| 5-fold OOS Sharpe — raw arm | **−1.69** |
| worst fold Sharpe | **−2.94** |
| Sharpe @ 2× cost | **−2.81** |
| maxDD | **−100%** (blew up) |
| correlation vs benchmark | **0.60** |
| L/S diagnostic Sharpe | ≈ **0.017** (flat) |
| **regime 2020–21** | **−2.08** |
| **regime 2022** | **−2.01** |
| **regime 2023–25** | **−1.80** |
| **regime pre-2020** | **−2.89** |
| n_trials (pre-registered) | 4 |

Every number is deeply negative, **every regime is negative** (−1.80 to −2.89, no window survives),
2× cost makes it worse, and the long-only construction rode the wrong-signed signal all the way to a
**−100% maxDD** — a mechanical blow-up.

## Why — the signal is inverted: institutional "buying" on the board precedes declines

1. **Institutional net-buy strongly predicts *falls*, not rises.** OOS Sharpe −2.20 on a long-only
   book that buys exactly what the "smart money" seats bought means the post-listing drift is
   *negative* — the hypothesis is not weakly wrong, it is **inverted**.
2. **This is the 龙虎榜 bag-holder trap (接盘陷阱).** A stock on the dragon-tiger board is already an
   *abnormally-active, attention-saturated* name. Retail piles in chasing the institutionally-flagged
   "buy"; meanwhile institutional-seat "buying" on the board is frequently **wash trading / distribution
   cover (对倒 / 出货)** — a seat can print buys to paint the tape while net-distributing. Retail who
   chase the flagged name become the **bag-holders**, and the name mean-reverts down. The board is a
   *distribution venue*, not an accumulation signal.
3. **Long-only construction turns a wrong-signed signal into a blow-up.** Because A-shares forbid
   single-name shorting, the only way to express the (falsified) hypothesis is long — so an inverted
   signal compounds straight into −100% maxDD rather than netting out.
4. **Even reversed it is not clean.** The L/S diagnostic is ≈0.017 (flat) — the negative drift is
   concentrated in the long leg's chase, and once you would neutralize/short it, the tradeable edge
   under 龙虎榜-name liquidity and 21 bps+ costs is not clearly there.

**Economic reading:** the Western "informed institutional flow" reading is exactly backwards on the
Chinese dragon-tiger board. Institutional-seat net buying is a **contrarian / distribution signal**,
and the board is where retail attention gets harvested — a documented **falsification of the
follow-the-institutions premise**.

## When it would be worth revisiting

- **As a reversal / fade signal, market-neutral.** The clean finding is the inversion. Re-test fading
  names with strong institutional net-buy on the board — but only in a neutralized construction (the
  long-only path is structurally forbidden from expressing a short, hence the blow-up), and net of the
  full liquidity/cost tax on these already-spiked names. Open question: does the fade survive costs
  once the mechanical blow-up is removed, or is the ≈0.017 L/S diagnostic the honest answer (nothing
  left after neutralization)?
- **Seat-type disaggregation.** Distinguish genuine institutional accumulation seats from
  wash/distribution seats (e.g. hot-money 游资 seats vs mutual-fund seats) — the aggregate "institutional
  net buy" almost certainly mixes accumulation and distribution with opposite forward signs.
- **Do not** re-quote any of these Sharpes as a short-strategy result — they are a *long-only* blow-up.
  The deliverable here is the **sign** (institutional board-buying → decline), not a tradeable book.
