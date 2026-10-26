# Pod AR — CN delivery-month natural-person forced exit: prior measurement (qs-2ytu.30)

**ZERO-TRIAL prior measurement, holdout-separated.** No `run_experiment`, no ledger rows,
**0 trials charged**. Sample = **2005-01-01 → 2013-06-30 only.** 2013-07 → 2026-07 is reserved
for a future gate pod; `prior.py` truncates every loaded frame at 2013-06-30 before computing
anything, and no return after that date is printed, plotted or inspected. Mirrors the podT
(qs-2ytu.6) measurement-pod layout: one script, one committed JSON, no verdict.

Why a prior: the SCOUT found no literature magnitude for this effect (exchange rules only), so
it cannot pass the admission gate as a research pod. The PM admits a gate pod on
2013-07 → 2026-07 (13.0y, k = 2, `breakeven_sharpe` 0.589, floor 0.44) **only if** this
early-period measurement shows **net Sharpe ≥ 0.44 AND dose t ≥ 1.65**.

## Pre-registration (committed before any real-data run)

### Mechanism — who pays and why

Chinese commodity exchanges do not let natural-person (个人 / 自然人) accounts take delivery, so
they must be flat in a contract by a rule date; whatever is left is force-liquidated by the
exchange. Retail dominates CN commodity futures volume and is, on the usual broker/exchange
surveys, net long. The near contract therefore receives a **mechanical, dated exit flow** — mostly
selling — that institutional spreaders must absorb by buying near / selling the next contract.
They are paid for the inventory; we propose to be (part of) that spreader.

### The rule dates (rulebook text, per exchange)

| exchange | rule text (primary source) | cutoff C used here | pinned for the sample? |
|---|---|---|---|
| **SHFE** (XSGE), delivery month ≥ 2011-07 | 《上海期货交易所交割细则》2011-03 修订 第四条: "某一期货合约最后交易日前第三个交易日收盘后，自然人客户该期货合约的持仓应当为0手。自最后交易日前第二个交易日起，对自然人客户的交割月份持仓直接由交易所强行平仓。" — applies "自2011年7月份合约开始" (broker notice relaying the exchange, 2011-06-24) | **LTD − 3** trading sessions (LTD = last trading day from `meta/securities.parquet`) | **yes** |
| **SHFE**, delivery month ≤ 2011-06 | **not found.** The 2011-06 notice calls the change "自然人临近交割期允许交易截止点调整" (an *adjustment* of the cutoff), so an earlier, different cutoff existed, but no pre-2011 SHFE text was located | **assumed**: last session of the month before the delivery month (the DCE/ZCE convention) | **no — data defect** |
| **DCE** (XDCE) | 《大连商品交易所交割细则》(2007-10 copy) 第四条: "个人客户不允许交割。自交割月第一个交易日起，交易所对个人客户的交割月份持仓予以强制平仓。" Same rule in the 2017/2019/2022 texts (第四条/第六条) | last session of the month before the delivery month | yes from the 2007-10 text; 2005-01 → 2007-09 assumed identical |
| **ZCE** (XZCE) | 《郑州商品交易所期货交割细则》(2014-08-08 施行) 第六条: "进入交割月前，不得交割的客户应当将交割月份的相应持仓予以平仓。自进入交割月第一个交易日起，自然人客户不得开新仓，交易所有权对自然人客户的交割月份持仓予以强行平仓。" (same in 2018 / 2021) | last session of the month before the delivery month | **no** — earliest text found post-dates the sample; assumed identical (data defect) |

Note for the gate pod: SHFE moved its cutoff to **LTD − 5** from the 2311 contracts (2023-08
revision); the ticket's "5th trading day before LTD" describes that post-2023 rule, not the
2011–2023 one. It does not touch this sample.

Sources: SHFE 2011 修订案 `shfe.com.cn/shfe/upload/dir_20110317/7940_20110317.doc`; CSC Futures
notice `cfc108.com/zxjtqh/2011-06/27/article_413500.shtml`; DCE 2007 text
`finance.ce.cn/futures/qhpdqhxx/qhjygz/200710/09/t20071009_12657359.shtml`; ZCE 2014 交割细则 (2014-08-08)
`resources.pingan.com/app_upload/file/futures/f72aad18b6fb4b8c91a36353edf31395.pdf`, 2021 text
`czce.com.cn/cn/uploadfile/2021/11/29/20211129172512800.pdf`; CFA investor-education summary of
all three (2022) `sohu.com/a/595385903_121123911`.

Because two of the four rule cells are assumed, the JSON also reports a **pinned-text-only
subset** (DCE delivery ≥ 2007-11, SHFE delivery ≥ 2011-07), declared here, before the run. It
is a robustness read, not a second rule; the headline is the full event set.

