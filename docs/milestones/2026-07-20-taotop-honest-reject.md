# The top-escape line, end to end: from a Xiaohongshu meme to an honest REJECT — 2026-07-20

> In one day: a Xiaohongshu post → a research spec → 3 live-validated data pipelines → an evaluation
> bench → **REJECT in all four markets**. Along the way, six architecture TODO items were closed out
> (#368–#373), and the data gate on the default read path learned to tell a real crash from a fake step
> (#402). **Strategy-side ACCEPT count: 0. The deliverable is falsification, not narrative.**

---

## 0. In one sentence

"Next time I will definitely escape the top!!!!" — this meme was run through the full honest pipeline,
and the answer is: **you can't**. Attention/flow-type top signals (KOL follower counts, social-media
sentiment, search heat, IPO supply drain, good-news dulling) were all wiped out under full costs +
pre-declared naive baselines; the boring vol-target cut 18.1% of drawdown instead.
A system that can turn a viral post into a ledgered REJECT in one day is worth more than a system that
reports a high Sharpe.

---

## 1. The top-escape research line (qs-tpx family)

### 1.1 From meme to spec (#364)

The 5 "bull-market top signals" from Xiaohongshu `@bitpanda88` were written up as
`docs/superpowers/specs/2026-07-19-bull-top-detection-overlay-design.md`:

- **Honest framing**: not "do these 5 print money?" but "as a de-risk overlay on the committed book, can
  they cut drawdown in 2000/2008/2020/2022 and beat MA200 / DrawdownGuard / vol-target, at full cost,
  without cherry-picking a single top?"
- **Pre-declared GUARD**: the issuance state must beat the "market near-high" baseline (IPOs cluster
  because the market is high); the aggregate sentiment state must beat advance-decline breadth
  (single-name sentiment qs-byn is already REJECTed).
- **Data honesty ledger**: of the 5, only #5 (news) / #4 (EDGAR) can be honestly backtested today; #3 is
  revisable and needs as-of snapshots; #1/#2 have no PIT history and are forward-only, **never
  backfilled**.

### 1.2 Data pipelines (#364, live-validated the same day)

| Signal | Family | Live smoke |
| --- | --- | --- |
| #4 IPO supply | `quant.data.issuance` (new; `filing_date < t` PIT deadline) | EDGAR `form.idx` → 715 filings in 2024Q1 |
| #3 Search heat | `quant.data.trends` (new; **as-of snapshot store**, `read_as_of ≤ t`) | Google Trends → 182 rows |
| #5 News sentiment | `quant.data.sentiment` (existing path, validated) | EODHD `/api/sentiments` → 91 aggregates → PIT panel |

Blocked sources (Baidu/WeChat index, X/Reddit, Xiaohongshu/Douyin) → data tickets `qs-ds1..3`,
forward-only scout.

### 1.3 Verdicts (the #399 session ran it through, tickets closed)

| State | Market/sample | Verdict | Key numbers |
| --- | --- | --- | --- |
| TopOverlay evaluation bench (qs-tp0) | oracle look-ahead step-state | **bench works** | ΔSharpe +0.31 / ΔMaxDD +16.0% |
| News-elasticity aggregate (qs-tp1) | US 501 names | **REJECT** | ΔSharpe −0.12, lost to %>MA200 breadth (+11.4%) |
| EDGAR issuance intensity (qs-tp2) | US, 103k filings 1994→ | **REJECT** | ΔMaxDD +0.0%; `guard_nearhigh` is better, confirming the pre-declared confound |
| crypto funding saturation | 28 perps | **REJECT** | ΔMaxDD +1.4% |
| CN listing wave | 4164 listings (fornax) | **REJECT** | ΔMaxDD **−2.6%** (worse) |
| Search saturation (qs-tp3) | Trends | **DATA-BLOCKED** | as-of snapshot depth 0 days, backfill refused → forward paper-track |
| Control | vol-target baseline | (same REJECT) | but ΔMaxDD **+18.1%**: the boring baseline is what cuts drawdown |

Two data-honesty entries were recorded: the Trends look-ahead diagnosis goes only into an **isolated
scratch ledger** and never into `research/ledger`; CN jqdata per-code parquet files carry NaN padding
before listing, and the "first row = 2005-01-04" trap is recorded (the first non-NaN close is the
listing date). qs-tp4 (forward attention) / qs-tp5 (composite) are in flight; with <2 surviving states,
per the spec **no composite is built, and that conclusion is itself the finding**.

---

## 2. Architecture TODO close-out (all six landed)

Six items from the retired `citadel-framework-todo` checkbox page, implemented the same day per the
completion spec (`2026-07-19-architecture-todo-completion-design.md`; strict acceptance = reproduce
published numbers + degrade exactly to the already-delivered special case):

| Ticket | Method | PR |
| --- | --- | --- |
| qs-lcp | Roll (1984) effective spread | #368 |
| qs-2al | Cross-config CPCV→PBO (path count `C(N,k)·k/N`) | #370 |
| qs-tnc | Gârleanu-Pedersen multi-asset matrix aim (scipy DARE Riccati) | #371 |
| qs-s9g | mean-CVaR LP (Rockafellar-Uryasev, pure scipy) | #369 |
| qs-2xm | Factor-exposure budget cap `\|B'w\| ≤ c` (exact projection + construct hook) | #372 |
| qs-l5z | Turnover-constrained MV (QP, buy/sell legs split; `max_turnover=None` degrades exactly to POCS) | #373 |

The §0.1 solver decision landed as option B: the **`[opt]` extra (cvxpy≥1.5) is lazy-loaded**, QP tests
skip when the extra is absent (same contract as `[nautilus]`), and the POCS/projection default path adds
zero new dependencies. A discipline lesson was recorded too: this session had in parallel produced
duplicate implementations of l5z/2xm, discarded under the **no double implementation** rule with the
main version prevailing. With many agents in parallel, "check main before starting" is not enough;
**check again before pushing.**

---

## 3. Data gate hardening (#402)

`panel_phantom_move` (the hard gate on the default read path) used to FAIL on any |daily return| ≥ 50%.
A survivorship-bias-free panel necessarily contains real crashes, and the gate could not tell SIVB (real)
from an NBL unadjusted stock split (fake). qs-1i0 direction (2) landed:

- **Volume cross-check**: same-day volume ≥3× (configurable) the 60-day median → `panel_real_jump` WARN
  and the row stays in the panel; ordinary volume / NaN that day / a panel with no volume → keep the
  conservative FAIL.
- **Live calibration**: SIVB's real crash on 2023-03-09 was **47.2×** the median volume vs **1.5×** on
  AAPL's split day in the raw print; 3× sits squarely between the two classes.
- **Caught a real bug on the way**: an integer-price 2:1 split is exactly −50.000% (NBL 34.50→17.25), so
  a strict `>` threshold would let it through entirely; changed to `>=`.

Direction (1) (fix the 8 names in the fornax raw archive) stays in qs-1i0.

---

## 4. Other merges the same day (other sessions)

Docs: engineer onboarding rewrite + TODO→beads (#355, onboarding path numbered 0–13), research-area
overhaul (#376), dynamic scoreboard reading the ledger directly (#395). Research: scout's three
candidates all REJECT through the new gate chain (qs-jms, #375), a beta-neutral retest corrected the
verdict reasoning (qs-5cu, #401).

---

## 5. Open items (honest list)

- `qs-tp4` (KOL/social forward-attention paper-track) and `qs-tp5` (composite) are in flight (#399
  session).
- Trends forward snapshots need **`scripts/trends_archive.py` run periodically** (on a host with
  persistent disk, e.g. a fornax cron); snapshot depth starts at 0 days.
- qs-1i0 direction (1): archive-side fix/blacklist for the 8 names with adjustment defects (fornax).
- `[opt]` follow-ups: a second Michaud resampling path; folding the `qs-2xm` budget box into the joint QP
  solve.

---

## 6. Second round: failure forensics and factorization (#399 continued)

§1–§5 of this page record the **first round** (REJECT in four markets). The same PR then did failure
forensics and turned the supply axis into a factor; the updated conclusions follow (full text in
`research/top_detection_milestone.md` and `research/rejected/`):

- **Three independent causes of death** (forensics bench `research/top_state_diagnosis.py`): issuance
  state lift **0.96** (trigger days are unrelated to the book's most painful decile, so a tool that only
  cuts exposure mathematically cannot reduce drawdown); news-elasticity lift **0.04**, with a median of
  **+84 trading days** after the peak before triggering (a bear-market-synchronous indicator, by
  construction); crypto funding has the **opposite sign** (hot funding → forward 63d +18.5% vs +6.3%, i.e.
  trend confirmation).
- **Scoring-basis correction**: the test folds of `purged_embargo_split` cover only the second half, so
  the US OOS is actually **2015→2026** and **the 2008 GFC was never scored** (the real reason
  `gfc_2008` in the stress table is always n/a). After moving the window to 2004–2012, the issuance state
  gets ΔMaxDD **+3.8%** but MA200 gets **+21.4%**, same ranking; every method in that sub-window hits
  the truncation gate, so it is diagnostic only.
- **Key mechanism**: the supply axis ranks the **tail**, not the mean: the hottest bucket's forward 126d
  return has a 5% quantile of **−34.94%** (middle buckets −2.92%), with the median unchanged. Linear
  de-risking = using the median to buy insurance that pays out only in the tail, which loses
  structurally on Sharpe.
- **Factorization**: from this, the repo's first per-stock net-issuance factor
  [`net_share_issuance`](../ideas/net-share-issuance.md) was built; on the S&P500 Sharpe **+0.15** / DSR
  0.49 → REJECT (right direction, magnitude not significant; large caps are exactly the weakest venue for
  this anomaly, with a small-cap retest ticket `qs-y7y`).
- Idea explainer pages: [top escape](../ideas/bull-top-detection.md) /
  [net issuance](../ideas/net-share-issuance.md).
