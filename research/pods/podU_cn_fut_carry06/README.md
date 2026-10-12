# pod U — CN commodity futures cross-sectional term-structure carry, 2006+ (qs-2ytu.2)

Ticket `qs-2ytu.2` (fleet epic `qs-2ytu`), re-admitted after the data decision of
[podT](../podT_cn_fut_history/README.md) (qs-2ytu.6, #733). Family **`cn_fut_carry`**
(continuation — the multiple-testing debt is inherited, never reset). Stack `alpha`.

> **This file is the pre-registration. It is committed before any real-data run.** After the run
> only the "Run log" and "Results" sections are appended; nothing above them changes — not the
> arm, not the gates, not the trial charge.

## One line

Rank the CN commodity complex every month by the **shape of each variety's futures curve**
(near vs next contract, settlement prices, annualised): go long the most backwardated third,
short the most contangoed third, equal weight, gross 1. Single contracts only, rolled by open
interest; the roll gap is never booked as P&L.

## Mechanism — who pays, and why

Producers and processors (copper smelters, crushers, mills, steel works) carry inventory and
hedge it by **selling** futures; consumers hedge less and later. Speculators who take the other
side demand a premium for warehousing that price risk, and the premium is visible in the **curve
shape**: when hedging pressure is heavy (or inventory is scarce) the near contract trades rich to
the deferred one (backwardation), and the long side earns the roll-down as the held contract
converges to spot. Hedgers pay it willingly — it is an insurance premium, not a mistake.
Literature: Li–Liu–Zhao (2023, JCM), CN commodity carry, OOS Sharpe **0.75 gross** 2005–2020
(1.08 crash-scaled). Not TSMOM, not cross-sectional momentum: the score is the curve, not the
price path.

## Trial accounting (binding, from the PM's admission)

| item | value |
|---|---|
| family | `cn_fut_carry` (ledger: `cnfutcarry05` 0.99, `cnfutcarry10` 0.88, `cnfut2hist05` 0.66, `cnfut2slope05` −1.46, `cnfut2tranche05` 1.15; + `cn_fut_carrymom` 1, `cn_fut_xsmom` 1, podK arms) |
| inherited k | 14 |
| this pod charges | **1 arm** ⇒ `n_trials = 15`, `use_ledger_trials=False` (podL pattern) |
| admission bar | `breakeven_sharpe(15, 20.6y)` = **0.753**, admit floor 0.603, in-house prior 0.66 |

2× cost rerun, gross diagnostic, regime split and the per-year table are **re-evaluations of the
same configuration** — no new trial. **Basis momentum** (Boons–Prado), mentioned in the ticket
title, is **not run**: it would be a second arm (k = 16) and the PM admitted one. Any arm, window,
floor, smoothing or rebalance change after seeing results must be charged as a new trial.

### Honest note on the DSR geometry (written before the run)

The admission bar 0.753 is the breakeven at **20.6y** of track record. `run_experiment` scores the
deflated Sharpe on its **out-of-sample** stream, and `purged_embargo_split` tiles the 5 test folds
over the **back half** of the panel: with a 2006-01 → 2026-07 panel the scored window is roughly
**2016-04 → 2026-07 (~10.3y)**, where `breakeven_sharpe(15, 10.3y)` = **1.065**. The binding
deflated-Sharpe gate (P1) is therefore stricter than the admission arithmetic suggested; both
bars are reported. 2006–2015 is never scored by the harness — it enters only through the
report-only regime split (P5), computed on the full path of the same fixed rule (the rule fits no
parameter, so the full path is a legitimate view; it does not enter the DSR).

## Pre-registered design (one configuration, no sweep)

### Data

* **Per-contract files only**: `quant.data.crossasset.cn_futures_contracts()` (added by this PR;
  `cn_futures/daily/<CODE>.parquet`). `8888` / `9999` / `0000` vendor series are never read —
  podR run 1 was invalidated by exactly that leak (IC9999). CCFX (index/bond) excluded: different
  carry mechanism, owned by `cn_index_futures_basis` / `cn_zz1000_futures_hedge`. INE and GFEX
  commodity contracts are included when they appear.
* **Settlement**: `settle(t) = pre_close(t+1)` within a contract (jqdata futures `pre_close` is
  the previous settle; podT measured it 0–4 bp from VWAP). Curve **and** returns use settle.
* **Lineages chained**: ME→MA, TC→ZC, WS→WH, WT→PM, ER→RI, RO→OI (`CN_FUTURES_RECODES`).
* **Live contract on day d**: `volume > 0` **and** `open_interest > 0` **and** a finite settle.
  Zero-volume rows carry placeholder OHLC and never enter the curve.
* **Holdable on day d**: live **and** not yet in its delivery month
  (`d < first calendar day of the expiry month`; expiry = contract-master last trade date).

### Window

**Start 2006-01-04, fixed** (2005 is used only to warm up the trailing liquidity median).
**End = data end** (archive freeze 2026-07-31). Not swept.

### Universe (PIT)

A lineage is rankable on day d iff (all information ≤ d−1):
trailing-250-session median of the lineage's summed daily `money` ≥ **¥1亿** (min 120 sessions),
and it had a carry reading (≥ 2 holdable live contracts) in the smoothing window. Dead/illiquid
lineages stay in history and simply stop passing (no survivorship lift). Minimum cross-section
**6** names, else flat.

### Signal

* `carry(d) = ln(settle_near / settle_far) × 365 / (expiry_far − expiry_near in days)`, where
  near/far are the **two holdable live contracts with the largest open interest** on day d,
  ordered by expiry. Positive = backwardation. A pair with `|ln ratio| > 0.5` is discarded as a
  unit-change artefact (e.g. FB 2019 re-spec), counted in the diagnostics.
* score = 5-session mean of daily carry (min 3 readings), lagged one session.
* **Book**: cross-sectional tercile long/short — long top third, short bottom third, equal
  weight, gross 1, net 0. Rebalanced every **21 sessions** anchored at the panel's first row.

### Timing (no look-ahead)

Decision at session d uses data through d−1 (settlements are published after the session). The
trade executes at **settle(d)** — the exchange's volume-weighted settlement price, i.e. a
VWAP-style fill over session d. The position then earns `settle(d) → settle(d+1)`. The engine's
one-bar weight shift implements exactly this when the signal panel carries the extra one-bar lag.

### Roll (by open interest)

Per lineage, the **held contract** is the holdable contract with the largest open interest,
**forward-only** (never roll back to an earlier expiry) with **10% hysteresis** (a challenger must
exceed the incumbent's OI by 10%); a forced roll when the incumbent stops being holdable. Chosen
on day d−1's OI, traded at settle(d). The booked return is always **within one contract**
(ratio back-adjusted continuous price) — the roll gap never appears as P&L. The roll itself is
charged explicitly: **two legs** on the held weight.

### Limit-locked days are untradable (涨跌停锁死日不可成交)

On session d, if the held contract **closes at its up limit** the book cannot increase that
lineage's weight; **at its down limit** it cannot decrease it (the order carries to the next
unlocked session). The band is taken from `high_limit` / `low_limit` only when they are sane
(centred on `pre_close` within 0.2%, half-width 1%–20%, close inside the band); otherwise
(ZCE 1.07e9 placeholders, SHFE off-centre bands — podT trap 8) it is **rebuilt from
`pre_close` × the lineage's median sane half-width in that year** (fallback: exchange-year median,
then 4%). "At the limit" = within one tick of the band.

