# Citadel-style pod book on real data — end-to-end empirical proof

Script: `research/citadel_book_e2e.py` (`uv run python -m research.citadel_book_e2e`).
Runs the whole framework slice on the committed `market_data/` US equity baseline
(28 symbols, 2008-01-02 → 2022-12-30, **no network**), through the package front doors only.

## Pipeline exercised

causal sleeves → `beta_hedge` (vs DIA) → `gate_book` (allocate inside) → `reconcile`

- Equity sleeves: low-vol (inverse-vol), momentum (12-1, long top half), reversal (5-day, long
  losers), each a causal daily return stream (weights formed through t-1 earn return t).
- Cross-asset sleeve: gold trend (long GLD only while above its 200d MA) — near-zero equity beta.
- Each is market-neutralized against DIA, then composed into a book by `allocate` (two-tier
  risk + dynamic Sharpe-keyed + de-correlated capital) inside `gate_book`.

## The result — the breadth law, demonstrated

| sleeve (hedged) | Sharpe | maxDD |
|---|---|---|
| low_vol | +0.85 | −6.8% |
| momentum | +0.52 | −21.6% |
| reversal | +0.83 | −10.4% |
| gold_trend | +0.34 | −34.3% |

**Two books, one honest lesson:**

| book | `div_ratio` | book Sharpe | deflated-Sharpe | verdict |
|---|---|---|---|---|
| 3 equity sleeves only | 1.01 | +0.55 | P(real\|3)=0.87 | **REJECT** |
| + gold_trend (uncorrelated) | 1.10 | +0.70 | P(real\|3)=0.95 | **PASS** (borderline) |

The gold sleeve is individually the **weakest** of the four (Sharpe 0.34, a −34% drawdown),
yet *adding it flips the book from REJECT to PASS*. Diversification — not the best single
sleeve — is what makes the book real: an uncorrelated commodity-trend stream cuts the blended
volatility the three correlated long-equity sleeves could not. This is "diversification is the
product" (the breadth law `IR = IC·√Breadth`) measured on real data by the framework's own gates.

`reconcile` (live = book − 1bp/day): drift −0.025, Sharpe decay −1.67, corr 1.000 — the
unmodeled cost surfaces exactly as a level shift.

## Honesty caveats

The PASS is **borderline** — P(real | 3 trials) lands exactly at the 0.95 bar, and `n_trials=3`
is a generous (low) trial count; honestly accounting for every sleeve combination explored would
raise the bar and could flip it back. The point of this script is not "here is a deployable
strategy" — it is that the framework runs end-to-end on real prices and gives a *disciplined,
multiple-testing-corrected verdict* that moves the right way when genuine diversification is
added. A truly deployable book would push further across asset classes (the FX/rates/commodity
sleeves in `research/multi_asset_book_e2e.py`).
