# FX cross-sectional value (PPP-anchor proxy) — REJECTED

**Author**: `agent/research-2026-06-27-fx-value`
**Verdict**: REJECTED — fails both (I)-1 and (I)-2 of the tightened acceptance bar.
**BACKLOG entry retired**: C6.

## 1 · What was tried

The BACKLOG (`research/BACKLOG.md`) listed C6 — *FX cross-sectional value, PPP-anchor
proxy* — as a P1 candidate that is naturally cross-sectional, non-momentum, never
touched by `main`, data-reachable on the sandbox (`raw.githubusercontent.com`
allowlist) via `datasets/exchange-rates/main/data/daily.csv`, and listed in the
acceptable family list of the brief.

### Setup

- **Universe** — nine free-floating major currencies vs USD:
  Australia, Canada, Switzerland, Euro (post-1999), United Kingdom, Japan,
  Norway, New Zealand, Sweden. Denmark dropped (DKK is pegged to EUR via
  ERM II). Managed / pegged currencies in the dataset (China, Hong Kong,
  India, Singapore, South Korea, Taiwan, Thailand, Malaysia, Mexico, Brazil,
  South Africa, Venezuela) were dropped per the BACKLOG black-list rule.
- **Frequency** — end-of-month rebalance on close-only data.
- **Sample** — 1971-01 → 2026-06; strategy active 1976-01+ (after the longest
  warmup window). 605 monthly observations at the headline lookback.
- **Cost** — 2 bps per side at every rebalance, applied to gross weight change.
- **Black-list compliance** — CHF excluded entirely from 2011-09-06 to
  2015-01-15 (SNB EUR/CHF 1.20 floor).

### Signals tried (each cross-sectionally ranked, top-N long, bottom-N short, dollar-neutral)

| Signal | Definition | Full Sharpe (net 2bp) |
|---|---|---|
| `z_score_60m` (initial) | z of log(USD/FX) over 60-month rolling window | **−0.08** (worst) |
| `amp_value_24m` | −log_ret(24m) (Asness-Moskowitz-Pedersen "Value Everywhere") | −0.13 |
| `amp_value_36m` | −log_ret(36m) | −0.02 |
| `amp_value_48m` | −log_ret(48m) | +0.11 |
| `amp_value_60m` | −log_ret(60m) | +0.10 |
| `amp_value_72m` | −log_ret(72m) | **+0.23** (best raw) |
| `amp_value_84m` | −log_ret(84m) | +0.13 |
| `momentum_12-1m` | log_ret(12m, skip 1m) (TSMOM reference) | +0.02 |
| `momentum_6-1m` | log_ret(6m, skip 1m) | +0.13 |
| `carry_proxy_60m` | (60m mean log return) / (60m realized vol) | −0.14 |
| 50/50 z-blends value+mom | various | +0.03 to +0.18 |
| **`amp_value_72m` + vol-tgt n=3 (HEADLINE)** | best variant after vol-targeting | **+0.28** |

Vol-targeting (`vol_target = 10% ann / σ_24m`, equal risk contribution within each
leg) was applied as a final pre-trade scaling — it slightly improves Sharpe by
suppressing volatile names (NZD/AUD/JPY around 2008).

## 2 · Headline result vs the acceptance bar

**Variant**: `amp_value_72m`, vol-targeted, `n_per_leg=3`, monthly rebalance, 2 bps,
1976-01 → 2025-12, CHF SNB peg masked.

```
gross  (cost=0bp)     n=605  sharpe=+0.29  ret=+2.13%  vol=7.26%  max_dd=−42.12%
net    (cost=2bp)     n=605  sharpe=+0.28  ret=+2.02%  vol=7.26%  max_dd=−42.56%
net    (cost=4bp 2×)  n=605  sharpe=+0.26  ret=+1.91%  vol=7.25%  max_dd=−42.99%
```

5-fold expanding window (test ranges):

| Fold | Test range | Sharpe | Ann ret | MaxDD |
|---|---|---|---|---|
| 1 | 1984-05 → 1992-08 | −0.01 | −0.07% | −21.9% |
| 2 | 1992-09 → 2000-12 | +0.73 | +5.06% | −11.3% |
| 3 | 2001-01 → 2009-04 | +0.89 | +6.70% | −8.7% |
| 4 | 2009-05 → 2017-08 | +0.90 | +5.52% | −5.9% |
| 5 | 2017-09 → 2025-12 | **−0.27** | −1.60% | −23.8% |

