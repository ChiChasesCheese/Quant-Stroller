# REJECTED — US post-IPO first month (long-only cross-section)

**Date:** 2026-08-15 **Ticket:** qs-ipo1m (stack = alpha, us.stock long-only) **PR:** #677
**Script:** `research/ipo_first_month_e2e.py` · **Data axis:** `quant.data.ipo` (contract
`config/data_contracts/us_ipo.yaml`) · **Ledger family:** `ipo_first_month` (+ `ipo_first_month_naive`)

**Verdict:** REJECT, and for an unusually clear reason: **the cross-sectional signal is real and
the pool it selects from is not investable long-only.** Three of the four factors carry |t| ~4
information coefficients over 1 845 trading days, but the cohort they rank drifts **-2.55% over
its first month before costs**, and the trade that would monetize the ranking is a short — in the
one corner of the US market where borrow is least available.

## What we tried

Whether a US stock's first ~month of trading carries a tradeable cross-sectional edge for a
$0.5M book. Enter at the close of event age 2, exit at age 22 (~one month of trading),
1/10 of capital per name, decision taken **once** at entry and held.

Pre-declared before the first full-sample run: universe (every 2019+ US listing, blank-check
shells removed by a $10.00 offer price, identity guard on every price series), event window,
grid (5 scores x 2 directions x 2 thresholds = **20 trials**, charged in full), long-only, and
the benchmark (the naive cohort — buy *every* eligible young listing — not zero).

### The cohort is survivorship-complete, and that took a new data path

Yahoo v8 answers `Not Found` for a merged / wound-up / renamed ticker and `RawSource` only
speaks on fornax, so a cohort built from either would be missing exactly the failures and
takeouts. `quant.data.sources.stockanalysis_src` serves the dead names; delisted issuers are in
the calendar and in the panel.

| cohort assembly | names |
|---|---|
| operating-company listings 2019-01→2026-08 (SPACs removed) | 1 484 |
| bars fetched (vendor 400 / no history for 96) | 1 388 |
| dropped by the identity guard (ticker reuse / wrong issuer) | 19 |
| **final cohort** | **1 369** |
| bars capped at ±100% daily (unobtainable halted prints) | 178 |
| eligible names per day | median 12 (p10 4, p90 27) |

93.5% of the operating cohort is present; the 6.5% loss is vendor coverage, disclosed rather
than papered over. The graded (purged-CV OOS) window is **2022-10-24 → 2026-08-14** — the
harness tiles its test folds over the back half, so the 2020-21 issuance mania is in the panel
but not in the scored span.

## Result 1 — the first month has negative drift

Equal-weighted across the cohort, in event time, before costs:

| event age | 2 | 5 | 10 | 15 | 20 | 22 |
|---|---|---|---|---|---|---|
| cumulative mean return | -0.58% | -1.07% | -0.99% | -1.64% | -2.48% | **-2.55%** |

The **median** daily return is negative on 19 of the 21 event days. This is not one crash
dragging a mean around — it is a persistent tilt.

## Result 2 — the ranking works; the direction it points is unshortable

Cross-sectional Spearman IC, factor at `t` vs the return `t→t+1`, over 1 845 days:

| factor | mean IC | t | reading |
|---|---|---|---|
| `discount_to_offer` | **-0.0377** | **-4.34** | the further above the offer price, the worse the next day |
| `pop` | **-0.0347** | **-3.99** | the bigger the first-day pop, the worse — classic reversal |
| `drift` | **+0.0318** | **+3.60** | post-listing momentum, opposite sign to the two above |
| `turnover_decay` | -0.0048 | -0.58 | nothing |

Two independent measures of "how far above the deal price are we" both say **fade it**, at
t ~ -4. That is the literature's attention/overoptimism reversal showing up cleanly in a
survivorship-complete 2019+ sample. `drift`'s opposite sign is not a contradiction — it says
the *path since listing* carries different information from the *level versus the offer*.

The pre-registered prior on `turnover_decay` (flipping staying high = bad) is **not confirmed**:
IC ~0, t = -0.58. Worth recording that the partial-sample IC seen while the pipeline was being
built read +0.044 (t +2.3) — the opposite sign, on 24% of the eventual sample. Pinning the
priors before the full run is what makes that an observation instead of a fitted parameter.

## Result 3 — the gated sweep: 0 of 20 PASS

Every combination REJECTs on `deflated_sharpe`, and every one has a **negative** Sharpe.
`data_quality` and `truncation_invariance` are OK throughout (no lookahead; the ±100% cap
cleared the halted prints). PBO is 0.57 but uninterpretable here — the harness itself flags
`best_sharpe_not_positive`, i.e. there is no winner to be overfit to.

| rank | score | direction | threshold | OOS Sharpe |
|---|---|---|---|---|
| 1 | `turnover_decay` | low | 0.7 | **-0.37** |
| 2 | `blend` | low | 0.7 | -0.70 |
| 3 | `drift` | low | 0.5 | -0.73 |
| … | | | | |
| 19 | `pop` | low | 0.7 | -1.45 |
| 20 | `pop` | high | 0.7 | -1.48 |

