# 逃顶 — attention/flow bull-top detection as a de-risk overlay

_2026-07-19. Status: PROPOSED. Parent ticket `qs-tpx`; phase tickets `qs-tp0`..`qs-tp5`.
Handoff target: **frontier** for the two data-contract phases (⚑ `qs-tp2`/`qs-tp3`), **weak model**
(Cursor Auto/Composer) safe for the harness (`qs-tp0`) and the on-hand-data signal (`qs-tp1`)._

## Why

Source idea: a Xiaohongshu post by `@bitpanda88`（美股混学家）,「收集了一些牛市见顶信号备用（非
技术面，非基本面）」— a checklist of five **non-technical, non-fundamental** bull-market-top
signals. In this repo's language they are all one family: **attention / flow / supply
saturation** gauges that try to time the top of a bull run (逃顶). The five:

1. **头部 KOL 粉丝增长停滞** — a star influencer's follower count plateauing (Serenity ≈900k
   stall; 0xWizard bear-floor 11w→22w) as a proxy for retail attention topping out.
2. **社媒情绪见顶** — Reddit/X/小红书/抖音 euphoria: new retail screenshotting P&L, topic drifting
   spot→2× leverage.
3. **板块热度词搜索量下降** — Google Trends / 百度指数 / 微信指数 on *concept* keywords (HBM, 存储,
   光互联) rolling over = attention saturated, marginal buyer thinning.
4. **超级 IPO 排队吸血** — a cluster of high-attention IPOs at the highs (spcx, skhy, Anthropic)
   draining the last retail liquidity into new narratives (cf. 2000 dotcom, Trump-coin).
5. **边缘标的利好频出但不涨** — the market stops responding to good news: fringe names first, then
   contagion up the quality ladder until even the strongest (存储) fall regardless of news = no
   buyers left.

The author is honest about the flaw set — **noisy, lagging, false-positive-heavy** — and proposes
using them only as a sentiment overlay *on top of* a technical base, not as standalone alpha.

**That honesty is exactly this repo's prior.** We have already run the adjacent tests and they
constrain the design:

