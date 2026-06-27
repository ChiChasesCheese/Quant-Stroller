# REJECTED — Betting-Against-Beta on a point-in-time, survivorship-free S&P 500

**Topic:** Betting-Against-Beta (BAB), Frazzini & Pedersen (2014).
**Branch:** `agent/strategy-2026-06-26-bab-pit`
**Verdict:** **REJECT** — fails acceptance (I) and (II).
**Supersedes:** the earlier survivorship-biased reject on branch
`agent/strategy-2026-06-26-bab` (70 current-survivor large-caps, full Sharpe
−0.33). That universe didn't count; this is the real verdict on the de-biased
cross-section.

## Why this re-run exists

The first BAB pass shorted high-beta names from a basket of 70 stocks that all
*survived to today*. Every delisted high-beta blow-up (Lehman, Bear Stearns,
Wachovia, Countrywide, SVB, …) was silently absent from the short leg — exactly
the names BAB is supposed to profit from shorting into their deaths. That biases
the long-low/short-high spread and the result is not admissible. This run instead
uses a **prebuilt point-in-time-masked close panel** so the cross-section on each
day is the *actual* historical S&P 500 membership, delistings included.

## Data & hygiene (receipt: `research/bab_pit_audit.json`)

- `data/pit/close.parquet` — 733 tickers × 5637 daily bars, 2004-01-02 → 2026-05-29.
  A cell is NaN on any day the ticker was **not** an index member, so non-members
  and post-exit names are already excluded. Mean **389 valid names/day** (min 278,
  max 503). Names that exit the index are NaN'd after their last available price
  (the mask liquidates them there → captures the exit loss).
- `data/pit/missing.txt` — **252** historical members with no price (purged
  bankruptcies + acquisitions Yahoo dropped). The panel covers **~80%** of the
  true historical index, so the **losers (short-high-beta) leg is understated** —
  if anything this biases BAB *upward*, and it is still rejected.
- **`audit_universe` survivorship flag flipped from WARN → OK:**
  `"146 series terminate early (delistings present)"` and `universe_size` OK at
  663 audited names. The classic survivorship blind-spot WARN is **absent** — the
  de-biasing is confirmed working. (Per-name `audit_bars` is run over close-only
  frames; the universe-level checks are the relevant receipt here.)
- **Bad-tick winsorization (mandatory).** The free Yahoo panel carries corrupt /
  unadjusted prints — e.g. `TIE` close 10100 vs prev 1.4 (+721,200%), `CFC` 126
  vs 0.028; **283 ticker-days print a daily return above +100%**. A single 7213×
  tick makes that day's equal-weight market proxy ≈ +1500% and detonates every
  rolling beta. Daily returns are therefore **winsorized to ±50%** before forming
  the market proxy or any beta. The verdict is **insensitive** to this threshold
  (clip ∈ {0.30, 0.50, 0.75, 1.00} → full-sample Sharpe −0.08…−0.04, worst fold
  −0.54, GFC-2008 −0.39…−0.32 throughout).

## Method

- **Market proxy** = cross-sectional equal-weight return of the panel itself
  (self-contained, no ETF dependency).
- **Causal beta** (Frazzini-Pedersen): `beta = rho·σ_i/σ_m`, shrunk 0.6 toward 1,
  252-day windows, all rolling stats strictly backward; truncation-invariance test
  proves no look-ahead.
- **BAB weights**: rank-weighted long low-beta / short high-beta, each leg
  inverse-beta scaled to ex-ante beta ≈ 1 (market-neutral spread). Monthly
  rebalance, decision at *t* executes into *t+1*. PnL simulated in this research
  harness (PortfolioEngine is long-only). US **5 bps** cost, doubled to 10 bps for
  the robustness row.

## Results (whole PIT universe, headline = basket)

| Metric | Value |
|---|---|
| Full-sample Sharpe (5 bps) | **−0.06** |
| CAGR / MaxDD | −2.3% / −52% |
| 70/30 IS → OOS Sharpe | +0.11 → **−0.37** |
| 5-fold expanding: mean / **worst fold** | +0.05 / **−0.54** |
| 2× cost (10 bps) Sharpe | −0.07 (signal ≈ 0 pre-cost; cost not the issue) |

**5-fold expanding walk-forward**

