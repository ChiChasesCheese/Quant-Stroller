# REJECTED — Overnight-vs-Intraday cross-sectional pick on US equity ETFs

**Date:** 2026-07-04   **Script:** `research/overnight_xs_e2e.py`
**Backlog item:** C4 (P1) — overnight vs intraday decomposition, "signal research OK, tradable
version data-gated" tag lifted because ETF opens are tradable in the committed `market_data/`
baseline.
**Verdict:** REJECT. Two independent failures: standalone Sharpe (0.44) is far below the 1.0 bar
AND the "diversifier" hatch (Sharpe ≥ 0.5 with corr < 0.4) is closed at both ends (0.44 < 0.5 and
correlation with an equal-weight buy-and-hold of the same basket is **+0.95**).

## Thesis and mechanism

Lou-Polk-Skouras (2019, *A Tug of War: Overnight versus Intraday Expected Returns*) decompose the
close-to-close daily return of a US stock into two orthogonal legs:

```
overnight_t = open_t / close_{t-1} - 1
intraday_t  = close_t / open_t - 1
```

The empirical fact on our 13-ETF universe (2004-01-02 → 2025-12-31, from committed OHLC in
`market_data/us/stock/`) reproduces cleanly:

| ETF | overnight ann. | intraday ann. | close-to-close ann. | overnight share |
|---|---:|---:|---:|---:|
| SPY | 6.5% | 3.4% | 10.0% | 65% |
| QQQ | 11.0% | 4.1% | 15.2% | 73% |
| IWM | 11.1% | −1.5% | 9.6% | **116%** |
| DIA | 5.1% | 3.3% | 8.6% | 60% |
| XLE | 10.3% | −0.8% | 9.8% | **105%** |
| XLF | 10.0% | −1.8% | 8.1% | **124%** |
| XLK | 10.1% | 4.6% | 14.5% | 69% |
| XLI | 8.2% | 1.9% | 10.1% | 81% |
| XLB | 7.7% | 0.5% | 8.3% | 93% |
| XLP | 3.4% | 3.5% | 6.8% | 50% |
| XLU | 6.4% | 1.2% | 7.6% | 84% |
| XLV | 8.0% | 0.9% | 8.8% | 91% |
| XLY | 10.2% | 1.7% | 11.6% | 88% |

So the *stylized fact* holds: on this 22-year window, essentially all the long-run drift on most
US equity ETFs came at night. IWM, XLE, XLF have negative intraday drift over the full period.

The strategy under test isolates that leg *cross-sectionally* — different from `cs_momentum`,
which ranks on total close-to-close return. If overnight strength is stickier than raw momentum,
picking the ETFs with the biggest recent overnight tally should improve on `cs_momentum`.

**Two scores tried** (one grid, both counted in `n_trials`):
- `overnight_score(L)` — rolling L-day cumulative overnight return.
- `overnight_minus_intraday_score(L)` — rolling L-day cumulative (overnight − intraday), the
  tug-of-war spread that also penalises intraday-heavy ETFs.

