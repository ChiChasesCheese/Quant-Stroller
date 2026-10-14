# Pod AH — CN mutual-fund holdings on fornax: PIT disclosure dates and history (qs-2ytu.20)

**ZERO-TRIAL data probe.** No returns, no signal, no `run_experiment`, no ledger rows,
**0 trials charged**. Seed: SCOUT #13, CN fund quarter-end window-dressing reversal
(sell-timing only).

## Answer in one paragraph

**The fund-side holdings table the ticket asks for is not on fornax.** The jqdata zone has
`fund_portfolio.parquet`, but it is jqdata `finance.FUND_PORTFOLIO`: each fund's **asset
allocation** per quarter (stock / bond / cash value and % of total assets, `total_asset` = AUM).
It has no stock identifier. `FUND_PORTFOLIO_STOCK` (the quarterly top-10 and the semi-annual /
annual full holdings) was never downloaded. No CSRC fund-category table (`FUND_MAIN_INFO`) is on
disk either, and `fund_nav` only covers exchange-listed funds and ETFs (≤ 1,989 codes, against
29,436 in `fund_portfolio`). **As specified, the answer is DATA-FAIL.**

What *is* on disk is a PIT **stock-side proxy**: the 十大股东 table
(`finance_extra/shareholder_top10.parquet`, jqdata `STK_SHAREHOLDER_TOP10`). Its
`shareholder_class == '证券投资基金'` rows are funds that sit among a listed company's ten
largest holders. Each row carries the company report's `pub_date`, distinct from the period end,
never earlier than it (0 rows), and not null. Joined by name to `fund_portfolio` (90% match), it
gives an active-equity screen (stock share ≥ 60%, not 指数/ETF/联接). Coverage is semi-annual
2005–2012 and quarterly from 2013-Q1. **77 consecutive usable quarter-end events (2007-06-30 →
2026-06-30), T = 19.1y, breakeven Sharpe 0.701 at k = 1 on the scored back half.** This proxy
only sees a fund where it is a top-10 holder. That is the high-fund-ownership small/mid-cap set
where marking-up is cheapest, but it is a re-specification of the ticket, so the PM has to admit it.

## Data decision

| reading | verdict | T | events | `breakeven_sharpe(1, int(T/2·252))` |
|---|---|---|---|---|
| ticket as written: fund-side top-10 / full holdings + pub_date | **DATA-FAIL**: table absent | 0 | 0 | n/a |
| stock-side top-10 proxy, semi-annual pre-2013 + quarterly 2013→ (unbroken run) | proxy usable | **19.09y** (2007-06-30 → 2026-07-31) | **77** | **0.701** |
| stock-side proxy, quarterly snapshots only (2013-Q1 →) | proxy usable | 13.33y (2013-03-31 → 2026-07-31) | 54 | 0.839 |

(Full-T breakevens for reference: 0.496 at 19.09y, 0.593 at 13.33y. The harness scores only the
back half, so the T/2 column is the one that counts.)

## What was inventoried (Q1)

Read through `quant.data.cn_ashare.cn_root()` (the jqdata A-share zone) and `cn_archive_root()`
(its parent). `check.py` lists both and reads the parquet footer schema of every top-level file
plus the first file of every sub-directory (19 schemas). No file name matches a holdings token,
and no schema has a stock-symbol column next to a holding-size column.