A **rule fingerprint** (no returns): the near contract's open-interest change over the window
before the assumed cutoff vs. before the alternative cutoff, per exchange × era. If the exit flow
is where the rule says, OI should fall faster inside the pre-registered window. This tests the
assumed rule cells with quantities, not prices.

### Event, trade, sign

* **Universe**: every DCE / SHFE / ZCE commodity contract file (CCFX excluded) via
  `quant.data.crossasset.cn_futures_contracts` (per-contract only; no 8888/9999 splices).
  Lineages chained (ME→MA, TC→ZC, WS→WH, WT→PM, ER→RI, RO→OI) for the next-leg search.
* **Event** = one near contract, keyed to its cutoff C. Window = the **N = 5** trading sessions
  ending at C: enter at the close of session C − 5, exit at the close of C. *Why 5*: one trading
  week; brokers commonly warn and pre-emptively liquidate retail several days before the exchange
  cutoff, so the residual exit is concentrated in the final week; N is fixed now and not varied.
* **Next leg** = among same-lineage contracts with a later expiry that traded (volume > 0,
  OI > 0) at C − 5 and traded at C, the one with the **largest OI at C − 5** (the deferred
  contract spreaders actually use).
* **Trade (one rule, fixed sign)**: **short near / long next**, one unit of notional per leg.
  Sign = retail is net long ⇒ the forced exit is net selling of the near ⇒ the near cheapens
  versus next. No data-driven sign proxy is used. Trade return
  `r = (C_next(C)/C_next(C−5) − 1) − (C_near(C)/C_near(C−5) − 1)` on closes.
* **Dose** (pre-registered, one): `log( OI_near(C−5) / ADV20_near(C−5) )`, ADV20 = mean daily
  volume (lots) over the 20 sessions ending C − 5 (missing sessions count as 0) — days of
  normal volume the remaining OI represents. Secondary diagnostic only: near OI share
  `OI_near / (OI_near + OI_next)` at C − 5.
* **Liquidity filter**: both legs' 20-session mean daily turnover (`money`) at C − 5
  ≥ **¥20m**; both legs volume > 0 at C − 5 and at C; skip an event if either leg prints a
  one-price session (`high == low`, a likely limit lock — pre-2016 limit fields are dirty, podT
  trap 8) at C − 5 or C. At an assumed ¥1m per leg that is ≤ 5% of ADV.
* Sample: events with C in **2005-03-01 → 2013-06-30** (C − 5 − 19 must be on the archive's
  calendar, which starts 2005-01-04).

### Costs

`cn.futures` commodity contracts are absent from `cost_profiles.csv` and `config/markets/
cn_futures.yaml` is the CFFEX schedule, so the repo precedent for CN commodity futures is used
(podU, qs-2ytu.2): per leg per side **commission 1.5 bp + 1 tick slippage**, tick measured per
lineage-year as the smallest recurring (≥ 3×) positive close increment, in bp of the leg's price
at entry (clipped 0.2–50 bp). Each event pays 4 fills (2 legs × in/out). **2× cost** =
3 bp + 2 ticks per fill. No financing (futures margin; excess return per unit notional).

### Statistics (all pre-registered)

* **Net Sharpe (headline)** — event time is turned into calendar time honestly: each calendar
  month 2005-03 → 2013-06 gets the **equal-weight mean net return of the events whose C falls
  in it**, months with no event get **0** (capital idle), and Sharpe = mean / std × √12 over all
  months. Same for gross and 2× cost, overall and per exchange (each exchange its own monthly
  series).
* **Dose slope / t** — pooled OLS of event net return on the dose with exchange fixed effects,
  standard errors **clustered by cutoff calendar month** (CR1). Terciles of the dose assigned
  **within exchange**, then pooled; mean gross / net per tercile.
* Per-exchange event counts (and skips by reason), mean window return gross / net with
  month-clustered t; per-year breakdown (events, mean net, monthly Sharpe).
* **Admission read** (the PM's rule, quoted, not this pod's decision): net Sharpe ≥ 0.44 **and**
  dose t ≥ 1.65.

## Run

```bash
# offline smoke (CI-safe; planted positive control + null control)
uv run python research/pods/podAR_cn_delivery_exit/prior.py --synthetic
# on fornax (data host; zc env python, no uv)
FORNAX_DATASET=~/dataset PYTHONPATH=src ~/miniconda3/envs/zc/bin/python \
    research/pods/podAR_cn_delivery_exit/prior.py   # writes prior_2005_2013.json
```

## Results (fornax run 2026-10-26, commit 79cb166f, `prior_2005_2013.json`)

Loaded 1,813 DCE/SHFE/ZCE commodity contracts, 390,416 rows, calendar 2005-01-04 → 2013-06-28
(truncated at load; nothing later was read into the analysis). 820 events pass every filter;
all 100 sample months 2005-03 → 2013-06 contain at least one event.

**Headline (all events, the one pre-registered rule): net Sharpe −0.41, dose t 1.49 → does
NOT clear the PM's admission rule (needs ≥ 0.44 AND ≥ 1.65). Recommendation: deny the gate pod.**

