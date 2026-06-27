# Rejected: Residual (idiosyncratic) momentum on the PIT S&P 500 — Blitz-Huij-Martens

**Verdict: REJECT.** Re-run of residual momentum on the survivorship-free,
point-in-time S&P 500 panel (the test the first run could not do). The de-biased,
breadth-rich universe did **not** rescue the strategy: the beta-neutral residual
long-short spread has **no edge** (full Sharpe −0.11, worst fold −1.06, 3/5 folds
positive, 27/27 neighbouring configs ≤ +0.05), and the long-only tilt is **closet
beta** (corr 0.53 to the equal-weight market, 0.44 to `cs_momentum`, MaxDD −61%,
2008 GFC Sharpe −0.62). Supersedes the survivorship-biased reject on branch
`agent/strategy-2026-06-26-residual-momentum`.

This is the decisive verdict for residual momentum in this repo. The earlier note
said "data-gated, not mechanism-dead — the edge needs cross-sectional breadth
(74 mega-cap survivors lack dispersion)." We gave it the breadth (664 names/run,
~389 live members/day, delistings included). The edge still is not there.

## What was tested

- **Signal** (`src/quant/strategy/residual_momentum.py`): for each stock, a rolling
  252-day market-model regression `r_i = α + β·r_m + ε`; the **market proxy is the
  panel's own cross-sectional equal-weight return** (self-contained, automatically
  point-in-time). Residual-momentum score = IR of the residual over the 12-1 month
  formation window: `mean(ε[t-252 … t-21]) / std(ε[t-252 … t-21])`, standardized and
  ranked cross-sectionally. Strictly causal (rolling moments + a 21-day skip + the
  engine's 1-bar shift; truncation-invariance test in `tests/test_residual_momentum.py`).
- **Long-only top-20% tilt** on `PortfolioEngine` (cash-shared, US 5 bps, monthly
  rebalance). **Long-short top-minus-bottom-20% residual spread** (the cleaner
  beta-neutral academic object) in `research/residual_momentum_pit.py`.
- **Data**: prebuilt PIT panel `data/pit/close.parquet` (5637 bars × 733 tickers,
  2004-01 → 2026-05), NaN-masked to index membership; `missing.txt` = 253 purged
  bankruptcies → panel covers **~80%** of true historical membership (disclosed).
  Names exiting the index are liquidated by the mask (NaN after exit, at last price).

## Data quality (receipt)

`audit_universe` on the basket — the **survivorship WARN is now ABSENT**, replaced
by an OK confirming the de-biasing worked:

```json
[
  {"name": "universe_size", "severity": "ok", "message": "664 symbols"},
  {"name": "survivorship",  "severity": "ok", "message": "147 series terminate early (delistings present)"}
]
```

147 names terminate >1y before the panel end (delistings present) — exactly what a
survivorship-free universe should show, vs the WARN ("no series ends early → likely
excludes delisted names") on the 74-name survivor run.

**Data hygiene caveat (important).** The free PIT panel carries unadjusted-data
glitches on ~645 name-days (e.g. `TIE` +721229%/day, `CFC` +449900%/day,
`CBE` +104780%/day — split/denominator artifacts, not real S&P 500 moves). Left
raw they manufacture a *fake* +0.67 Sharpe in the long-short spread purely from
"shorting" names that show a spurious +7000x spike then a −99.99% reversal. We flag
every name-day with |daily return| > 50% (the `audit_bars` bad-tick threshold),
carry the last good price forward, and additionally clip per-name daily returns at
±50% when forming realized PnL. **After cleaning the LS edge vanishes (+0.67 → −0.11)
— the apparent edge was entirely a dirty-data artifact.** Per-symbol audit: 409 OK /
196 WARN / 59 FAIL across 664 names (FAILs are short-membership / thin-history names,
naturally down-weighted by the `min_history=300` eligibility gate; they do not drive
the result). A residual ~219 name-days >50% are genuine large single-day moves
(2008 financials, biotech events) and the carry-forward leaves a handful of unadjusted
**split** level-shifts in the price path — which is why the long-only PortfolioEngine
CAGR/ann-return prints are inflated and untrustworthy; the **returns-clipped long-short
spread is the trustworthy object** and is what the verdict rests on.

## Results (PIT basket, US 5 bps, 2004-2026)

### Long-short residual spread (beta-neutral — the real idiosyncratic alpha)

| metric | value |
|---|---|
| full-sample Sharpe | **−0.11** (ann −1.5%) |
| 70/30 | IS −0.28 / OOS +0.18 |
| 5-fold Sharpe | [−1.06, 0.36, 0.03, −0.15, 0.51] → **worst −1.06, mean −0.06, 3/5 positive** |
| 2008 GFC | Sharpe **−1.87** (ann −41%) |
| 2020 COVID | −0.52 |
| 2022 hikes | +0.86 (the one regime it works) |
| 27-config neighbour sweep | LS_full ∈ [−0.20, **+0.05**], mean −0.08, worst-fold min −1.17 |

The spread is flat-to-negative everywhere and **catastrophic in the 2008 crash**
(−1.87) — the opposite of the "crash-resistant" claim. The single regime it earns in
is the 2022 rate-hike bear (+0.86), not enough to carry it.

### Long-only top-20% tilt (closet beta)

| metric | value |
|---|---|
| full Sharpe | 0.61 (CAGR/ann-ret inflated by residual split glitches — see caveat) |
| 70/30 OOS Sharpe | 0.63 (< 1.0) |
| MaxDD | **−61%** (> 30% ceiling) |
| 2008 GFC | Sharpe **−0.62** |
| corr to equal-weight market | **0.53** |
| corr to `cs_momentum` | **0.44** |

## Correlation — the headline diversification claim

The whole point of residual momentum is to be the *lower-correlation, more stable,
crash-resistant cousin* of plain price momentum. On the clean PIT universe:

- **residual LS vs plain 12-1 price-momentum LS: corr 0.54** — yes, it is the
  lower-correlation cousin (β-neutralization does decorrelate it).
- BUT **plain price-mom LS Sharpe −0.12 ≈ residual LS Sharpe −0.11** — both cousins
  are empty. Decorrelating an anomaly from a zero-edge sibling buys nothing.
- **resid_mom_LO corr 0.53 to the equal-weight market, 0.44 to `cs_momentum`** — the
  long-only book is mostly market + plain momentum beta, not idiosyncratic alpha.

## Why it fails acceptance (I)+(II)

- **(I).1 independent alpha** — needs basket 5-fold OOS Sharpe ≥ 1.0, worst fold ≥ 0,
  MaxDD ≤ 30%. LS Sharpe −0.11 (worst fold −1.06); LO OOS 0.63 (< 1.0) with MaxDD −61%.
  **Fails.**
- **(I).2 true diversifier** — needs standalone OOS Sharpe ≥ 0.5 **and** corr < 0.4.
  LS standalone Sharpe is negative (the explicitly-excluded "low-corr + Sharpe≈0" case,
  and here even worse than 0); LO corr 0.53 > 0.4. **Fails.**
- **(II) gates** — 2× cost survives trivially (no edge to kill), but the "crash-resistant"
  sales pitch is falsified (2008 LS −1.87, LO −0.62), worst fold is catastrophic
  (−1.06), and there is no standalone edge to gate. **Fails.**

## Did the de-biased universe change the verdict vs the survivor run?

**Quantitatively yes, conclusion no.** On the 74 mega-cap survivors the LS printed a
meaningless +0.03 and the LO a bull-market 0.68 (corr 0.88 to SPY). On the 664-name
PIT universe the *properly measured* LS is −0.11 (and the dirty-data version was a
seductive but fake +0.67), the LO is still closet beta (corr 0.53 market / 0.44
cs_momentum). Cross-sectional breadth — the one thing the prior note said was missing
— did not produce dispersion the residual ranker could monetize. The momentum premium
that does exist in this universe is captured better and more cheaply by plain
`cs_momentum` (already in the book); residualizing it removes the (here non-toxic)
beta component and leaves nothing.

## When would this be worth revisiting

- A **split/dividend-adjusted** PIT panel (the current free Yahoo panel has unadjusted
  glitches and 20% purged names). A clean adjusted feed (Polygon/Sharadar/CRSP) would
  remove the data-hygiene caveat and let the long-only book be measured without the
  inflated-CAGR artifact — but the *clean* LS spread is already −0.11, so a cleaner
  feed is unlikely to flip the sign.
- **Industry-neutralization** (Blitz residualizes on market *and* industry factors).
  We only stripped the equal-weight market. Adding a sector residualization is the one
  untested lever; mechanism is plausible but the bar after this result is high.
- Until then: residual momentum is **explored and rejected** on both the survivor and
  the survivorship-free S&P 500. Do not re-run without one of the two changes above.