Benchmark (naive cohort, buy every entrant): **-1.88**.

The one thing worth reading positively: selection *works*. The best combo beats buying the
whole cohort by ~1.5 Sharpe, and the ranking that produces that is the same one the ICs
describe. It simply starts too far below zero to cross it.

## Result 4 — fill realism: what price is this backtest actually claiming?

`research/ipo_fill_realism.py`. **The design never assumes an opening fill in a brand-new
listing** — there is no day-0 bar on this axis at all, and entry is at the CLOSE of event
age 2, two sessions after listing. What it does assume is a market-on-close fill in a
two-day-old stock, which is optimistic enough to need measuring.

| check | reading |
|---|---|
| overnight gap, entry close → next open | mean −0.30%, sd 4.40%, **36% of entries move >2%** |
| daily return split inside the window | overnight **+0.124%/day**, intraday **−0.181%/day** |
| day-2 dollar volume (median) | $7.5M — but **42.5%** of entries can't take a $50k clip at ≤1% of volume, and **9.8%** not even at ≤10% |
| cohort return by entry assumption | age-2 close **−2.15%** · age-3 open **−1.84%** · age-3 close **−1.57%** |

Three things follow:

1. **The verdict is not knife-edge on entry timing.** All three assumptions land in
   −1.6%…−2.2%, and a later entry is *less* negative — the worst of the drift is early. A
   stricter fill assumption can only make a REJECT more negative, so rounds 1-2 stand.
   The table exists for the opposite case: **any future PASS here must be re-read at the
   age-3 rows before it is believed.**
2. **The drift is entirely intraday.** The cohort gains overnight and loses more in the
   session. Do not read that as an overnight strategy: at a ~130bp spread, a +12bp/day
   overnight reading is comfortably inside bid-ask bounce (close prints near the bid, open
   near the ask, in exactly the illiquid names where the effect looks biggest). It is a
   microstructure artifact until measured against quotes, which this axis does not carry.
3. **~10% of entries are not fillable at propshop size**, which is a capacity constraint at
   $0.5M, not a rounding error.

One trap was caught while writing this: the first version read **raw** opens against the
**cleaned** close panel (`load_cohort` caps ±100% single-day returns), so every capped move
reappeared in full as an overnight gap and the split read +0.34%/−0.31% per day —
manufactured overnight alpha of exactly the kind this repo has been burned by. The open is
now rescaled onto the same cleaned path; the corrected split is the one tabled above.

## Why it still fails

1. **Long-only cannot harvest a negative-drift pool.** Selecting the best 30-50% of a
   cross-section whose unconditional first-month return is -2.55% only ever produces "less
   bad". The naive-cohort benchmark itself runs at Sharpe **-1.88**.
2. **The trade the ICs describe is a short**, and recent IPOs are the canonical hard-to-borrow
   book: small float, borrow unavailable or priced in the tens of percent annualized, worst
   exactly during the first month. A backtest with that leg would be claiming fills a $0.5M
   propshop cannot get, so it was never run — the constraint was declared up front, not
   discovered after a good-looking number.
3. **Costs are ~130 bps one-way** (Corwin-Schultz half-spread + sqrt impact at $0.5M). An IC of
   0.035 on a 12-name cross-section does not pay that even before the pool's own drift.

## What would change the verdict

A **borrow-cost and availability feed** for recent IPOs. If a short leg on the rich-to-offer
tail is fillable at a knowable rate, the two |t|~4 ICs plus the -2.55% cohort drift all point the
same way, and the question becomes purely whether the borrow eats the edge — a measurable
question rather than an assumed one. Absent that feed, this direction stays rejected and should
not be re-opened as a long-only study.

**Accumulated multiple-testing debt for family `ipo_first_month`: 20 trials** (+1 prior
`ipo_first_month_naive` row from an interrupted first pass, charged rather than discarded). Any
revisit continues that count.

## Ledger caveat — these rows are SCRATCH, not canonical history

This ran in an ephemeral cloud container, which has no canonical ledger (`$QUANT_LEDGER` /
`~/.quant/ledger` is absent), so the 21 verdict rows were written to `research/ledger/` — a
root `LedgerRoot.coerce` classifies as **scratch**. They are therefore *not* in the committed
`research/ledger_snapshot.parquet`, and `scripts/refresh_ledger_mirror.py` was deliberately
**not** run: it snapshots the canonical ledger, so on this host it would have replaced the
repo's real scoreboard with these 21 rows alone.

To fold this round's charge into the family history, on a host that has the canonical ledger:

```
uv run python -c "from quant.experiment.ledger import promote_scratch; \
    print(promote_scratch('research/ledger'))"
uv run python scripts/refresh_ledger_mirror.py
```

or simply re-run `research/ipo_first_month_e2e.py`, which now defaults to the canonical root.
Every number in this note is reproducible from that one command.
