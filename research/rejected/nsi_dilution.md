# REJECTED — net share issuance (dilution) as a cross-sectional alpha on S&P 500 large caps

**Date:** 2026-07-20   **Ticket:** qs-tpx follow-up (stack = alpha, us.stock dollar-neutral L/S)
**Scripts:** `research/nsi_dilution_e2e.py`; factor `src/quant/alpha/net_share_issuance.py`
(tests `tests/alpha/test_net_share_issuance.py`).
**Verdict:** REJECT — correct sign, insignificant size. **Scope matters:** this tests the
anomaly precisely where the literature says it is weakest.

## Why we built it

The 逃顶 overlay work REJECTed the *market-level* issuance state
([top_attention_flow_overlay](top_attention_flow_overlay.md)), and the forensics said the
axis was expressed wrong in three ways: level instead of cross-section, tail instead of
median, and 21-day instead of multi-quarter. The documented effect (Daniel-Titman 2006,
Pontiff-Woodgate 2008) is **per firm and slow**: firms that expand their share count
underperform firms that shrink it. A repo-wide grep confirmed that factor did not exist here
in any form — only Ken French's aggregate `NI_HL` decile-spread *return series*, never a
per-name construction.

## What we built

- **Factor** `net_issuance_score(records, dates, window_days=252)` = `−Δlog(PIT shares
  outstanding)`, so a shrinking float scores high. Share counts are coalesced over four
  companyfacts concepts in priority order (`CommonStockSharesOutstanding` →
  diluted/basic weighted average → `CommonStockSharesIssued`), read through
  `fundamentals.pit.as_of_panel` whose death line is each fact's `filed_date`. Warmup is NaN,
  never 0.0 — a name with no measured change must stay out of the ranking rather than sit in
  the middle of it as a pseudo-non-issuer.
- **Data**: EDGAR companyfacts pulled per CIK for all 733 PIT S&P 500 members →
  `data/fundamentals_shares/` (350,226 facts). Coverage **586/733 names (80%)**, 1.57M
  date×name cells, median 347 names live per day.
- **Book**: dollar-neutral quintile long/short, stand down below 20 live names.

## Result

| exp_id | Sharpe | DSR prob | MaxDD | verdict | blocked by |
| --- | --- | --- | --- | --- | --- |
| nsi_dilution_h63 | +0.15 | 0.49 | −10.9% | REJECT | deflated_sharpe |
| nsi_dilution_h126 | +0.15 | 0.49 | −10.9% | REJECT | deflated_sharpe |
| nsi_mom_h63 (z(NSI)+z(12-1 mom)) | +0.09 | 0.30 | −27.7% | REJECT | deflated_sharpe |

Costs: `central` scenario, never relaxed. Graded `stack="alpha"` → cumulative deflated
Sharpe charged against the whole family through the ledger.

**Battery flaw, reported rather than hidden:** the h63 and h126 arms are the *same book*.
The score only moves when a filing lands, so weights change on 34% of days at 0.012 mean
daily turnover, and `holding=` feeds the embargo rather than a rebalance schedule. Two arms,
one experiment — the extra pre-registered trial makes the DSR gate stricter, not looser, so
the verdict is unaffected, but the battery should have been `(h63, annual-rebalance)` and a
genuinely different construction.

## Reading it honestly

- **The sign is right, the size is not.** +0.15 Sharpe is the direction the literature
  predicts (long buybacks, short dilution) and it survives costs without flipping — but it is
  nowhere near the deflated-Sharpe bar (0.49 vs 0.95 required), i.e. indistinguishable from
  the best of a random search.
- **This is the hardest possible venue for the effect.** S&P 500 constituents are the most
  analysed, most arbitraged, most buyback-saturated names in the market; the dilution anomaly
  is documented as concentrated in small caps and micro caps. A REJECT here **does not clear
  the axis** — it clears large caps.
- **Adding momentum made it worse** (+0.09, MaxDD −27.7%), so the two are not complements at
  this size; the composite mostly imported momentum's drawdown.

## What would actually test the hypothesis

The small-cap re-run — `quant.data.smallcap.smallcap_ohlcv_panels` on fornax, same factor,
same gate. That requires pulling companyfacts share concepts for the small-cap universe (the
per-CIK path here took ~15 min for 733 names; the bulk path needs two changes first:
share tags added to `CONCEPT_TAGS` and the `uom.startswith("USD")` filter relaxed, since
share facts carry `uom == "shares"` — `src/quant/data/fundamentals/bulk.py`). Until that runs,
the honest statement is: **not shown to work in large caps; untested where it is supposed to
live.**