| table (under `cn_root()`) | what it is | fund holdings by stock? | PIT `pub_date`? | span |
|---|---|---|---|---|
| `fund_portfolio.parquet` | jqdata `FUND_PORTFOLIO`: per-fund **asset allocation** (`stock_value`, `stock_rate`, bond / cash / …, `total_asset`) | **no**, no stock id | yes, 0 null, 0 before period end | 2004-09-30 → 2026-03-31 (pub ≤ 2026-04-22), 581k rows, 29,436 fund codes (share classes separate), no quarter gaps |
| `finance_extra/shareholder_top10.parquet` | jqdata `STK_SHAREHOLDER_TOP10`, the **stock-side** 十大股东, with `shareholder_class` | **proxy**: funds visible only as top-10 holders | yes | fund rows 1998 → 2026-06-30; usable from 2005 |
| `fund_nav/nav_<year>.parquet` | unit / accumulated NAV | n/a | daily | 2005 → 2026-07-31, **exchange-listed funds + ETFs only** (11 codes in 2005, 1,989 in 2026) |
| `meta/securities_fund.parquet` | listed-fund master | n/a | n/a | `type` = listing vehicle (etf/lof/fja/fjb/reits/mmf), **not** a CSRC category |
| anything named `*portfolio_stock*`, `*holding*`, `*持仓*` | none found in the zone, its parent, or any `~/workspace` checkout | none | none | none |

