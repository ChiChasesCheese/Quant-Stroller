# REJECTED — Betting-Against-Beta (BAB), Frazzini-Pedersen (2014)

**Topic:** BACKLOG C7. **Branch:** `agent/strategy-2026-06-26-bab`. **Verdict: REJECT** —
fails acceptance (I)+(II) decisively. Basket full-sample Sharpe **−0.33**, every
walk-forward fold negative (worst **−0.61**), MaxDD **−84%**. No PR opened.

A clean, honest reject: BAB's low-minus-high-beta premium has **decayed and inverted**
on US large/mid-caps over 2004-2026. This is not a data/cost/implementation problem —
the signal itself is structurally negative in the post-GFC mega-cap-growth regime.

---

## Mechanism (what we tested)

Leverage-constrained investors overweight high-beta assets, flattening the Security
Market Line, so low-beta assets earn higher risk-adjusted returns. BAB goes **long
low-beta, short high-beta**, and **leverage-scales each leg to beta 1** so the spread
is ex-ante market neutral — a pure bet on the SML slope.

- **Beta estimate** (`research/bab_factor.py::RollingBeta`, a `Factor` subclass):
  Frazzini-Pedersen form `β = ρ·(σ_i/σ_m)`, shrunk toward 1
  (`β = 0.6·β̂ + 0.4·1`). Rolling 252-day windows. **Strictly causal**: beta at *t*
  uses returns through *t* only; the harness shifts weights one bar before applying
  to returns. Truncation-invariance check `max|β_full[:k] − β_trunc| = 0.00e+00`.
- **Portfolio** (`bab_weights`): rank-weight `w_i ∝ (z_i − z̄)`, long below-mean-rank
  (low beta), short above; each leg normalised to gross 1, then scaled by `1/β_leg`
  so both legs are beta ≈ 1. Monthly rebalance. rf set to 0 (daily; documented).
- PnL simulated in `research/bab_backtest.py` (PortfolioEngine is long-only, so the
  beta-neutral long-short is run in a clean causal harness, as prior market-neutral PRs).

---

## Data (cleared the bar)

Universe expanded from the committed `market_data/` baseline to **70 liquid US
large/mid-cap single names** across the beta spectrum (staples/utilities → mega-cap
tech), + **SPY** as the beta proxy. Loaded via `load_bars(..., store=CsvBarStore())`
(cache-first; new CSVs committed on this branch). Daily, 2004-01-02 → 2026-06-25.

`audit_bars` on every series + `audit_universe` on the basket — receipts in
`research/bab_audit.json`:

- **71/71 series pass, zero FAIL.** Spans 14.1–22.5y, all aligned to XNYS, all three
  stress regimes (GFC/COVID/Hike) covered.
