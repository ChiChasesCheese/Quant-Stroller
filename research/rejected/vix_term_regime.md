# VIX term-structure regime switch — REJECT (2026-07-03)

**Family:** `vix_term_regime` · **Branch:** `claude/stoic-carson-isynjn` · **Script:** `research/vix_term_regime_e2e.py` · **Log:** `research/rejected/vix_term_regime.txt`

## What was tried

A regime switch between a risk-on ETF basket (SPY/QQQ/IWM) and a defensive one (GLD) driven by two independent macro signals whose intersection must fire before turning defensive:

1. **Vol-term backwardation** — a 5-day smoothed VIX3M/VIX ratio below 0.95 (well-documented stress signal; Simon & Campasano 2014).
2. **Price-trend confirmation** — SPY below its 200-day EMA.

The AND-gate is the mechanism-motivated feature: pure VIX-term signals whip-saw in choppy vol regimes (2015, 2018, 2022), so requiring both the vol-market and price-market to agree cuts false positives. Data lineage: VIX3M is committed under `market_data/macro/` (2009-09→present, 4218 daily obs); the ETF panel is the committed CSV baseline plus a one-time `IEF` fetch that was added to the baseline this round.

Basket = {SPY, QQQ, IWM, GLD}. When defensive fires, the whole book rotates into GLD (dropping the reflex TLT allocation because TLT was the 2022 duration trap this design specifically wanted to avoid).

## Why REJECT — the tight acceptance bar

Both survival routes are missed under the 2026-07 standards:

- **(I.1) — headline Sharpe ≥ 1.0 with worst-fold ≥ 0.** Full-sample harness 5-fold OOS Sharpe **0.77**; worst-fold **−0.14** on fold3 (2021-06 → 2023-02, the 2022 hike period). Even the parameter-search maximum (`trend_100_s5` = 0.85) stays comfortably below the bar. MDD −30.0% sits *at* the ≤30% ceiling. Deflated-Sharpe gate FAILs at P(real | 5 trials) = 0.83 (need 0.95).
- **(I.2) — Sharpe ≥ 0.5 AND corr with existing book < 0.4.** Sharpe hurdle clears (0.77), but daily-return correlation to SPY is **+0.82** with beta 0.81 — this is a modified SPY, not a diversifier. Alpha over SPY is only +3.1%/year and IR +0.05.

Gate II守门 side-checks: 2× cost is stable (0.77→0.76 at 10bps — the 2.6/yr turnover means fees barely matter); headline is a 4-ETF basket (no single-anchor cheat); no blacklisted symbols; worst fold is only marginally negative. So the strategy is *safe*, just not strong enough — the fail is on route (I), not on the (II) guardrails.

## Diagnostic — where the edge lives, where it dies

Per-fold Sharpe (5bps, `base_0.95_200_s5`):

| fold | window                     | Sharpe |
|------|----------------------------|--------|
| 1    | 2018-02 → 2019-10          | +0.00  |
| 2    | 2019-10 → 2021-06          | +1.45  |
| 3    | 2021-06 → 2023-02          | −0.14  |
| 4    | 2023-02 → 2024-10          | +1.39  |
| 5    | 2024-10 → 2026-06          | +1.22  |

Three big folds (2, 4, 5) carry the mean; folds 1 and 3 kill it. Fold 2's outperformance is the **2020 COVID rotation and reflation rally**: the AND-gate fired GLD-defensive in Feb-March 2020 and then re-engaged equity for the reflation, capturing +97% over 2020-04→2021-12 vs SPY +84%. Fold 3's loss is the **2022 hike**: SPY drifted below its 200-EMA repeatedly, VIX-ratio dipped below 0.95 several times, but each time the market bounced before GLD rallied. Strategy −24.8% vs SPY −19.5% for 2022 (year). The whipsaw problem is the fundamental one and this AND-gate design didn't solve it.

## Why the mechanism is real but the daily-ETF harness is unforgiving

The economic story checks out: option-implied term structure inverting *is* a leading tell for realized-vol regimes, and the trend filter *does* dampen the whipsaws (the pure-VIX version tested Sharpe 0.75 with worse turnover in the prototypes). But at daily frequency and ETF granularity, the strategy is essentially a **crash-timed defensive tilt** whose alpha comes from Feb-2020 and 2024-2025 GLD rallies. Those are two events. DSR correctly penalizes that.

Adjacent variants I burned (all in the prototype logs, not in the ledger):
- **`vix|trend_GLD_0.95_200`** (OR-combined): Sharpe **0.88** at 5bps but 0.83 at 10bps (turnover 16/yr blows out with cost) and MDD **−37%** (fails the ceiling). Correlation to SPY drops to 0.58 but at the price of much higher volatility.
- **Bond term-premium timed sleeve** (before pivoting to VIX): term-spread + yield-momentum on {TLT, IEF, LQD}. Full-sample Sharpes 0.0-0.1 across all variants — bond direction on daily ETFs is essentially unpredictable from the yield curve alone once you account for costs and the 2022 crash. Documented here so the next agent doesn't re-run it.

## When it would be worth retrying

- **Add a positively-skewed hedge asset that actually works in a hiking cycle** — e.g. long USD (via DXY/UUP) instead of GLD when the defensive-and-curve-inverted state fires. GLD only works when real yields fall; in 2022 it was flat, so it wasn't the tail hedge the mechanism assumed.
- **Weekly rebalancing** — the daily whipsaw around 200-EMA breaks costs even a low-cost signal. A weekly (or Friday-close) rebalancer would cut turnover another 5× and might survive fold 3.
- **Add a "yield-momentum extreme" hard gate** — even a naive rule "when trailing 63-day 10Y yield change > +75bps, stay in cash regardless of the vol-term signal" would have kept the strategy flat through Q1-Q3 2022 instead of long TLT/GLD. This is the real 2022 lesson.
- **Long-vol side instead of switching** — the actually-tradeable form of this signal is a long-VIX-call overlay on top of SPY when the two signals agree, sized as ~2% cash burn/year. That's an insurance sleeve, not an alpha, but it does what this design tried to do (positive skew) without giving up equity beta.

## What I updated for the next round

- Committed `IEF` 1d bars to `market_data/us/stock/IEF/` (2004→2026, 5655 rows). Cost me one Yahoo call this round; free for every future agent.
- Ledger has 10 `vix_term_regime` experiments recorded. The next agent trying a variant will see the crowding warning and know the n_trials haircut.

_Rejected under standards effective 2026-06-23. Next revisit should use the "weekly + yield-momentum hard gate + long-vol overlay" formulation above; the current daily-ETF architecture has been demonstrated to be too coarse for this mechanism._
