# Residual (idiosyncratic) momentum vs ordinary momentum — honest verdict

**Question.** Does *residual momentum* (Blitz, Huij & Martens 2011) — 12-1 momentum
measured on market-beta-neutralized returns — survive honest validation, and does it
beat ordinary (total-return) 12-1 momentum on the committed US-equity baseline?

**Mechanism under test.** Ordinary momentum is partly a *time-varying market bet*: a
stock that ran up did so partly because the market ran up, so a momentum book inherits a
drifting net market beta. Stripping each stock's return down to its residual (the part not
explained by its trailing market beta) should leave a cleaner *stock-selection* signal —
higher Sharpe and more idiosyncratic.

## Setup

- **Data.** Committed `market_data/` daily closes via `CsvBarStore` (no network).
  28 liquid large-caps, **2008-01-02 → 2022-12-30** (3777 days, 15.0y). Market proxy: **DIA**.
- **Residual stream.** Per name, `beta_hedge(name_ret, DIA_ret, window=252)` — subtracts
  `beta_{t-1} · market_t`, with beta lagged one day (strictly causal).
- **Signal.** Trailing 231-day cumulative return of the stream, `.shift(21)` (12-1: skip the
  most recent month). Computed identically on **total** returns (ordinary) and **residual**
  returns (residual momentum) — the stream is the *only* difference.
- **Book.** Cross-sectionally demeaned, gross-1 dollar-neutral long/short, weights lagged 1
  day, realized on total returns.
- **Validation.** `experiment.stats.honesty_report(..., n_trials=10)` on both books;
  `fit_factor_risk_model` + `factor_risk_decomposition` on each book's last-date weights
  (DIA as the single factor).

Reproduce: `uv run python -m research.residual_momentum_research`

## Result (committed data)

| metric | residual momentum | ordinary momentum |
|---|---|---|
| naive Sharpe | **+0.39** | +0.19 |
| Lo Sharpe (serial-corr corrected) | **+0.35** | +0.15 |
| PSR (P[true SR > 0]) | 0.936 | 0.766 |
| MinTRL vs observed | **17.5y** vs 15.0y | 76.6y vs 15.0y |
| Harvey-Liu haircut (n=10) | 1.00 → survives +0.00 | 1.00 → survives +0.00 |
| equity Sharpe / maxDD | +0.39 / −32.7% | +0.19 / −43.8% |
| last-date systematic fraction | 0.000 | 0.001 |
| last-date idiosyncratic fraction | 1.000 | 0.999 |

## Reading the result

**The mechanism is real, directionally.** Residual momentum doubles the Sharpe of ordinary
momentum (+0.39 vs +0.19), with a shallower drawdown (−32.7% vs −43.8%) and a far shorter
required track record (17.5y vs 76.6y). Stripping the market bet *does* produce a cleaner,
better-behaved book — consistent with Blitz–Huij–Martens. The last-date factor
decomposition confirms residual is marginally more idiosyncratic (1.000 vs 0.999), though
this check is near-degenerate: a *dollar-neutral* long/short book already carries ~zero net
DIA beta by construction, so both books are ~100% idiosyncratic regardless of the signal.
The decomposition therefore does **not** discriminate the two — the Sharpe / drawdown /
MinTRL gap is where the mechanism actually shows up.

**But it does not clear the honesty bar.** With `n_trials=10` (an honest accounting of how
many momentum variants one would try), the Harvey-Liu multiple-testing haircut removes the
*entire* Sharpe of **both** books (haircut ratio 1.00, surviving Sharpe +0.00). Residual
momentum's PSR is a respectable 0.936 but still under the 0.95 bar, and its MinTRL (17.5y)
exceeds the 15.0y of data we have — the sample is *too short* to call a Sharpe of 0.39
statistically real at this trial count. `significant=False`.

This is a sample-size / universe verdict, not a refutation of the literature. 27 names over
15 years simply cannot support a 0.39-Sharpe claim against a 10-trial haircut; the published
result is on a survivorship-free CRSP cross-section of thousands of names. On *this committed
baseline*, the honest answer is REJECT.

## Verdict

**REJECT (on the committed baseline).** Residual momentum is the *better* of the two books —
clearly higher Sharpe, lower drawdown, more idiosyncratic, much shorter MinTRL — and the
Blitz–Huij–Martens mechanism shows up exactly as predicted. But neither residual nor ordinary
momentum survives the honest battery here: the haircut zeroes both, residual's PSR (0.936) is
below 0.95, and its MinTRL (17.5y) exceeds the available 15.0y of data. The edge is *directionally
real and consistent with the theory* but *not statistically confirmable* on 27 names / 15 years.

**Honest takeaway:** residual momentum beats ordinary momentum and is the right construction —
but proving it needs a wider, survivorship-free universe (the committed 27-name panel is the
binding constraint, not the signal). Do not promote on this data.