The downloader that built the zone (`dl_gaps_stock.py`, under the archive's `downloader/`)
fetches `finance.FUND_PORTFOLIO` by keyset pagination. `FUND_PORTFOLIO_STOCK` uses the same
`finance.run_query` pattern and is presumably within the same licence. That is **untested**: the
dataset is read-only to pods, and this pod used no vendor credentials.

**Fund type (ticket item 4).** There is no CSRC category field. Two proxies are available: the
category word embedded in the fund name (股票型 / 混合型 / 债券型 / 指数 / 货币 / 联接 / ETF),
and `fund_portfolio.stock_rate` (stock share of total assets, PIT per quarter). `check.py` uses
`stock_rate ≥ 60` and no passive token. If a holder name does not match `fund_portfolio`, it
falls back to the 股票型 / 混合型 name tokens.

**AUM.** `fund_portfolio.total_asset` / `stock_value` per fund per quarter, PIT. Active-equity
stock holdings sum to ¥128bn (2005-Q2), ¥2.2tn (2007-Q4), ¥1.1tn (2013-Q4), ¥7.4tn (2021-Q4) and
¥6.3tn (2025-Q4). Fund counts after 2015 include A/C share classes separately.

## PIT publication lag (Q2)

Lag = `pub_date − period_end` in days.

| table · report | rows | p5 | p50 | p95 | p99 | max |
|---|---|---|---|---|---|---|
| `fund_portfolio` · Q1 (第一季度) | 155,317 | 19 | 22 | 22 | 24 | 110 |
| `fund_portfolio` · Q2 (第二季度) | 135,148 | 18 | 20 | 21 | 21 | 314 |
| `fund_portfolio` · Q3 (第三季度) | 141,532 | 24 | 25 | 28 | 28 | 29 |
| `fund_portfolio` · Q4 (第四季度) | 148,006 | 19 | 21 | 22 | 24 | 89 |
| `fund_portfolio` · irregular period (no report type) | 1,409 | 22 | 54 | 103 | 112 | 116 |
| proxy · Q1 report (一季报) | 47,050 | 19 | 27 | 30 | 30 | 346 |
| proxy · H1 report (中报) | 68,448 | 27 | 54 | 62 | 62 | 123 |
| proxy · Q3 report (三季报) | 44,824 | 21 | 28 | 31 | 31 | 163 |
| proxy · annual report (年报) | 71,180 | 53 | 99 | 119 | 121 | 334 |

The proxy's lag is the **company's** reporting lag, not the fund's 15-working-day 季报 lag. At a
quarter-end event E, the latest company report published strictly before E is therefore:

* Q2, Q3 and Q4 events: the previous quarter's report (median 91–92 days old, from 2013);
* **Q1 events: usually the Q3 report** (median 182 days old), because most annual reports come
  out after 03-31. The share of companies whose 年报 is published before 03-31 was 42–53% in
  2004–2013 and has fallen to 13–21% since 2019. Before 2013 there is no Q3 report to fall back
  on (trap 3), so a Q1 event only sees the early 年报 filers.

Before 2013 the table holds only the H1 and annual 十大股东 (2008–2012: Q1/Q3 rows cover ≤ 13
companies a quarter, against ~1,600–2,500 for H1/annual). So snapshots alternate between 91 and 184 days old.
`fund_portfolio` has 637 duplicate (code, period, report-type) rows. In the proxy, a (company,
period) pair can be republished; `check.py` keeps the **first** `pub_date`. 799 proxy rows since
2005 have a lag under 15 days (fast reporters, 0.3%). The 1998–2002 lag-0 rows predate the sample.

## Coverage of the proxy (Q3)

Public-fund holders only (`证券投资基金` in the name, `私募` excluded): 231,502 rows. Of these,
23% are passive (指数 / ETF / 联接) and 69% active-equity. Active-equity `share_ratio` per row
has p25 / p50 / p75 = 0.62 / 1.02 / 1.63% of the company.

| period | funds in `fund_portfolio` | of which active-equity | proxy rows (public funds) | stocks with a public fund in top-10 | distinct public funds | stocks with an **active-equity** fund | distinct active-equity funds | listed A-shares | coverage |
|---|---|---|---|---|---|---|---|---|---|
| 2005-Q2 | 182 | 121 | 1,473 | 472 | 138 | 358 | 90 | 1,369 | 26% |
| 2005-Q4 | 209 | 128 | 1,656 | 505 | 167 | 423 | 106 | 1,358 | 31% |
| 2007-Q2 | 334 | 213 | 2,686 | 731 | 221 | 670 | 174 | 1,457 | 46% |
| 2008-Q4 | 456 | 210 | 2,968 | 762 | 253 | 677 | 169 | 1,605 | 42% |
| 2010-Q4 | 746 | 426 | 4,078 | 1,225 | 429 | 1,145 | 352 | 2,043 | 56% |
| 2012-Q4 | 1,390 | 557 | 3,314 | 1,218 | 441 | 1,045 | 351 | 2,475 | 42% |
| 2013-Q4 | 1,957 | 587 | 3,083 | 1,139 | 410 | 1,004 | 342 | 2,471 | 41% |
| 2015-Q4 | 3,614 | 937 | 3,440 | 1,573 | 573 | 1,301 | 433 | 2,811 | 46% |
| 2017-Q4 | 6,716 | 1,630 | 1,635 | 914 | 431 | 646 | 336 | 3,470 | 19% |
| 2019-Q4 | 8,699 | 2,563 | 1,844 | 1,034 | 420 | 591 | 323 | 3,760 | 16% |
| 2021-Q4 | 13,579 | 4,597 | 3,619 | 1,622 | 811 | 1,258 | 660 | 4,603 | 27% |
| 2023-Q4 | 19,114 | 6,724 | 5,051 | 2,410 | 900 | 1,843 | 741 | 5,096 | 36% |
| 2025-Q4 | 24,749 | 8,000 | 5,850 | 2,669 | 762 | 1,409 | 567 | 5,182 | 27% |
| 2026-Q1 | 25,415 | 8,142 | 5,411 | 2,628 | 818 | 1,545 | 583 | 5,193 | 30% |

Every quarter is in `results_data_check.json` (`per_quarter`). Gaps: Q1/Q3 before 2013, as
described above. There are no gaps in `fund_portfolio`. The last full proxy quarter is 2026-Q1;
2026-Q2 is partial (H1 reports were still being filed at the freeze). Coverage troughs at
16–19% of listed names in 2017–2019 and then recovers. That is consistent with funds
concentrating in large caps, where they are rarely top-10 holders. This pod did not test it.

## Usable quarter-end events (Q4)

Rule (fixed before looking at results). At each quarter-end E, take each company's latest
periodic report with `pub_date < E`. The company counts if that report lists an active-equity
fund among its top-10 and is ≤ 200 days old. An event is **usable** if ≥ 300 companies count.
`check.py` measures T from the first event of the last unbroken run to the price freeze
(2026-07-31).

* Usable: 82 of 86 events from 2005-03-31 on. The four misses are 2005-03, 2005-06, 2006-03 and
  2007-03, all Q1/Q2 events before 2008 that depend on a thin pre-03-31 annual-report set.
* Unbroken run: **2007-06-30 → 2026-06-30, 77 events, T = 19.09y**.
* Companies counted per event (min–max within the year): 343–824 (2007–2009), 508–1,434
  (2010–2017), 599–800 (2018–2020), 802–1,806 (2021–2026). Q1 events are the low end of each
  year.

## Data traps (for whoever builds the alpha pod)

1. **`fund_portfolio` is not holdings.** The file name suggests otherwise, but it is asset
   allocation only. Do not join it to stocks.
2. **The proxy's PIT clock is the company's report, not the fund's.** At Q1 events the snapshot
   is usually the Q3 report (≈ 6 months old). Pre-registration has to state how Q1 events are
   handled: either accept the stale snapshot or score only Q2–Q4 events.
3. **Pre-2013 is semi-annual.** The table has no Q1/Q3 十大股东 before 2013-Q1. Do not
   forward-fill an H1 snapshot as if it were a Q3 one.
4. **`证券投资基金` includes private funds and passive funds.** Exclude `私募` names. Index
   funds, ETFs and 联接 funds do not window-dress (23% of rows); drop them.
5. **Holder names carry a custodian prefix** (`中国银行股份有限公司-…证券投资基金`). Strip it,
   and strip the A/C class and (LOF) tags, before matching `fund_portfolio.name` (90% match).
6. **Republished reports.** Keep the first `pub_date` per (company, period).
7. **Censoring.** A fund holding 0.5% of a large cap never appears. The proxy is "an active fund
   is a top-10 holder", not "fund ownership %". The signal must be defined on that object.

## Method (reproducible)

```bash
# on fornax (data host; zc env python, no uv), from a deployed pod worktree
PYTHONPATH=src ~/miniconda3/envs/zc/bin/python research/pods/podAH_cn_fund_holdings/check.py
# anywhere: synthetic smoke test (same pipeline, tiny frame of the real schemas)
uv run python research/pods/podAH_cn_fund_holdings/check.py --synthetic
```

`check.py` writes `results_data_check.json` on fornax (~25 s) and `results_synthetic.json` in
`--synthetic` mode. Neither file declares a family or a verdict key: this pod charges no trials.

## If the PM admits the proxy: proposed pre-registration (k = 1)

**Mechanism.** Window dressing / "leaning for the tape": funds that report quarter-end holdings
and NAV push up the prices of names they already hold heavily on the last day(s) of the quarter.
The excess reverses in the first days of the next quarter. The buyers at the inflated close are
the ones who pay, and a long holder who sells into the close is paid. The evidence is Carhart,
Kaniel, Musto & Reed (2002, *JF* 57(2), "Leaning for the Tape"): quarter-end equity-fund NAVs show
an abnormal return on the order of tens of bp on the last day, mostly reversed the next day, larger at year-end
and in small, fund-concentrated stocks. SCOUT's CN pointer (EMR 2020) was not re-verified in
this pod.

**Single primary arm (sell-timing only, no shorting).** Keep the existing long-only CN sleeve.
For names whose latest PIT 十大股东 (published before E) shows an active-equity fund holder,
move any sell scheduled in [E+1, E+5] to the close of E, the last session of the quarter. Score
the daily return difference against the untimed sleeve under the full `cost_profile`, 100-share
lots and limit-lock untradable days. Score Q2–Q4 events only, so every snapshot is ≤ 1 quarter
old. With T = 19.1y, k = 1, the bar is **Sharpe ≥ 0.70** on the back half. The overlay earns on
≈ 4 short windows a year, so a published reversal of a few tens of bp per event is **unlikely to
clear 0.70 annualised**. A REJECT on `deflated_sharpe` is the modal outcome. If the PM wants
full fund-side holdings rather than the censored proxy, the cheaper first step is a separate
data-acquisition ticket: download `FUND_PORTFOLIO_STOCK` with the existing keyset downloader.