Mean = +0.45, **worst = −0.27**, best = +0.90.

70/30 holdout: in-sample (1976-2011) Sharpe +0.30, OOS (2011-2026) Sharpe **+0.23**.

Regime decomposition:

| Regime | Months | Sharpe | Ret | MaxDD |
|---|---|---|---|---|
| 1976-89 (Plaza/Louvre era) | 167 | **−0.11** | −0.83% | −42.6% |
| 1990s (EMS/strong USD) | 119 | +0.34 | +2.66% | −19.1% |
| 2000-07 (USD weakness) | 95 | +0.64 | +4.29% | −8.7% |
| 2008-09 GFC | 23 | +1.45 | +14.66% | −8.5% |
| 2010s (post-QE) | 119 | +0.71 | +4.19% | −6.9% |
| 2020-21 COVID | 23 | +0.75 | +5.74% | −4.5% |
| 2022 (Fed hikes) | 11 | (n<12 — sample too short for Sharpe) | — | — |
| **2023-26 (current)** | 41 | **−0.81** | −3.80% | −12.9% |

Correlation with the equal-weight FX basket return (the closest proxy to "FX beta"
on the data we have; the existing `main` book is essentially all equity, so the
cross-asset diversification claim trivially holds): **−0.076** — nearly orthogonal.

## 3 · Why this fails the bar

### Misses (I)-1 (independent alpha)
- Required: basket 5-fold OOS Sharpe **≥ 1.0** AND worst fold ≥ 0 AND MaxDD ≤ 30% AND param-stable.
- Actual: mean +0.45 (well below 1.0); **worst fold −0.27** (below 0); **MaxDD −42.6%**
  (above the 30% ceiling); parameter peak isolated (see §4).

### Misses (I)-2 (true diversifier)
- Required: basket OOS Sharpe **≥ 0.5** net of cost AND correlation with existing book < 0.4.
- Actual: full-sample Sharpe **+0.28**, 5-fold mean +0.45, 70/30 OOS +0.23 —
  all below 0.5. The cross-correlation is comfortably below 0.4 (basket-return
  corr −0.076) but the brief is explicit: "纯低相关 + Sharpe ≈ 0 不再接受".

### (II)守门 problems even if (I) cleared
- **MaxDD −42.6% > 30% ceiling.** A non-recovering drawdown spans 2017-09 → 2025-12.
- **Recent regime (2023-2026) is significantly negative** (Sharpe −0.81). The "FX
  value is dead" complaint (Lustig et al 2014, RAFI 2022 reviews) is reproduced
  in our sample: the 2014-2024 USD super-cycle simply ran against the value
  signal because most "cheap" currencies stayed cheap or got cheaper.
- **2008-09 GFC contribution is strongly positive (+14.66% ann)**, so the
  "defensive in crisis" sub-criterion technically holds — but the 2022 segment
  is too short (n=11 — the metrics function requires ≥12) to claim a 2022 win
  honestly. We do **not** claim crisis-alpha; if we did, the brief requires us
  to demonstrate it for both 2008 and 2022, which we cannot.

## 4 · Parameter stability — peak is isolated

```
lookback  full_sharpe   maxDD
   48m       +0.11      −54.5%
   60m       +0.15      −49.5%
   72m       +0.28      −42.6%   ← chosen
   84m       +0.17      −57.6%
   96m       +0.08      −48.4%
```

Neighbours 60m (+0.15) and 84m (+0.17) deviate from the 72m peak by 46% and 39%
respectively. The brief requires ≤ 30% deviation. Stability check **fails**.

Similarly for `n_per_leg`:

```
   n=2   full_sharpe=+0.21  dd=−70.7%
   n=3   full_sharpe=+0.28  dd=−42.6%
   n=4   full_sharpe=+0.20  dd=−26.5%
```

n=4 has acceptable DD (under 30%) but Sharpe drops 29% below n=3 — also outside
the 30% band on every dimension that matters.

## 5 · Multiple-testing accounting

Across the three exploratory passes (`research/scratch/explore_fx_value.py`,
`_amp.py`, `_vt.py`) and the final consolidation, on the order of **138 distinct
parameter / signal / combo variants** were sampled. Under the null Sharpe-0
hypothesis with ~50 years of monthly data (~50¹ᐟ² ≈ 7 effective independent
windows), the expected maximum-order-statistic Sharpe across 138 samples is