| set | events | mean 5-day return gross / net / 2× (t, month-clustered) | Sharpe gross / net / 2× | hit (net) | median cost, bp | dose t |
|---|---|---|---|---|---|---|
| **all** | **820** | +6.3 bp (0.92) / **−12.0 bp (−1.75)** / −30.2 bp (−4.38) | 0.58 / **−0.41** / −1.38 | 42% | 17.2 | **1.49** (+13 bp per log unit) |
| SHFE | 477 | +7.5 (1.12) / −9.3 (−1.39) / −26.1 (−3.87) | 0.33 / −0.52 / −1.35 | 42% | 16.6 | 0.91 |
| DCE | 165 | −3.1 (−0.14) / −25.7 (−1.16) / −48.2 (−2.17) | −0.03 / −0.39 / −0.74 | 44% | 21.6 | 1.24 |
| ZCE | 178 | +11.9 (0.73) / −6.4 (−0.40) / −24.6 (−1.54) | 0.48 / −0.02 / −0.51 | 42% | 17.0 | 0.28 |
| pinned-text subset | 264 | +3.8 (0.27) / −15.3 (−1.07) / −34.4 (−2.39) | −0.18 / −0.57 / −0.93 | 38% | — | 0.98 |

By rule cell: SHFE LTD−3 (pinned, 2011-07+) 131 events, gross +18.7 bp (t 2.29) but net +2.7 bp
(t 0.33), net Sharpe 0.07, 2× −0.57; SHFE month-end (assumed) 346, net Sharpe −0.57; DCE 165,
−0.39; ZCE (assumed) 178, −0.02.

Dose terciles (assigned within exchange, pooled): T1 (median log OI/ADV −0.23) gross +1.9 bp /
net −16.3 bp; T2 (1.17) +11.1 / −7.4; T3 (1.91) +6.0 / −12.2. The response is not monotone:
the positive pooled slope comes from T1 vs the rest, not from the high-dose tail. Secondary dose
(near OI share): t −0.70 (SHFE −2.04, wrong sign).

Per year (net Sharpe of monthly buckets): 2005 −2.44 · 2006 −0.29 · 2007 −0.03 · 2008 −0.70 ·
2009 −0.90 · 2010 −1.92 · 2011 +0.90 · 2012 +0.99 · 2013H1 +1.14. The 2011+ turn coincides with
the SHFE LTD−3 rule cell entering the sample. It was not pre-registered as a split, it covers
2.5 years, and the per-event net means behind it are +3.5 to +25 bp. It must not be used to
re-scope a gate pod onto the holdout, because that would be a fork chosen after looking.

**Rule fingerprint (OI only).** Median log change of near OI inside the pre-registered window vs
inside the alternative-cutoff window: SHFE LTD−3 cell −0.17 vs **−0.27** (the month-end window is
faster even after 2011-07); SHFE pre-2011 −0.25 vs −0.16; DCE −0.09 vs −0.07; ZCE −0.11 vs −0.07.
On all three exchanges the near contract's OI falls hardest into the end of the month before
delivery, and that includes SHFE after its retail cutoff moved to LTD−3. So the visible exit is
the general pre-delivery-month position-limit / lot-multiple cliff that binds every account, not
a separable natural-person flow. The fingerprint therefore cannot confirm the two assumed rule
cells (SHFE pre-2011-07, ZCE in-sample). It also suggests the dated retail exit is not the
dominant OI event the hypothesis assumed.

**Death cause.** The gross effect is weak (+6 bp per 5-day window, t 0.9; best in the one pinned
SHFE cell, +19 bp, t 2.3), about a third of the round-trip cost of a two-leg spread (~17 bp at
1.5 bp + 1 tick per fill), and the dose does not order returns. Cost-dominated, not dose-carried.

**Data defects (stated, not repaired).** (1) SHFE's natural-person cutoff before the 2011-07
contracts could not be pinned to a primary text; the 2011 notice only says it was "adjusted".
(2) No ZCE 交割细则 text earlier than the 2014-08-08 version was found. (3) DCE text is pinned
only from the 2007-10 copy. 556 of the 820 events (68%: SHFE pre-2011 346, ZCE 178, DCE before
2007-11 32) sit on an assumed rule date. The pinned-text subset (264) is no better (net Sharpe
−0.57).

Skips (contracts with a cutoff in sample): SHFE near untraded at entry/exit 99, illiquid 42,
one-price session 10, short history 10, no next 1; DCE near untraded 173, illiquid 130,
one-price 4, short history 7; ZCE near untraded 84, illiquid 124, one-price 1, short history 8,
no next 1. Synthetic controls (`results_synthetic.json`): planted 60 bp × dose → gross Sharpe 3.5,
dose t 14.2; null → dose t −1.3, gross Sharpe −0.33.