### Costs (full, not relaxed for small capital)

Per leg, on notional: **commission 1.5 bp** (exchange fee + broker add-on; DCE/SHFE/ZCE
schedules 2006–2026 sit at ~0.5–1.5 bp of notional for the liquid varieties) **+ 1 tick of
slippage** (tick size measured per lineage-year as the smallest recurring settle/close increment,
converted to bp of the day's price). Rebalance legs via `|Δw|`; each roll = two legs on `|w|`.
**2× cost** = commission 3 bp + 2 ticks, all legs. Financing: futures are excess returns
(`CarryConvention` legs = `excess_return`); idle collateral interest is **not** credited
(conservative).

`market=None`, `construct=None`: there is no commodity-futures market yaml (A-share lots, stamp
duty and ±10% limits would be wrong physics); the limit-lock rule above is applied inside the
signal and costs are passed as an explicit `cost_model` (podK / podR precedent).

### Pass criteria — all must hold for research PASS

| # | gate | threshold |
|---|---|---|
| P1 | `run_experiment` verdict (incl. `deflated_sharpe` at `n_trials=15`, OOS ≈ 2016-04→2026-07) | `PASS` |
| P2 | 5-fold OOS net Sharpe | ≥ **0.753** (admission breakeven, 20.6y) |
| P3 | worst OOS fold Sharpe | ≥ 0 |
| P4 | 2× cost OOS Sharpe | ≥ **0.603** (admission floor) |
| P5 | regime split, full-path net Sharpe (report-only path, same fixed rule) | 2006-01→2015-12 **> 0** and 2016-01→end **> 0** |
| P6 | ticket rule: full-path net Sharpe 2015-01→end | ≥ **0.46** |
| P7 | \|corr(OOS, equal-weight long all liquid lineages)\| | < 0.4 (not disguised commodity beta) |

Research PASS ≠ confirmed: confirmed also needs the execution gate (Nautilus / `book_e2e`), which
has no commodity-futures market + `instrument_spec` in the repo. A research PASS would be written
"research PASS — NOT confirmed (execution gate blocked)".

### Report-only (no verdict weight)

Gross (no cost) Sharpe; per-year full-path Sharpe and cross-section width; rolls per lineage-year;
limit-lock blocked orders; band rebuild counts; turnover; carry spread (long-leg minus short-leg
mean carry); capacity note (F4 upper bound, not a gate).

### Controls (`--synthetic`)

Positive control: synthetic curves whose slope genuinely predicts the spot drift → the arm should
find it. Negative control: same pipeline, slope uninformative → Sharpe ≈ 0, REJECT. Also
asserted in the smoke: a known roll gap is **not** booked as a return, and settle-based carry
reproduces the planted slope sign.

## Run

```bash
uv run python research/pods/podU_cn_fut_carry06/eval.py --synthetic     # offline controls
FORNAX_DIR=workspace/zc/pods-run-podU_cn_fut_carry06 scripts/pod_fleet.sh deploy
FORNAX_DIR=workspace/zc/pods-run-podU_cn_fut_carry06 scripts/pod_fleet.sh run podU_cn_fut_carry06
FORNAX_DIR=workspace/zc/pods-run-podU_cn_fut_carry06 scripts/pod_fleet.sh collect podU_cn_fut_carry06
```

## Run log (appended after pre-registration)

## Results (appended after the run)