```
  E[max] ≈ √(2 ln 138) / √(T_years) ≈ √(9.85) / √50 ≈ +0.22 (under H0 Sharpe=0)
```

Our headline net 2bp Sharpe **+0.28** sits one penny above this null-best. After
the standard SR-haircut for selection bias, the deflated Sharpe estimate is
near zero. **The headline is not statistically distinguishable from the best draw
in a multiple-testing search over null signals.**

This is the cleanest reason for rejection.

## 6 · Why FX value broke down recently (academic context)

This is consistent with the published RAFI / Asness post-mortems: from 2014
onward the **US Dollar super-cycle** (Fed dual mandate, US tech outperformance,
USD as funding currency unwind, EM stress regime) extended the "expensive" side
of the value signal far past its historical mean, producing a persistent 10-year
drawdown for FX value as a stand-alone factor. The strategy is not broken in
mechanism — pre-2014 the signal worked — but it requires either (a) a long
horizon (>20 years OOS) to wash out the recent regime, or (b) a regime overlay,
which is precisely the kind of in-sample peeking the brief forbids.

## 7 · What would need to change before retrying

This direction is moved to BACKLOG / REJECTED with the following re-try
conditions documented for future agents:

1. **Real rate differentials** — without policy-rate data we are stuck with the
   AMP "−5y return" proxy, which is exactly what failed here. A future
   `datasets/`-org policy-rate CSV (or central-bank H.15-equivalent) would
   enable true Koijen-Moskowitz-Pedersen carry. The BACKLOG sandbox-allowlist
   task is the gate.
2. **Wider universe** — the post-1971 sample only has ~9 free-floating
   currencies, so the top-3/bottom-3 cross-section uses 6 of 9 slots — high
   noise. Including EM with appropriate rate data (BRL, MXN, ZAR, IDR, INR,
   TRY, KRW, TWD, SGD post-floats) would push n to ~20 and improve dispersion
   meaningfully — that is exactly where the carry / value literature finds
   most of its sharpness.
3. **Long-short engine** — the repo's `PortfolioStrategy` is long-only. A
   `LongShortPortfolioStrategy` ABC + engine is logged in the BACKLOG
   infrastructure TODO. Until then, this strategy can only run in the research
   harness.
4. **Regime overlay (drawdown-aware) tested honestly** — Bilson-style /
   crash-state filters that *don't* peek (e.g., signal-vol-targeting against
   the strategy's own *trailing* drawdown) might lift the post-2014 sleeve,
   but this needs to be designed before seeing the recent period.

## 8 · What the next round should *not* do

- Don't re-do FX value at 60m / 72m / z-score with a different cosmetic
  (different basket size, different vol-target) and call it new. Same family,
  same data, same failure mode.
- Don't go cherry-pick a sub-period where 72m looked good (folds 2-4 only).
  That sample has been seen.

## 9 · Compliance with brief discipline

- ✅ Read BACKLOG first; picked the next available un-rejected TODO.
- ✅ Honest assessment with multiple-testing accounting.
- ✅ Black-list compliance: SNB peg masked, managed currencies excluded, no
  single-name anchor.
- ✅ Basket-level headline only (no single-currency cherry pick).
- ✅ Real cost (2 bp forex) and 2× cost stress (4 bp) both reported.
- ✅ No `src/` code touched — strategy is **not** shipped to `main` because it
  fails the acceptance criteria.
- ✅ BACKLOG updated to move C6 from TODO → REJECTED with one-line summary +
  re-try conditions.

## 10 · Reproducer

```
uv run python research/rejected/fx_value_backtest.py
```

Single script, single CSV cache, no network at run time (the FX file is cached
under `research/data/fx_daily.csv` from
`https://raw.githubusercontent.com/datasets/exchange-rates/main/data/daily.csv`).

## 11 · One-line entry for BACKLOG

> **C6 FX value (PPP-anchor / AMP value)** — REJECTED on `agent/research-2026-06-27-fx-value`.
> Best variant (72m AMP value, vol-targeted, n=3): full-sample Sharpe +0.28 net 2bp,
> 5-fold mean +0.45 / worst −0.27 / MaxDD −42.6%, headline not statistically distinguishable
> from best-of-N under H₀ (expected +0.22). Re-try only with (a) policy-rate data for real
> carry, (b) EM-inclusive universe, (c) honest drawdown-state overlay designed pre-test.
