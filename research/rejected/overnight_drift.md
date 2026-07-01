# REJECTED — Overnight-drift cross-sectional strategies on US large-cap universe

**Date:** 2026-07-01   **Script:** `research/overnight_intraday_e2e.py` (supersedes and removes the earlier one-shot `research/overnight_intraday.py` prototype)
**Verdict:** REJECT. The Lou-Polk-Skouras (2019) "tug-of-war" persistence claim (overnight momentum + intraday reversal) does not survive on the committed 74-stock US large-cap survivor universe. The one variant that clears the letter of criterion (I)(1) is a plain close-to-close momentum lookalike — the BACKLOG's "no momentum variants" rule catches it.

## What we tested

Lou-Polk-Skouras (2019) claim: overnight returns (close→open) are persistently positive and predict future overnight returns via retail attention flow, while intraday (open→close) mean-reverts — combining the two ("ON minus ID" tug of war) is a cleaner cross-sectional momentum factor than plain close-to-close. Berkman-Koch-Tuttle (2012) show the raw overnight-only trade is eaten by the daily open→close roundtrip friction, so any tradeable version has to hold close-to-close but SIGNAL off the decomposed sessions.

- **Universe:** 74 single-stock names from `market_data/us/stock/` (drop 6 broad ETFs SPY/QQQ/DIA/IWM/GLD/TLT and 9 sector XL* ETFs — the tug-of-war is a firm-level claim). 22 years (2004-01 → 2026-06), 5656 bars.
- **Data quality:** `open` / `close[t-1]` reconstruction of close-to-close is exact to 6dp (recon check in `overnight_intraday_e2e.py`), 50/5656 days (0.9%) have open == prev_close (low-volume opens, not stale prints).
- **Benchmark:** equal-weight 74-stock basket, monthly rebalance, 5bps cost — Sharpe **+0.75**.
- **Cost:** 5bps flat per side (US equity), and a 2× stress at 10bps.
- **Signals:** overnight-only rolling sum, intraday-only rolling sum, close-to-close rolling sum, and the "ON minus ID" spread — each rolled through both long-only-top-quintile and dollar-neutral long-short constructions at monthly cadence.
- **Harness:** the gated `run_experiment` chokepoint — 5-fold purged/embargo OOS, `VectorEngine`. Per-fold Sharpe reported separately (worst-fold audit), plus regime decomposition and 2× cost stress.

### Part 1 — session decomposition on the equal-weight basket (Lou-Polk-Skouras baseline)

| session | ann. return | Sharpe |
|---|---|---|
| overnight (close→open) | +7.3% | +0.64 |
| intraday (open→close) | +7.2% | +0.48 |
| **total (close→close)** | **+15.0%** | **+0.75** |

The Sharpe *ordering* matches the paper (overnight > intraday risk-adjusted, close-to-close highest as it earns both), but on this US large-cap universe both sessions are positive — no obvious "intraday reversal" showing up at the basket level. Weaker prior for the cross-sectional persistence story than the paper's NYSE/AMEX/Nasdaq universe (~3000 names).

### Part 2 — cross-sectional variants through the gated harness

Seven variants, monthly rebalance, top/bottom quintile, 5bps cost. Sharpe is the concatenated 5-fold OOS from `run_experiment`; DSR gate uses `n_trials=7` (variants in this file only).

| variant | OOS Sharpe | MaxDD | verdict | DSR |
|---|---|---|---|---|
| overnight-LS   lb=63  | −0.02 | −52.4% | REJECT | fail |
| overnight-LS   lb=252 | +0.34 | −42.2% | REJECT | fail |
| overnight-LO   lb=126 | +0.78 | −39.0% | REJECT | fail |
| overnight-LO   lb=252 | +0.87 | −30.0% | REJECT | fail |
| ON-minus-ID-LS lb=252 | −0.03 | −56.9% | REJECT | fail |
| total-LO       lb=252 | +0.94 | −31.1% | PASS   | ok   |
| **intraday-LO lb=126** | **+1.04** | **−28.6%** | **PASS** | **ok** |

