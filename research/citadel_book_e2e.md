# Citadel-style pod book on real data — end-to-end empirical proof

Script: `research/citadel_book_e2e.py` (`uv run python -m research.citadel_book_e2e`).
Runs the whole framework slice on the committed `market_data/` US equity baseline
(28 symbols, 2008-01-02 → 2022-12-30, **no network**), through the package front doors only.

## Pipeline exercised

three causal sleeves → `beta_hedge` (vs DIA) → `gate_book` (allocate inside) → `reconcile`

- Sleeves: low-vol (inverse-vol), momentum (12-1, long top half), reversal (5-day, long losers),
  each a causal daily return stream (weights formed through t-1 earn return t).
- Each is market-neutralized against DIA, then composed into a book by `allocate` (two-tier
  risk + dynamic Sharpe-keyed + de-correlated capital) inside `gate_book`.

## Result (honest)

| sleeve (hedged) | Sharpe | maxDD |
|---|---|---|
| low_vol | +0.85 | −6.8% |
| momentum | +0.52 | −21.6% |
| reversal | +0.83 | −10.4% |

**BOOK verdict: REJECT** — combined Sharpe +0.55, `div_ratio` 1.01.
- `deflated_sharpe` gate **FAIL**: P(real | 3 trials) = 0.87 < 0.95.
- `diversification` gate OK but borderline (`div_ratio` 1.01 — the three long-equity-idiosyncratic
  sleeves barely diversify each other).
- `reconcile` (live = book − 1bp/day): drift −0.025, Sharpe decay −1.30, corr 1.000 — the cost
  drag surfaces exactly as a level shift.

## Why this is the point

The framework runs end-to-end on real prices and returns a **disciplined REJECT**, not a
flattering headline: three individually-decent equity sleeves are too correlated to stack into
a robust book, and the blended Sharpe doesn't clear the multiple-testing-corrected bar. That is
the gates doing their job — the whole reason the project exists. A genuine multi-sleeve book
needs *uncorrelated* sleeves across asset classes (the FX/rates/commodity sleeves in
`research/multi_asset_book_e2e.py`), not three flavors of US equity idiosyncratic risk.
