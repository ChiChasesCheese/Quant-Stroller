# REJECTED — Residual (idiosyncratic) momentum (Blitz-Huij-Martens 2011)

**Run:** 2026-06-26 · branch `agent/strategy-2026-06-26-residual-momentum`
**Verdict:** does **not** clear acceptance (I)+(II). No PR. BACKLOG → REJECTED.
**One-liner:** On a 74-name liquid US mega-cap universe the residual long-short
spread has ~zero edge (full Sharpe **0.03**), and the long-only tilt is closet
equity beta (corr **0.88** to SPY *and* to cs_momentum, MaxDD **-56%**). Neither
the independent-alpha nor the diversifier criterion is met.

---

## Mechanism (what was implemented)

Blitz-Huij-Martens: rank stocks on the momentum of their **residual** returns
(returns after stripping rolling market beta), not raw returns. Residual
momentum should have a higher information ratio and lower correlation to plain
price momentum because it removes the time-varying factor exposure that drives
momentum crashes.

Daily adaptation (`src/quant/strategy/residual_momentum.py`):
1. Rolling 252-day market-model regression of each stock's daily return on SPY
   (vectorized rolling cov/var → `beta`, `alpha`); `residual = r - alpha - beta*r_m`.
2. Formation = standardized residual over the 12-1 month window
   (`mean(eps)/std(eps)` over `[t-252, t-21]`, skipping the last month).
3. Rank cross-sectionally; **long-only** top-fraction tilt on `PortfolioEngine`,
   **long-short** beta-neutral spread computed in the research harness.

Strictly causal: every op is a backward `rolling`; truncation-invariance is
unit-tested (`tests/test_residual_momentum.py::test_no_lookahead_truncation_invariance`).

## Data (clean — receipt below)

- **Universe:** 74 liquid US large/mid-caps + SPY (market factor), daily
  2004-01-02 → 2026-06-25, from the committed `market_data/` baseline via
  `load_bars(..., store=CsvBarStore())` (64 new CSVs fetched on this branch).
- **`audit_universe`:** 75/75 series **OK, zero FAIL**. One universe-level
  **WARN — survivorship**: "no series ends early → universe likely excludes
  delisted/dead names; results may be survivorship-biased **upward**". This is a
  current-name basket; the bias direction is *favourable*, so it can only flatter
  the result — and the result still fails. Fully fixing it needs delisted names
  (CRSP / survivorship-free source), which we don't have.
- Representative `audit_bars(...).to_dict()`: SPY 22.5y / AAPL 22.5y / META 14.1y
  / V 18.3y, all `worst="ok"`, OHLC sane, XNYS-aligned, no outliers, regimes
  GFC/COVID/Hike covered. (Full JSON printed by the harness.)

## Results (US 5bps double-sided unless noted)

### Long-only top-20% tilt (the basket headline)
| metric | value |
|---|---|
| full-sample Sharpe | **0.68** |
| CAGR / MaxDD | 13.1% / **-56.1%** |
| 70/30 OOS Sharpe | 0.94 |
| 5-fold expanding, per-fold Sharpe | 0.20 / 1.45 / 0.89 / 0.45 / 1.04 → **worst +0.20**, 5/5 positive |
| 2× cost (10bps) | full Sharpe 0.65; worst fold +0.18 |
| corr vs **cs_momentum** | **0.882** |
| corr vs SPY (buy&hold) | **0.883** |

Regime (long-only): 2021 bull +0.84, **2022 hikes -0.06**, 2023-25 +1.14. The
OOS 0.94 is bull-market beta, not alpha — the strategy is ~fully long equity
(corr 0.88 to SPY) and eats the entire 2008 crash (MaxDD -56%).

### Long-short residual spread (the actual idiosyncratic alpha, beta-neutral)
| metric | value |
|---|---|
| full-sample Sharpe | **0.03** |
| ann return / MaxDD | 0.5% / -54% |
| 5-fold per-fold Sharpe | -0.30 / 1.06 / -0.22 / -0.34 / 0.30 → **worst -0.34**, 2/5 positive |
| corr vs cs_momentum / SPY | 0.245 / 0.016 |

Regime (long-short): **2021 bull -1.13** (the meme/reopening momentum crash hit
it anyway), 2022 +0.01, 2023-25 +0.36. The low correlation is the mechanical
consequence of dollar-neutrality, not of alpha.

### Parameter stability
27-cell neighbour grid (reg_window 189/252/315 × formation 189/252/315 ×
top_frac 0.15/0.2/0.3) on the **long-only** OOS: 0.74–1.18. Looks stable, but
this is measuring beta exposure, not the residual signal (the long-only full-
sample Sharpe stays 0.55–0.79 with -56% DD across the whole grid).

## Why it fails acceptance (I)+(II)

- **(I).1 independent alpha** — needs basket 5-fold OOS Sharpe ≥ 1.0, worst fold
  ≥ 0, MaxDD ≤ 30%. Long-only: 5-fold mean 0.81, full Sharpe 0.68, **MaxDD -56%
  ≫ 30%**. Long-short: 0.03. **FAIL.**
- **(I).2 true diversifier** — needs corr < 0.4 *and* standalone OOS Sharpe ≥ 0.5
  net of cost. Long-only corr 0.88 (not a diversifier). Long-short corr 0.25 < 0.4
  **but** Sharpe 0.03 < 0.5 — this is exactly the routine's explicitly-excluded
  "低相关 + Sharpe ≈ 0" case (mechanical neutrality, no alpha). **FAIL.**
- **(II) gates:** 2× cost survives and no blacklisted names were used, but those
  don't matter once (I) fails.

## Honest interpretation

Blitz-Huij-Martens document residual momentum on the **full CRSP cross-section**
(1930-2009, thousands of names incl. small/mid caps and delisted stocks). The
edge lives in cross-sectional *breadth* and dispersion. On 74 highly liquid
mega-cap **survivors** the idiosyncratic dispersion is too small for the residual
sort to separate winners from losers, so the long-short spread collapses to ~0 —
and survivorship bias only flatters this number, so the true edge is ≤ 0. The
long-only version is not a residual-momentum strategy in any meaningful sense; it
is a long-equity basket with a momentum tilt that the market factor dominates.

## When it would be worth retrying

1. **Breadth + survivorship-free data:** Russell-1000/3000 incl. delisted names
   (CRSP or a paid survivorship-free vendor). This is the single biggest lever
   and the reason the academic result holds.
2. **Industry neutralization:** Blitz also strips *industry* return, not just
   market. A single-factor (market-only) residual leaves sector momentum in.
3. **A real long-short engine** (BACKLOG infra TODO) for executable beta-neutral
   PnL with proper financing/borrow costs, instead of a research-harness proxy.
4. **Small/mid-cap tilt:** the anomaly is strongest where idiosyncratic vol is
   high; a mega-cap-only universe is the worst case.

Until (1) lands, residual momentum is **data-gated**, not mechanism-dead.
Implementation + tests are kept on the branch (correct, green, truncation-tested)
so a future breadth-enabled run can reuse `residual_panel` directly.