- **Naive market-timing has REJECTed here.** `research/high52w_timing_e2e.py`: 52-week-high
  single-asset timing must *beat MA200* to earn its keep. `research/macro_regime_overlay_e2e.py`:
  the macro state is a *cross-market volatility* law, **not** an equity-return timing signal — a
  de-risk overlay may cut drawdown but naive vol-timing (BACKLOG #28/#45) failed 2008/2020/2022.
- **Single-name sentiment timing is a known REJECT.** `research/crossmodal_sentiment_e2e.py`
  (qs-byn): four honest AlphaDefs on the archived EODHD news-sentiment axis — all four REJECT;
  the standing verdict is "sentiment belongs in the cross-section as a weak diversifier," not as a
  single-name timer.
- **Risk overlays are measured against a naive baseline, in the stress windows.**
  `research/drawdown_guard_e2e.py` frames the pattern: a guard caps max drawdown at the cost of
  some recovery — *a risk-management overlay, not an alpha source*.

So the honest thesis is **not** "these five signals print money." It is: **treated as a de-risk
overlay on a committed book, does an attention/flow top-state cut drawdown in the historical tops
(2000/2008/2020/2022) net of full costs, *and beat the naive baselines* (MA200 filter,
`DrawdownGuard`, vol-target) without cherry-picking the one top it happened to call?** For several
of the five, the expected — and acceptable — answer is **REJECT**, and REJECT is the deliverable.

## Non-negotiables

- **Dual gate.** A signal is `confirmed` only if it passes **research** (`run_experiment` in the
  VectorEngine: purged-CV / deflated-Sharpe / PBO, honest `n_trials`, no cherry-picked window or
  ticker) **and** **execution** (`quant.experiment.book_e2e` / `BookNautilusEngine`). Anything
  short of both is a candidate, not a result.
- **PIT / no look-ahead, enforced per axis.** Every risk-state is emitted *contemporaneous*; the
  engine applies the one-bar lag. Cross-sectional breadth uses PIT constituents
  (`SP500Universe` / `ohlcv_panels("us.stock")`), never today's name list on history. Search
  indices and IPO calendars are **revisable** — they must be snapshotted *as-of* and read back
  as-of; using today's normalized Trends series on 2018 is look-ahead and is forbidden.
- **Costs & constraints never relaxed.** Full `cost_profile`, stamp duty / commission, A-share lot
  size (100). Capacity (F4) is an upper-bound report, not a kill gate.
- **Data honesty over coverage.** A signal with no PIT-clean history is **not** silently
  backfilled. It is either (a) sourced through a real provider with an as-of snapshot store, or
  (b) declared forward-collection-only and run as a paper-track — never faked into a backtest.
  `resolve_bundle` already fails loud on a missing requirement (`providers.py:556`); we keep that
  contract.
- **Beat-the-naive-baseline clause.** Each timing state must beat a pre-declared cheap baseline
  (MA200 / advance-decline breadth / `DrawdownGuard` / vol-target) or it is just that baseline
  wearing a costume — REJECT.
- **No cherry-picked crash.** A signal is judged over *all* tops in-sample, decomposed per stress
  window, not by the single episode it called.

## Existing seams we reuse (no parallel API)

| Need | Existing seam | Note |
| --- | --- | --- |
| Risk-state → book | `construct=` overlay hook; `src/quant/macro/overlay.py` (`MacroRegimeOverlay`), `DrawdownGuard` | Overlays compose with the signal; the truncation gate validates causality for free. |
| New data axis | `DataProvider` protocol + `resolve_bundle` (`src/quant/alpha/providers.py`) | New axis = new `*Provider` declaring its requirement key; fail-loud on missing. |
| News/attention axis (on hand) | `SentimentProvider` (`providers.py:398`), archived EODHD news axis (qs-byn) | Signal #5 / #2 aggregate breadth read from here. |
| EDGAR filings infra | `research/edgar_bulk_pead.py`, `research/insider_form4_e2e.py` | Issuance/IPO axis (#4) mirrors this ingestion. |
| Honest gate | `quant.experiment.run_experiment`, `book_e2e` | Dual gate; `n_trials` honest; REJECT reported. |
| Committed test book | 12-1 cross-sectional momentum (long-only top-quartile); `research/multistrat5_book_e2e.py` | The book the overlay de-risks — same one `macro_regime_overlay_e2e` uses. |

## Data pipelines built (2026-07-19)

Before the signal phases, the data connections were built and **live-verified from the cloud
session** (production reader + `DataProvider` + data-contract + archiver script + hermetic
tests, tests-as-spec). Three of the five sources connect today; the rest are data-blocked and
ticketed.

| Signal | Family | Provider (key) | Contract | Archiver | Live smoke |
| --- | --- | --- | --- | --- | --- |
| #5 | `quant.data.sentiment` (pre-existing) + `raw_sentiments` | `SentimentProvider` (`sentiment`) | `us_insider`-adjacent; EODHD t3 | `scripts/eodhd_archive.py` | ✅ EODHD `/api/sentiments` → 91 aggregates → PIT panels |
| #4 | `quant.data.issuance` (new) | `IssuanceProvider` (`issuance`) | `config/data_contracts/us_issuance.yaml` | `scripts/issuance_archive.py` | ✅ EDGAR form.idx → 715 filings 2024Q1 |
| #3 | `quant.data.trends` (new) | `SearchTrendProvider` (`search_trend`) | `config/data_contracts/us_search_trends.yaml` | `scripts/trends_archive.py` | ✅ Google Trends → 182 rows (HBM + market) |

New families mirror `quant.data.insider` (base/source/store/pit + pure parse fn + PIT death
line). The **issuance** axis anchors on `filing_date` (EDGAR dissemination date; `filing_date < t`).
The **trends** axis carries an `as_of` on every record because Google re-normalizes each pull —
`TrendStore.read_as_of` serves only `as_of <= t`, so today's re-normalized series can never be
read on history. Both are market-level gauges broadcast across the universe (same shape as
`MacroProvider`). Off-fornax the `RawSource` still raises; these public sources (EDGAR keyless
+ UA, Trends via pytrends, EODHD via key) are reachable directly and archive to gitignored
`data/{issuance,trends}/`. Blocked sources (百度/微信指数, X, Reddit, 小红书/抖音) are ticketed
below (`qs-ds1..ds3`) — never backfilled.

## Architecture

A single **`TopState`** contract: each signal phase produces a `(dates,)` risk scalar in `[0,1]`
(0 = risk-on, 1 = top / stand-down), emitted contemporaneous. A thin **`TopOverlay`** turns any
`TopState` into a `construct=` hook that scales the committed book down as the state rises — the
exact shape of `MacroRegimeOverlay`. The harness (`qs-tp0`) runs `book × {raw, overlay(state)}`
over the stress windows and applies the beat-the-baseline gate. New data axes plug in through the
`DataProvider` seam; nothing above the provider/overlay layer changes.

```
signal phase → TopState (dates,)[0,1]  →  TopOverlay(construct=)  →  committed book
                    ↑ DataProvider (SentimentProvider / IssuanceProvider / SearchTrendProvider)
                                                                   →  run_experiment + book_e2e
```

## Phases (each = one ticket)

### qs-tp0 — harness: `TopOverlay` evaluation rig · weak-safe · keystone

**Goal.** A reusable rig that takes the committed 12-1 momentum book and a pluggable `TopState`,
runs raw vs overlay at ≥2 de-risk strengths, decomposes over 2000/2008/2020/2022 + full-sample vs
buy-and-hold, and reports max-drawdown / Sharpe / Calmar **against the naive baselines** (MA200,
`DrawdownGuard`, vol-target). No new data — a synthetic/known state is enough to prove the rig.
**Files:** `src/quant/strategy/top_overlay.py` (new, mirror `macro/overlay.py`);
`research/top_overlay_e2e.py` (new, mirror `macro_regime_overlay_e2e.py`).
**Test (write first — mirror `tests/` peer for overlays):** overlay with `state≡0` reproduces the
raw book bit-for-bit; `state≡1` flattens the book; a step-state cuts the 2008/2022 drawdown; the
one-bar lag is applied (no look-ahead).
**Accept:** `uv run pytest tests/strategy/test_top_overlay.py -q && uv run ruff check src/quant/strategy/top_overlay.py && uv run mypy src/quant/strategy/top_overlay.py`; the e2e prints the raw-vs-overlay-vs-baseline table.
**Forbidden:** any real data axis (that is qs-tp1..tp4); touching the gates.

### qs-tp1 — breadth / news-elasticity top-state (signal #5) · weak-safe · data on hand

**Goal.** Encode "market stops responding to good news" as an aggregate cross-sectional state:
the decay of the news→forward-return elasticity plus a strong/weak rotation term (fringe names
lose their news-response first), read from the on-hand EODHD news axis (`SentimentProvider`) and
PIT price breadth. Plug into `qs-tp0`.
**Pre-declared GUARD.** Single-name sentiment timing is REJECTed (qs-byn). This must be an
*aggregate* breadth state that **beats a plain advance-decline / % -above-MA200 breadth baseline**,
or it is breadth in a costume → REJECT.
**Files:** `src/quant/alpha/top_states/news_elasticity.py` (new); `research/top_news_elasticity_e2e.py` (new).
**Data reality:** clean — the EODHD news-sentiment axis is already archived and PIT (filed dates).
**Accept:** e2e runs the state through `qs-tp0` + `run_experiment` (honest `n_trials`), prints the
verdict vs the breadth baseline. **REJECT is an acceptable, honest outcome.**

### qs-tp2 — issuance / IPO-supply top-state (signal #4) · ⚑ frontier · mostly PIT-clean

**Goal.** A late-cycle liquidity-drain gauge = intensity of new equity supply (S-1 / 424B / IPO
count & proceeds) relative to trailing market cap. Cluster of high-attention issuance at the highs
→ state rises. New `IssuanceProvider` on EDGAR filings, mirroring `edgar_bulk_pead` ingestion; PIT
key = filing/effective date.
**Pre-declared GUARD.** Must beat a "market at N-month high" baseline — issuance clusters *because*
the market is high, so the state must add over plain distance-from-high.
**Files:** `src/quant/alpha/providers.py` (+`IssuanceProvider`, declare requirement key);
`src/quant/data/raw/raw_issuance.py` (new reader, mirror a peer raw reader);
`src/quant/alpha/top_states/issuance_supply.py`; `research/top_issuance_supply_e2e.py`.
**⚑ Why frontier:** new provider + a new raw axis + PIT contract on filings — touches the data
plane, read the adapter's test before extending (tests-as-spec).
**Accept:** reader/provider hermetic tests green (no network — fixture filings); e2e through
`qs-tp0` + `run_experiment`; REJECT reported honestly.

### qs-tp3 — search-attention saturation top-state (signal #3) · ⚑ frontier · data-provisioning first

**Goal.** Concept-keyword search interest (Google Trends / 百度 / 微信指数) rolling over = attention
saturated. Two sub-parts, sequenced:
- **qs-tp3a** — `SearchTrendProvider` + an **as-of snapshot store**. Trends series are *revisable
  and re-normalized*; the store snapshots each pull as-of and reads back as-of. Using today's
  normalized series on history is look-ahead and is **forbidden**.
- **qs-tp3b** — saturation state (rate-of-change / breakdown of concept-word interest, excluding
  event spikes) → `qs-tp0`.
**⚑ Why frontier:** external revisable data + a new PIT snapshot contract.
**Data reality:** limited clean history → expect a short backtest **plus** a forward paper-track;
say so in the report, do not overclaim depth.
**Accept:** snapshot store round-trips as-of (hermetic); state runs through `qs-tp0`; honest
depth-limited verdict.

### qs-tp4 — retail-attention breadth top-state (signals #1 + #2) · forward-collection only

**Goal.** KOL follower-growth (#1) and social euphoria (#2) are one mechanism: retail attention
saturating. **The blocker is data honesty:** there is **no PIT-clean history** of follower counts
or market-level social breadth — the scout infra can capture this *forward only*. So this phase is
a **forward paper-track** (mirror `research/paper_track_*`) that snapshots an attention panel going
forward, **not** a historical backtest, plus a data-provisioning note.
**Non-negotiable:** do **not** synthesize or backfill a follower/sentiment history to fake a
backtest. If forward data is insufficient, the phase stays a paper-track and reports that.
**Files:** `research/paper_track_attention.py` (new, mirror a `paper_track_*` peer); a scout-side
forward snapshot hook.
**Accept:** the paper-track records an as-of attention panel and a forward log; the report states
plainly "cannot be historically validated; forward-collection only."

### qs-tp5 — composite top-score + dual-gate book overlay · frontier · parent DoD

**Goal.** Combine **only the states that survived their own phase** into one `TopScore`, run it as a
`TopOverlay` on the committed book through the **dual gate** — `run_experiment` (research) **and**
`book_e2e` (execution) — costs not relaxed, decomposed over all stress windows, no cherry-picked
crash. Report `confirmed` or `REJECT` honestly; if fewer than two states survive, the composite is
not built and that is the finding.
**Accept:** dual-gate table (research + book) vs the naive-baseline overlay; verdict on record in
`research/ledger/` + a `research/rejected/` entry if it rejects.

## Definition of done (parent qs-tpx)

1. `qs-tp0` harness merged; `state≡0` reproduces the raw book, one-bar lag proven.
2. Each signal phase (`tp1`–`tp4`) either passes its beat-the-baseline gate through
   `run_experiment` **or** is on record as an honest REJECT / forward-only paper-track — no phase
   left in a "looks promising" limbo.
3. Any `confirmed` state also clears `book_e2e` (dual gate); costs never relaxed; PIT enforced on
   every axis; no cherry-picked window.
4. Verdicts written to `research/ledger/` (numbers) and `research/rejected/` (rejects); the parent
   ticket closes with the honest scoreboard, pass or reject.

## Data-honesty ledger (which of the five can be tested *now*)

| Signal | Axis | PIT history? | This spec's route |
| --- | --- | --- | --- |
| #5 fringe good-news-no-rally | EODHD news + price breadth | ✅ on hand (qs-byn) | `qs-tp1` — backtest now |
| #4 IPO-supply drain | EDGAR S-1/424B | ✅ mostly (filing dates) | `qs-tp2` — new provider, backtest |
| #3 search saturation | Trends/百度/微信 | ⚠️ revisable, shallow | `qs-tp3` — snapshot store + short backtest + forward |
| #2 social euphoria | social breadth | ❌ forward only | `qs-tp4` — paper-track |
| #1 KOL follower stall | follower counts | ❌ no clean history | `qs-tp4` — paper-track |

The point of the ledger: three of the five (`#3/#2/#1`) are **data-blocked for honest history**;
only `#5` and `#4` can be backtested through the gate today. Building the harness first (`qs-tp0`)
makes every one of them falsifiable the moment its data becomes real — and keeps us from dressing
a noisy, lagging, false-positive-heavy sentiment gauge up as confirmed alpha.

_On a bd host: create these as `bd create` beads (parent `qs-tpx`, children `qs-tp0..tp5`,
`bd link` the deps) and regenerate the mirror with `scripts/refresh_ticket_mirror.sh`. In this
no-bd cloud session they are registered in `research/backlog/tickets.jsonl` (the fallback mirror)._