**Portfolio construction** (pre-registered, both scores identical):
- Universe: SPY, QQQ, IWM, DIA + 9 sector ETFs (XLE, XLF, XLK, XLI, XLB, XLP, XLU, XLV, XLY) = 13.
- Rank cross-sectionally, top-K equal-weight, K = 5 (~38% of the universe).
- Rebalance on the first trading day of each calendar month (strictly causal — decided from the
  *prior* bar's month, so a future truncation cannot flip a rebalance flag).
- Long-only, weights sum to 1 when the basket is populated.
- Costs: 5 bps per trade side (US mandate); also stressed at 10 bps.

## Result — headline table (basket, 5-fold expanding OOS through the `run_experiment` harness)

Sample: 2004-01-02 → 2025-12-31 (5535 trading days, 22 years).
`n_trials = 12` charged for DSR = 2 scores × 6-cell parameter grid.

| what | full-sample OOS Sharpe | MaxDD | run_experiment verdict |
|---|---:|---:|---|
| overnight-only score (headline) | +0.44 | −34.3% | REJECT (deflated_sharpe FAIL) |
| overnight − intraday spread | +0.52 | −42.6% | REJECT (deflated_sharpe FAIL) |
| cs_momentum baseline, same universe / lookback / K | +0.55 | (n/a) | reference |
| equal-weight basket buy-and-hold | +0.54 | (n/a) | reference |
| SPY buy-and-hold (single symbol, reference only) | +0.53 | (n/a) | reference |

The signal underperforms the trivial baselines — a 1/N monthly-rebalanced hold of the same 13
ETFs beats the overnight-picker.

## 5-fold OOS by fold (headline, 5 bps, embargo = 63 days) — per task requirement

| fold | window | Sharpe |
|---|---|---:|
| 1 | 2014-12-30 → 2017-03-10 | +0.15 |
| 2 | 2017-03-13 → 2019-05-23 | +0.30 |
| 3 | 2019-05-24 → 2021-08-03 | +0.85 |
| 4 | 2021-08-04 → 2023-10-16 | **−0.10** |
| 5 | 2023-10-17 → 2025-12-31 | +0.83 |

Worst fold **−0.10**, mean **+0.41**. Fails the "worst-fold ≥ 0" requirement; also fails the DSR
gate on every parameter neighbour. The wide fold-to-fold spread (−0.10 to +0.85) is much larger
than a real edge would produce over 2.2-year windows.

**70/30 chronological split:** train Sharpe +0.25 (2004-01-02 → 2019-05-23), test Sharpe +0.56
(2019-08-23 → 2025-12-31). Test looks better than train because the last five years are just a
strong equity beta window; the strategy captures it because it *is* nearly equity beta (see
correlation below).

## 2× cost robustness — a false pass

| cost | full-sample Sharpe | 5-fold Sharpes |
|---|---:|---|
| 5 bps  | +0.44 | [+0.15, +0.30, +0.85, −0.10, +0.83] |
| 10 bps | +0.43 | [+0.13, +0.28, +0.83, −0.12, +0.81] |

Doubling the cost barely moves the number — but that is *not* a sign of a robust edge here. It's
a sign that monthly rebalance produces so few trades (roughly 12 × 40% turnover ≈ 5 name-switches
per year across a 5-name book) that the cost line is a rounding error. The signal survives 2×
cost *because it wasn't paying any cost to begin with*, not because it has margin.

## Parameter sensitivity (6 near-neighbour configurations, all through `run_experiment`)

| lookback | top_k | Sharpe | MaxDD | verdict |
|---:|---:|---:|---:|---|
| 42 | 4 | +0.43 | −31.6% | REJECT |
| 42 | 5 | +0.48 | −31.9% | REJECT |
| 63 | 4 | +0.43 | −33.0% | REJECT |
| 63 | 5 | +0.44 | −34.3% | REJECT (headline) |
| 63 | 6 | +0.49 | −35.7% | REJECT |
| 84 | 5 | +0.52 | −35.2% | REJECT |

Best-of-six +0.52; max deviation from headline +0.08. Parameter surface is *stable* (all values in
[0.43, 0.52]) but stably below the bar — no cherry-picked corner rescues it, and DSR at
n_trials=12 rejects them all.

## Regime breakdown (headline signal, 5 bps)

| regime | days | Sharpe | cumulative return |
|---|---:|---:|---:|
| bull 2010-2019 | 1260 | +0.35 | +22.1% |
| covid 2020-2021 | 505 | +0.68 | +35.7% |
| **rates 2022** | 251 | **−0.67** | **−14.8%** |
| recover 2023-2025 | 752 | +0.85 | +44.0% |
| pre-GFC 2004-2007 / GFC 2008-2009 | 0 | n/a | n/a — 5-fold OOS starts after warmup |

The 2022 rate-hike drawdown of −14.8% (Sharpe −0.67) is a direct hit against any "defensive /
diversifier" pitch. Under the task's acceptance rules, if a strategy is going to shelter under
Criterion (I.2) (diversifier), 2022 must be an implemented positive contribution — and it isn't.

## The killer: correlation with the equal-weight basket

| peer (daily returns, common OOS window) | correlation with headline |
|---|---:|
| cs_momentum(same universe, same params) | **+0.948** |
| equal-weight basket buy-and-hold | **+0.953** |
| SPY buy-and-hold | +0.939 |

The overnight-picker is essentially the equal-weight basket with a small tilt. It's not a real
diversifier — it's SPY-beta wearing a different label. Criterion (I.2) requires corr < 0.4 AND
standalone Sharpe ≥ 0.5; both fail (0.95 and 0.44).

## Why the mechanism didn't help at the ETF level

The Lou-Polk-Skouras finding on individual US stocks — different investor cohorts trade at
different times, so overnight and intraday returns are semi-independent signals — is real *at
the stock level*. At the ETF level three things dilute it:

1. **Diversification washes the intraday leg.** Sector ETFs are 30–70 large-cap constituents;
   idiosyncratic HFT-driven intraday moves average out inside the ETF, so the intraday leg is
   already close to the market's true intraday return — there's less differentiation to rank on.
2. **Overnight leg magnitude tracks total leg magnitude** on ETFs (correlation of trailing
   overnight-sum vs trailing total-return on the 13 ETFs is ~0.95 over 63-day windows). Ranking
   on overnight ≈ ranking on total, which is what `cs_momentum` already does — and does slightly
   better (0.55 vs 0.44), because the trailing overnight leg has a bit more noise than the total.
3. **Only 13 columns to rank across.** The tug-of-war paper's edge shows up with hundreds of
   cross-section slots; picking top-5 of 13 is coarse and swings a lot fold-to-fold (fold-Sharpe
   range −0.10 to +0.85).

The natural extension — cross-section on individual stocks, not ETFs — needs a survivorship-free
name-level OHLC universe (S&P 500 point-in-time). `SP500Universe` exists in the repo but only
close-only, not open + close. Adding open to that panel would open door for the correct test but
is a separate infra task (see BACKLOG cross-source data plumbing).

## Acceptance check-list — for the record

| requirement | result |
|---|---|
| (I.1) standalone basket 5-fold OOS Sharpe ≥ 1.0, worst fold ≥ 0 | FAIL (0.44, worst −0.10) |
| (I.2) real diversifier: standalone ≥ 0.5 AND corr < 0.4 | FAIL (0.44 < 0.5, corr 0.95) |
| (II) 2× cost survival | technically pass but trivial (~0 turnover cost) |
| (II) 2022 positive contribution if pitched as defensive | FAIL (−14.8%) |
| (II) basket headline not single-symbol cherry-pick | OK (13 ETFs) |
| (II) no blacklisted anchors | OK |
| (II) DSR under honest `n_trials` | FAIL (all 12 grid cells REJECT) |

## When it would be worth revisiting

- **Individual-stock cross-section over the PIT S&P 500 universe.** The Lou-Polk-Skouras premium
  is a *name-level* fact; ETFs eat the dispersion. Requires an OHLC (not just close) survivor-free
  US equity panel — the closes exist in the repo, the opens do not.
- **Overnight-only holding of a single index** (buy at close, sell at open, cash all day). That's
  the tradable claim but it's a *single-symbol* strategy which the task explicitly forbids as a
  headline; also, at 5 bps × 2 sides × 252 = 25% annual cost drag it dies unless one can get
  execution to 1-2 bps at the open cross, which is a broker-relationship question, not a
  strategy question.
- **Combined signal.** Overnight-only lost to `cs_momentum` (0.44 vs 0.55). A blend (e.g. rank on
  overnight but exit when intraday is deeply negative) has some promise but is 20 more parameters
  and by the time it works we're overfitting the same 22-year window.

## Retire from BACKLOG

Move C4 from TODO → REJECTED / EXPLORED. Add caveat that the ETF-level version is dead; the
name-level version needs open-price data on the survivorship-free universe before it's worth
another spin.