Key facts:
- **Every long-short and every "ON minus ID" variant fails.** Overnight momentum L/S at lb=63 is Sharpe −0.02 (basically noise); the paper's claim that overnight persistence gives a clean cross-sectional factor does not hold on this universe.
- **Overnight-only long-only top-quintile is worse than close-to-close long-only top-quintile** at every lookback. There is no incremental information in filtering to overnight — if anything the reverse.
- **The one variant that flags PASS is `intraday-LO lb=126` at Sharpe +1.04** — but see the audit below.

### Part 3 — worst-fold audit, parameter stability, 2× cost sensitivity on intraday-LO

Because `intraday-LO lb=126` came out ahead in Part 2, I re-ran it with full per-fold detail across five neighboring lookbacks and a 4× cost sweep, plus a comparison against the close-to-close analogue:

| variant | fold-1 | fold-2 | fold-3 | fold-4 | fold-5 | mean | worst |
|---|---|---|---|---|---|---|---|
| intraday-LO lb=60  | +1.10 | +0.85 | +1.17 | +0.60 | +1.15 | +0.97 | +0.60 |
| intraday-LO lb=90  | +0.95 | +0.77 | +1.09 | +0.82 | +1.43 | +1.01 | +0.77 |
| **intraday-LO lb=126** | **+1.35** | **+0.80** | **+1.01** | **+1.04** | **+1.13** | **+1.07** | **+0.80** |
| intraday-LO lb=180 | +1.19 | +0.73 | +0.97 | +0.91 | +1.38 | +1.04 | +0.73 |
| intraday-LO lb=252 | +1.12 | +0.79 | +0.63 | +1.19 | +1.35 | +1.02 | +0.63 |
| total-LO lb=126    | +1.36 | +0.82 | +1.11 | +0.84 | +0.98 | +1.02 | +0.82 |
| total-LO lb=252    | +1.09 | +1.01 | +0.72 | +0.93 | +1.11 | +0.97 | +0.72 |
| overnight-LO lb=252| +1.06 | +1.01 | +0.96 | +0.36 | +0.96 | +0.87 | +0.36 |

2× cost stress on the flagship `intraday-LO lb=126`: `fee={0, 5, 10, 15, 20}` bps → mean OOS Sharpe `{1.09, 1.07, 1.05, 1.02, 1.00}`, worst-fold `{0.82, 0.80, 0.77, 0.75, 0.72}`. Very cost-robust (low turnover monthly top-quintile).

Regime decomposition (5-fold concatenated OOS covers 2015-03 → 2026-06, so GFC 2008 is out of window):
- COVID 2020-02 → 2020-04 (62d): Sharpe +0.14, return −2.8%, MaxDD −28.6%. Neutral.
- 2022 hike bear (251d): Sharpe +0.02, return −1.9%, MaxDD −17.5%. Basically flat (vs SPY −19.5%, so not disastrous but not a defensive alpha either).
- Full sample Sharpe +1.05.

Correlation of the OOS return series vs the equal-weight 74-stock basket: **ρ = 0.86**.

### Under the routine's tightened acceptance (I)+(II)

Reading `intraday-LO lb=126` against the routine's letter:

- **(I)(1) independent alpha:** basket 5-fold OOS Sharpe 1.07 ≥ 1.0 ✓; worst fold +0.80 ≥ 0 ✓; MaxDD −28.6% ≤ 30% ✓; parameter stable (0.97 → 1.07 across `{60, 90, 126, 180, 252}`) ✓ — **passes**.
- **(II)**守门: not single-ticker ✓; 2× cost survives (Sharpe 1.05 at 10bps, worst 0.77) ✓; no blacklisted assets ✓; worst-fold not disaster ✓; defensive claim not made (2022 flat is fine) ✓ — **passes**.

If we stopped there we would ship this as a strategy. **We don't, and here is why:**

## Why REJECT anyway

### 1. Honest multiple-testing haircut fails DSR

Across this session I ran ~30 signal/parameter/construction variants (7 in the gated e2e plus overnight LO/LS at four lookbacks each, ON−ID at three lookbacks, intraday reversal at 8 configurations, industry-neutralized residual momentum at multiple lookbacks, yield-curve-conditioned sector rotation at four constructions). Re-running `intraday-LO lb=126` at the honest `n_trials=30`:

