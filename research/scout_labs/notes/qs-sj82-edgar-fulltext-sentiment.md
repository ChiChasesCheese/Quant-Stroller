# qs-sj82 · 10-K risk-factor sentiment (full text vs Item 1A) — design note

**P2. DATA-BLOCKED. Not implemented — deliberately.**

## The claim

Sentiment extracted from 10-K prose predicts volatility better than it predicts returns, and
the **Item 1A "Risk Factors"** section carries more of that signal than the full document.
Aggregate to sector / portfolio / firm level and train against both return and volatility
labels. Cross-modal and genuinely orthogonal to price-volume — the repo has structured EDGAR
(the `edgar_bulk_sue_pead` family, SUE/PEAD) but **no text axis at all**.

## Why no code

Everything interesting here is in the *pipeline*, not the model: locating Item 1A reliably
across 20 years of drifting HTML conventions, de-duplicating boilerplate that is copied
verbatim year to year, and aligning the filing date to a tradable moment. A sentiment scorer
written without a corpus is a `dict` lookup; the corpus construction is the work, and it
cannot be prototyped without the corpus.

## Data contract

| Field | Requirement |
| --- | --- |
| **Axis** | 10-K / 10-Q full text, plus a section index locating Item 1A |
| **Vendor** | **SEC EDGAR is free.** Full-text search API (`efts.sec.gov`), daily index files, and bulk company facts. Fair-access limit ~10 req/s with a declared `User-Agent`. **This is the cheapest new axis in the whole batch** |
| **Volume** | ~7 000 10-K filings/year; 2006-2024 ≈ 130 000 documents, order **50-150 GB** raw HTML, ~10 GB as extracted text. Fits on fornax comfortably |
| **PIT — the hard part** | Two dates, and they are not the same: the **filing date** (when the document became public, the only tradable moment) and the **period-of-report date**. Aligning sentiment to the period end instead of the filing date look-aheads by 30-90 days and would manufacture the entire result. Amendments (10-K/A) must be treated as *new* documents on *their* filing date, never as a correction backdated onto the original |
| **PIT — universe** | the cross-section must use PIT membership (`sp500_close_panel` / `ohlcv_panels("us.stock")`). Companies that stopped filing are exactly the interesting tail; a today's-filers universe is survivorship bias in its purest form |
| **Section extraction** | Item 1A boundaries move: pre-2005 filings have no Item 1A at all (it became mandatory for fiscal years ending after 1 Dec 2005), and the "Item 1B" / "Item 2" terminator varies. Extraction accuracy must be *measured* on a hand-labelled sample, not assumed |
| **Boilerplate** | year-over-year risk-factor text is heavily copy-pasted. The signal, if any, is in the **change**. A raw-level sentiment score will mostly measure firm identity and industry, so a firm fixed effect (or a year-over-year diff) is mandatory, not an enhancement |
| **Lexicon** | Loughran-McDonald finance sentiment word lists — free for academic use, and the correct baseline. A transformer arm needs GPU (fornax has 4 cards) but must be benchmarked *against* LM, not instead of it |
| **Reachable from here?** | **No** — not for lack of network (EDGAR is public and keyless) but because a 100 GB archive belongs in the fornax raw zone under ADR-0006, not in a research container |

## What would have to be built

1. `raw/edgar_fulltext/` archive endpoint — one file per accession number, immutable.
2. A section extractor with a **measured** accuracy receipt on a hand-labelled sample.
3. A `DataProvider` supplying a `filing_text` requirement key — a new data axis.

## Pre-registered decision rule

* **Family:** `edgar_risk_factor_sentiment`. Distinct from `edgar_bulk_sue_pead` (structured
  SUE/PEAD) — different mechanism, so a separate family is correct, not a name split.
* **Honest `n_trials`:** `{full text, Item 1A} x {LM lexicon, transformer} x {firm level,
  sector level} x {return label, volatility label}` = **16**, charged in full.
* **Primary criterion — volatility, not returns.** The paper's own claim is that the signal is
  stronger for volatility. Test it there first: out-of-sample R² of next-quarter realised
  volatility against a GARCH-style baseline that has no text. Text must add >= 2 percentage
  points of OOS R² over the no-text baseline to be worth an axis.
* **Secondary:** the return arm is judged by the ordinary alpha gates at the full `n_trials`
  of 16. **A PASS on returns while the volatility arm fails is to be treated with
  suspicion**, not celebrated — it is the opposite of what the mechanism predicts, and the
  most likely explanation is a PIT leak in the filing-date alignment.
* **Mandatory data receipt before any result is reported:** extraction accuracy on the
  hand-labelled sample, and a histogram of `filing_date - period_end` showing no negative
  values.
* **REJECT** if text adds nothing over the no-text volatility baseline. That is a full
  deliverable: it closes the most expensive unbuilt axis in this batch.