| fold | OOS window | Sharpe |
|---|---|---|
| 1 | 2010-09 → 2013-11 | +0.43 |
| 2 | 2013-11 → 2016-12 | +0.12 |
| 3 | 2016-12 → 2020-02 | +0.50 |
| 4 | 2020-02 → 2023-04 | −0.27 |
| 5 | 2023-04 → 2026-05 | −0.54 |

**Parameter stability** — beta window {126, 189, 252, 378, 504}: Sharpe −0.05 to
−0.10 (all negative, spread small). Shrink sweep {0.4→1.0}: −0.17 → +0.18 (only
the no-shrink end nudges positive, still ≪ 0.5). Rebalance {10,21,42}d: ≈ −0.08.

**Construction robustness** — plain dollar-neutral low-minus-high-beta tertile
spread (no inverse-beta leverage): Sharpe **−0.33**. Agrees in sign with BAB → the
near-zero/negative low-minus-high return is **structural**, not a leverage
artifact.

### Regime decomposition — the crisis-alpha thesis is falsified

BAB's headline selling point is "it pays in crises." With the de-biased panel the
**2008 GFC cross-section is now in-sample** for the first time, and:

| Regime | Sharpe | total ret |
|---|---|---|
| **GFC 2008** | **−0.38** | −25.4% |
| 2010-2019 expansion | +0.23 | +21.9% |
| **COVID 2020** | **−0.22** | −10.2% |
| 2021 bull | +0.45 | +6.6% |
| **2022 hike bear** | **−0.14** | −4.0% |
| 2023-2025 recovery | −0.54 | −24.5% |

All three stress regimes — **2008, 2020, 2022 — are negative**. The defensive /
crisis-alpha claim does not survive contact with the survivorship-free 2008 data.

**Correlation vs existing book** (daily returns, same PIT panel): max |corr| =
**0.34** (−0.28 CSMomentum, −0.30 TrendFollowing, −0.26 RiskParity, −0.34 EW
market). Genuinely low correlation — but with a standalone Sharpe ≈ 0 this is
exactly the disallowed "low-corr / Sharpe ≈ 0" case the routine forbids.

## Why it fails acceptance

- **(I)-1 independent alpha** — needs 5-fold OOS Sharpe ≥ 1.0 with worst fold ≥ 0.
  Got mean +0.05, **worst fold −0.54**. Fail.
- **(I)-2 true diversifier** — needs net Sharpe ≥ 0.5 *and* corr < 0.4. Corr is
  0.34 (passes) but **Sharpe −0.06 ≪ 0.5**. Fail. Routine explicitly bars the
  low-corr/≈0-Sharpe escape hatch.
- **(II) gates** — crisis claim must be *measured* positive in 2008/2022; both are
  negative. MaxDD −52% also exceeds the 30% ceiling. Fail.

## Did the de-biased universe change the verdict?

**No — still REJECT, but for a sharper reason.** The headline moved from −0.33
(survivor basket) to −0.06 (PIT, winsorized): including the delisted high-beta
names you *should* have shorted made BAB **less bad**, consistent with
survivorship having hidden short-leg gains. But it does not flip the sign, and the
decisive new evidence — the now-available **2008 GFC cross-section is −0.38** —
**refutes the "BAB is crisis insurance" thesis** on clean data rather than merely
reporting it as unavailable. Post-2014 (folds 4–5, 2020→2026) the factor is
distinctly negative, matching the published post-GFC BAB decay: zero-rate policy
relaxed the funding/leverage constraint BAB monetises, while mega-cap high-beta
growth (2020-21 meltup, 2023-25 AI) beat low-beta on a beta-adjusted basis.

## When it would be worth retrying

- A panel that includes the **252 missing bankrupt/acquired names** (fill the
  losers leg) — could lift the short leg, though the sign would have to flip ~0.5
  Sharpe to matter.
- **Industry/sector beta-neutralization** (residualize beta within GICS) to strip
  the sector tilt that loads BAB on whichever sectors happened to be low-beta.
- A **funding-liquidity conditioning** variant (TED spread / repo) that only takes
  the bet when the constraint is binding — but that is a different factor, not
  vanilla BAB.

Plain cross-sectional BAB on US large-caps is **dead on arrival** on a
survivorship-free universe. Do not re-run vanilla BAB without one of the above
genuinely new mechanisms.