> DSR: Sharpe 1.05, P(real | 30 trials) = 0.92, need 0.95 → **fail**.

The routine explicitly requires the multiple-testing self-audit and rejects headlines that are "the best of N tries" without a proper haircut. 0.92 is uncomfortably close to 0.95 — but 0.95 is the line and this is under it.

### 2. Correlation 0.86 with the equal-weight basket

At ρ = 0.86 with the 74-stock equal-weight benchmark this is not a diversifier — it is a top-quintile tilt on the same universe with roughly market beta and a 30-40% relative Sharpe uplift. Under criterion (I)(2) — the "real diversifier" clause requires ρ < 0.4 with a standalone Sharpe ≥ 0.5 — this fails outright.

Combined with the DSR haircut, that leaves nothing solid. Criterion (I)(1) formally passes, but under (I)(1) the acceptance depends on the "1.0" being robust to honest multiple testing, which it isn't.

### 3. Family rule: no more momentum variants

The BACKLOG's DONE list (`main` has 12 strategies including `cs_momentum`, `topk_momentum_rp`, `momentum_tilted_rp`) plus the "REJECTED / EXPLORED / TSMOM" section explicitly says:

> "已在主分支的 12 个策略：... 不要做变体除非修 bug"
>
> "**Time-series momentum / TSMOM** (16 PRs) — 不再做单纯 TSMOM 变体"

`intraday-LO` is definitionally a cross-sectional monthly-rebalance top-quintile momentum strategy — the only novelty is that the signal is 126-day cumulative intraday-only return instead of 126-day cumulative close-to-close return. And on this universe the two are within ~5% Sharpe of each other at every lookback (`intraday-LO lb=126` mean 1.07 vs `total-LO lb=126` mean 1.02; `intraday-LO lb=252` 1.02 vs `total-LO lb=252` 0.97). That is not a distinct mechanism — it is the same factor with a different noise filter.

### 4. The primary claim of this round — overnight persistence — is not what worked

If the story is "overnight retail attention persists → cross-sectional overnight momentum works", every direct test of that claim (overnight-LS, ON−ID-LS, overnight-LO) either failed or was worse than the total analogue. The one PASS in Part 2 is *intraday* momentum, which is the OPPOSITE mechanism the paper predicted (paper says intraday reverts). Claiming "overnight-drift succeeded" from an intraday-only-momentum result would be reverse-engineering the pitch from the answer.

## What would flip the verdict

- **Broader universe.** These 74 large-cap survivors are all liquid and heavily arbitraged. The paper's mechanism works best in the illiquid / small-cap / retail-attention tail. Re-running on the point-in-time SP500 universe (`SP500Universe` / `sp500_close_panel` — needs member OHLC pulled via `YahooChartSource`, ~1200 names including delisted) would give ~15× more names and includes the small-cap slice where the effect should live. That is a data-fetching job, not committed today.
- **A genuine tug-of-war signal that beats close-to-close, not one that ties it.** The paper's headline claim requires `ON − ID` to be strictly better than close-to-close. Here `ON − ID` L/S is Sharpe −0.03 and the LO variant is worse than either component. If a longer/shorter-horizon spread or a variance-weighted version showed a clean edge over close-to-close, the mechanism would be back on the table.
- **Small-cap OHLC data.** The retail-attention channel is a small/mid-cap fact — the effect on IWM/Russell 2000 constituents would be the fair test. Same data blocker as the PIT SP500 case.

## What to record for the next round

The overnight/intraday session data is now committed universe-wide and validated (recon check passes, only 0.9% stale opens). The e2e (`research/overnight_intraday_e2e.py`) is a template for any future firm-level session strategy on this universe. Two low-hanging follow-ups if someone wants to revisit the theme:

1. **Point-in-time SP500 universe** (survivorship-free). Same seven signal constructions. This is what the paper actually tested; if the effect exists it should appear there.
2. **Intraday-only vs total momentum on a broader universe.** The 5% intraday-over-total Sharpe advantage on 74 names may amplify on 500+ names — but if it stays a 5% edge, it is still just another momentum variant and the family rule still applies.

Do **not** re-run this on the same 74-name committed universe with a slightly different lookback and claim the DSR gate as a pass. That is the multiple-testing failure mode the rejection catches.