- **WARN — outliers (4):** MS, PNC, OXY, MO each have one |log-return|>50% bar. These
  are **real events**, not bad ticks (2008 financial-crisis moves for MS/PNC, the
  2020 negative-oil OXY crash, MO's structural dividend/spin history) — kept.
- **WARN — survivorship (universe):** all series survive to 2026-06-25, so the basket
  is **current-name and excludes delisted/dead names** → results are
  **survivorship-biased *upward*** (long-dead low-beta names and blown-up high-beta
  names both omitted). We cannot fully fix this without a point-in-time delisted
  universe. Bias direction matters here: it would *flatter* BAB, so the true result is
  **if anything worse** than the already-negative number below — it does not rescue the
  reject.
- Analysis capped at the last **complete** session (2026-06-25); Yahoo's current-day
  partial bar has internally inconsistent OHLC (low>open) and is excluded rather than
  dropping otherwise-clean symbols over `ohlc_sanity`.

---

## Results (basket headline — whole 70-name universe, US 5 bps, monthly reb)

| metric | value |
|---|---|
| **Sharpe (full)** | **−0.33** |
| CAGR | −7.4% |
| MaxDD | −84.3% |
| Sortino | −0.43 |
| avg gross leverage | 2.12× |

### Walk-forward (no tuning → time-regime robustness, not overfit guard)

70/30 split: IS Sharpe −0.15, **OOS Sharpe −0.62**.

| fold | window | Sharpe |
|---|---|---|
| 1 | 2004-01 → 2008-06 | −0.33 |
| 2 | 2008-07 → 2012-12 | −0.10 |
| 3 | 2012-12 → 2017-06 | −0.19 |
| 4 | 2017-06 → 2021-12 | −0.40 |
| 5 | 2021-12 → 2026-06 | **−0.61** (worst) |

**Every fold negative.** Mean −0.33, worst −0.61.

### Cost robustness

| cost | Sharpe | CAGR |
|---|---|---|
| 1× (5 bps) | −0.33 | −7.4% |
| 2× (10 bps) | −0.34 | −7.5% |

Cost is irrelevant — the signal is negative *before* cost matters.

### Parameter stability (beta window) — stably **negative**

| beta window | 126 | 189 | 252 | 378 | 504 |
|---|---|---|---|---|---|
| Sharpe | −0.28 | −0.32 | −0.33 | −0.37 | −0.38 |

Spread 27% of mean (within the ≤30% bar) — but stable around a **negative** centre.
Shrink sweep: 0.4→−0.44, 0.6→−0.33, 0.8→−0.19, 1.0→−0.04 — even raw, unshrunk
betas only reach ≈0, never positive. Rebalance 10/21/42d: −0.37/−0.33/−0.36.

### Construction robustness — is the negative sign a leverage artifact? No.

Plain **dollar-neutral** low-minus-high-beta *tertile* spread (equal-weight, no
inverse-beta scaling): Sharpe **−0.68**, CAGR −18%. It agrees in sign with (and is
worse than) the inverse-beta BAB → the negative low-minus-high-beta return is
**structural**, not an artifact of the leg scaling.

### Regime decomposition

| regime | Sharpe | total return |
|---|---|---|
| GFC 2008 | −0.46 | −28% |
| 2010-2019 expansion | 0.00 | −8% |
| COVID 2020 | −0.46 | −14% |
| 2021 bull | −0.81 | −15% |
| **2022 hike bear** | **+0.62** | **+12%** |
| 2023-2025 recovery | −1.00 | −55% |

Only 2022 (the one year high-beta tech sold off hard) is positive. The "defensive /
crisis-alpha" sales pitch **fails its own test**: **GFC 2008 is −0.46** and COVID 2020
is −0.46. Low-beta did not protect in the actual crises here.

### Correlation vs existing book (daily returns)

| | CSMomentum | TrendFollowing | RiskParity | SPY |
|---|---|---|---|---|
| **BAB** | −0.29 | −0.20 | −0.17 | −0.29 |

Max |corr| = 0.29 (< 0.4). Low — but mechanically so (a beta-neutral long-short is
structurally decorrelated from a long-only book). Per the tightened standard this is
**exactly the disallowed case**: low correlation with a **negative** standalone Sharpe
is not a diversifier, it's a money-loser that happens to be uncorrelated.

---

## Which gates failed

- **(I).1 independent alpha — FAIL.** 5-fold OOS Sharpe negative (mean −0.33), worst
  fold −0.61 < 0, MaxDD −84% ≫ 30% cap.
- **(I).2 true diversifier — FAIL.** corr < 0.4 holds, but standalone net-of-cost
  Sharpe is **negative**, not ≥ 0.5. The "low-corr ≈ 0-Sharpe" escape hatch is closed.
- **(II) gatekeepers:** crisis-alpha claim fails (2008 and 2020 both negative); worst
  fold catastrophic. (Cost survives, no blacklist names — but (I) already fails.)

## Why (economic read)

BAB is a *funding-liquidity* premium: it pays when leverage is constrained/expensive.
2010-2021 was the opposite — zero rates made leverage cheap, relaxing the very
constraint BAB monetises, and a decade-plus of mega-cap **high-beta growth** (FAANG,
then the 2023-2025 AI rally) meant high-beta persistently *beat* low-beta on a
beta-adjusted basis. This matches the published post-GFC decay of BAB and the known
sensitivity of low-vol/low-beta strategies to the rate regime. The single positive
year (2022) is the exception that proves the mechanism: BAB is short high-beta, so it
only wins when high-beta de-rates.

## When to revisit

- **Not** as a standalone alpha on US large-caps — structurally negative this regime.
- Possibly worth a look **only** if: (a) a sustained high-rate / tight-funding regime
  persists *and* mega-cap-growth leadership breaks (BAB needs both), or (b) applied to
  a **much broader small/micro-cap** universe where the leverage constraint bites
  harder and a point-in-time **delisted** universe removes the survivorship flatter —
  but that needs a fundamental/PIT data source this repo lacks.
- The `RollingBeta` causal estimator + long-short harness are reusable for
  **residual / idiosyncratic momentum** (BACKLOG: market-beta-neutralised momentum),
  which is a different, more promising mechanism.

## Repro

```
uv run python research/bab_universe.py     # fetch + audit (writes bab_audit.json)
uv run python research/bab_backtest.py      # full validation tables above
```
