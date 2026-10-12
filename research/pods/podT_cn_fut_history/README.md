# Pod T — CN commodity futures contract-level history before 2016: does it exist? (qs-2ytu.6)

**ZERO-TRIAL data probe.** No backtest, no `run_experiment`, no ledger rows, **0 trials charged**.
Follow-up of qs-2ytu.2 `REJECT(admission)`, whose death cause was history length
("cn_futures holds 55 品种 2016→2026 = 10.5y") rather than signal.

## Answer in one paragraph

**Yes — and it was already on fornax.** The jqdata archive `~/dataset/cn_futures/daily/` holds
**every listed delivery month** of every DCE / SHFE / ZCE commodity contract from **2005-01-04**
(the downloader's start date) to the 2026-07-31 freeze: 87 commodity varieties, 9,706 commodity contract
files, OHLCV + `money` + **open interest** + limit band + `pre_close`. Zero contracts expiring
2005–2015 are missing a file; zero calendar-gap sessions except FU (13) and WR (25), both
during dead-market spells. **Settlement is recoverable** for every session but a contract's last:
jqdata's futures `pre_close` is the previous **settle**, not the previous close (measured below).
The "2016→2026, 10.5y" figure is an artefact of how the data layer *describes and loads* the
archive — `config/data_contracts/xa_cn_futures.yaml` declares `coverage.start: '2016-01-01'`
and covers only the 8888/9999 continuous files, and `cn_futures_panel(since="2016-01-01")`
truncates by default — not of what the archive holds.

**Headline:** 25 品种 lineages have ≥ 15y of contract-level curve data and are alive at the
freeze; 19 of them were also *tradable* (≥ 2 live contracts and ≥ ¥1亿 median daily turnover)
on ≥ 90% of the last 15 years' sessions (17 at podK's ¥10亿 floor). The cross-section width
that a carry book actually trades — curve ∧ liquid on the median day — is **≥ 20 from 2010**
(¥1亿 floor; 16.6y) / **2011** (¥10亿; 15.6y), and **≥ 10 from 2006** (¥1亿; 20.6y).

**DATA DECISION: rule met ⇒ recommend re-opening the carry pod with k = 14 inherited** — but
read the admission arithmetic in [Decision](#data-decision) before launching: the data question
is closed, the signal question is still marginal.

## What was inventoried

| place on fornax | CN commodity futures? | notes |
|---|---|---|
| `~/dataset/cn_futures/daily/` | **yes — per contract** | 10,579 files = 9,706 commodity contracts + 683 CCFX financial + 190 synthetic 8888/9999 copies; jqdata `get_price`, fields open/close/high/low/volume/money/open_interest/high_limit/low_limit/pre_close; every file padded with NaN rows to the full 2005-01-04→2026-07-31 calendar (5,242 rows; 5,240 in 6% of a 400-file sample) |
| `~/dataset/cn_futures/continuous/` | yes — synthetic | 190 files, `<VAR>8888` (main, spliced with the roll gap — do not use for returns, see podK) and `<VAR>9999` (index); also from 2005-01-04 |
| `~/dataset/cn_futures/member_rank/` | yes — seat rankings | `member_rank_2005..2026.parquet` (podK's member-flow layer) |
| `~/dataset/cn_futures/meta/securities.parquet` | yes — contract master | 10,579 rows (same split): code, listing `start_date`, last-trade `end_date`, exch, variety |
| `~/dataset/commodities/` | no | World-Bank-style global spot series (`COPPER`, `BRENT`, …), not CN exchange contracts |
| `~/workspace/zc/data_lake/raw/` | no | `deribit_options`, `edgar`, `eodhd`, `histdata`, `ib` (forex), `northbound` — no CN futures vendor |
| `~/dataset/downloader/dl_futures.py` | provenance | the download script: `START = "2005-01-01"`, all contracts in `get_all_securities(["futures"])` |

The archive's 2005-01-04 start is a **download-start censor**, not the market's: meta lists
e.g. `A0501.XDCE` from 2003-07-15, but no request was made before 2005-01-01. The ticket asks
for 2005+, so the censor does not bind.

## Method (reproducible)

`inventory.py` (this dir) reads the archive through `quant.data.cn_ashare.cn_archive_root()`
(no hand-built dataset path; `tests/data/test_layer_discipline.py` green) and writes
`inventory_cn_futures.json`. CCFX (index / bond futures) are excluded — different carry
mechanism, and `cn_zz1000_futures_hedge` already owns them.

```bash
# on fornax (data host; zc env python, no uv)
FORNAX_DATASET=~/dataset PYTHONPATH=src ~/miniconda3/envs/zc/bin/python \
    research/pods/podT_cn_fut_history/inventory.py          # ~3 min, writes the JSON
# anywhere: re-render the tables below from the committed JSON
uv run python research/pods/podT_cn_fut_history/inventory.py --render
```

Definitions used in the tables:

* **traded row** = `close` not NaN (the NaN padding is dropped first — see traps).
* **live contract** = a traded row with `volume > 0` **and** `open_interest > 0`.
* **curve** on a session = the 品种 has ≥ 2 live contracts — the minimum a term-structure carry
  signal needs.
* **turnover floor** = trailing-250-session median of the 品种's summed daily `money`
  (¥1亿 = 1e8 relaxed "tradable at < $0.5M"; ¥10亿 = podK's PIT screen). The first ~125
  sessions are warm-up, which is why 2005 shows width 0 under the turnover floors.
* **lineage** = a 品种 chained across an exchange re-specification of the same underlying:
  ME→MA (methanol), TC→ZC (thermal coal), WS→WH (strong wheat), WT→PM (hard → common wheat),
  ER→RI (early indica rice), RO→OI (rapeseed oil). A carry book must chain these or it loses
  their pre-re-code history.
* **15y window** = 2011-07-31 → 2026-07-31 (the cn_futures freeze).

## Coverage per 品种 (every commodity variety first traded before 2016)

| 品种 | exch | lineage | first traded | contracts traded pre-2016 / expired 2005-15 in meta / of those, no data | delivery months pre-2016 | gap sessions | ≥2 live contracts (pre-2016) | OI present | settle recoverable | median turnover 2005-15 (¥m) | lineage 15y share: curve ∧ ≥¥1亿 / ≥¥10亿 |
|---|---|---|---|---|---|---|---|---|---|---|---|
| A | XDCE | A | 2005-01-04 | 75 / 66 / 0 | 1,3,5,7,9,11 | 0 | 100% | 100% | 100% | 7,825 | 100% / 100% |
| B | XDCE | B | 2005-01-04 | 71 / 65 / 0 | 1,3,5,7,9,11 | 0 | 86% | 100% | 100% | 3 | 54% / 54% |
| C | XDCE | C | 2005-01-04 | 72 / 66 / 0 | 1,3,5,7,9,11 | 0 | 100% | 100% | 100% | 3,701 | 100% / 100% |
| M | XDCE | M | 2005-01-04 | 95 / 87 / 0 | 1,3,5,7,8,9,11,12 | 0 | 100% | 100% | 100% | 26,371 | 100% / 100% |
| AL | XSGE | AL | 2005-01-04 | 144 / 132 / 0 | all 12 | 0 | 100% | 100% | 100% | 4,314 | 100% / 100% |
| CU | XSGE | CU | 2005-01-04 | 144 / 132 / 0 | all 12 | 0 | 100% | 100% | 100% | 84,345 | 100% / 100% |
| FU | XSGE | FU | 2005-01-04 | 131 / 121 / 0 | all 12 | 13 | 80% | 100% | 100% | 2,189 | 54% / 52% |
| RU | XSGE | RU | 2005-01-04 | 120 / 110 / 0 | 1,3,4,5,6,7,8,9,10,11 | 0 | 100% | 100% | 100% | 77,192 | 100% / 100% |
| CF | XZCE | CF | 2005-01-04 | 83 / 77 / 0 | 1,3,4,5,6,7,8,9,10,11,12 | 0 | 100% | 100% | 100% | 6,018 | 100% / 100% |
| GN | XZCE | GN | 2005-01-04 | 32 / 32 / 0 | 1,3,5,7,9,11 | 0 | 0% | 100% | 100% | 0 | 0% / 0% |
| WS | XZCE | WH | 2005-01-04 | 51 / 51 / 0 | 1,3,5,7,9,11 | 0 | 98% | 100% | 100% | 1,901 | 37% / 8% |
| WT | XZCE | PM | 2005-01-04 | 48 / 48 / 0 | 1,3,5,7,9,11 | 0 | 96% | 100% | 100% | 5 | 0% / 0% |
| SR | XZCE | SR | 2006-01-06 | 67 / 58 / 0 | 1,3,5,7,9,11 | 0 | 100% | 100% | 100% | 44,235 | 100% / 100% |
| Y | XDCE | Y | 2006-01-09 | 87 / 79 / 0 | 1,3,5,7,8,9,11,12 | 0 | 100% | 100% | 100% | 38,462 | 100% / 100% |
| TA | XZCE | TA | 2006-12-18 | 119 / 107 / 0 | all 12 | 0 | 100% | 100% | 100% | 21,945 | 100% / 100% |
| ZN | XSGE | ZN | 2007-03-26 | 114 / 102 / 0 | all 12 | 0 | 100% | 100% | 100% | 16,955 | 100% / 100% |
| RO | XZCE | OI | 2007-06-08 | 36 / 36 / 0 | 1,3,5,7,9,11 | 0 | 96% | 100% | 100% | 1,816 | 99% / 97% |
| L | XDCE | L | 2007-07-31 | 111 / 99 / 0 | all 12 | 0 | 100% | 100% | 100% | 26,248 | 100% / 100% |
| P | XDCE | P | 2007-10-29 | 108 / 96 / 0 | all 12 | 0 | 100% | 100% | 100% | 23,218 | 100% / 100% |
| AU | XSGE | AU | 2008-01-09 | 99 / 91 / 0 | all 12 | 0 | 100% | 100% | 100% | 13,912 | 100% / 100% |
| RB | XSGE | RB | 2009-03-27 | 88 / 76 / 0 | all 12 | 0 | 100% | 100% | 100% | 65,978 | 100% / 100% |
| WR | XSGE | WR | 2009-03-27 | 88 / 76 / 0 | all 12 | 25 | 47% | 100% | 100% | 0 | 0% / 0% |
| ER | XZCE | RI | 2009-04-20 | 23 / 23 / 0 | 1,3,5,7,9,11 | 0 | 92% | 100% | 100% | 711 | 18% / 2% |
| V | XDCE | V | 2009-05-25 | 88 / 76 / 0 | all 12 | 0 | 100% | 100% | 100% | 971 | 100% / 76% |
| PB | XSGE | PB | 2011-03-24 | 64 / 52 / 0 | all 12 | 0 | 100% | 100% | 100% | 302 | 99% / 65% |
| J | XDCE | J | 2011-04-15 | 64 / 52 / 0 | all 12 | 0 | 100% | 100% | 100% | 23,276 | 99% / 99% |
| ME | XZCE | MA | 2011-10-28 | 39 / 39 / 0 | all 12 | 0 | 93% | 100% | 100% | 3,465 | 95% / 91% |
| PM | XZCE | PM | 2012-01-17 | 24 / 18 / 0 | 1,3,5,7,9,11 | 0 | 22% | 100% | 100% | 0 | 0% / 0% |
| AG | XSGE | AG | 2012-05-10 | 52 / 40 / 0 | all 12 | 0 | 100% | 100% | 100% | 50,332 | 92% / 92% |
| OI | XZCE | OI | 2012-07-16 | 21 / 15 / 0 | 1,3,5,7,9,11 | 0 | 87% | 100% | 100% | 3,888 | 99% / 97% |
| RI | XZCE | RI | 2012-07-24 | 21 / 15 / 0 | 1,3,5,7,9,11 | 0 | 71% | 100% | 100% | 17 | 18% / 2% |
| WH | XZCE | WH | 2012-07-24 | 21 / 15 / 0 | 1,3,5,7,9,11 | 0 | 94% | 100% | 100% | 248 | 37% / 8% |
| FG | XZCE | FG | 2012-12-03 | 46 / 34 / 0 | all 12 | 0 | 100% | 100% | 100% | 11,674 | 88% / 88% |
| RM | XZCE | RM | 2012-12-28 | 26 / 19 / 0 | 1,3,5,7,8,9,11 | 0 | 100% | 100% | 100% | 44,365 | 87% / 87% |
| RS | XZCE | RS | 2012-12-28 | 16 / 12 / 0 | 7,8,9,11 | 0 | 44% | 100% | 100% | 2 | 1% / 0% |
| JM | XDCE | JM | 2013-03-22 | 42 / 30 / 0 | all 12 | 0 | 100% | 100% | 100% | 13,428 | 86% / 86% |
| TC | XZCE | ZC | 2013-09-26 | 29 / 25 / 0 | all 12 | 0 | 92% | 100% | 100% | 2,453 | 55% / 51% |
| BU | XSGE | BU | 2013-10-09 | 35 / 23 / 0 | all 12 | 0 | 94% | 100% | 100% | 816 | 79% / 72% |
| I | XDCE | I | 2013-10-18 | 34 / 22 / 0 | all 12 | 0 | 100% | 100% | 100% | 58,026 | 82% / 82% |
| JD | XDCE | JD | 2013-11-08 | 28 / 18 / 0 | 1,2,3,4,5,6,9,10,11,12 | 0 | 100% | 100% | 100% | 5,711 | 82% / 82% |
| JR | XZCE | JR | 2013-11-18 | 17 / 11 / 0 | 1,3,5,7,9,11 | 0 | 24% | 100% | 100% | 0 | 0% / 0% |
| BB | XDCE | BB | 2013-12-06 | 33 / 21 / 0 | all 12 | 0 | 81% | 100% | 100% | 999 | 8% / 7% |
| FB | XDCE | FB | 2013-12-06 | 33 / 21 / 0 | all 12 | 0 | 88% | 100% | 100% | 240 | 7% / 5% |
| PP | XDCE | PP | 2014-02-28 | 32 / 20 / 0 | all 12 | 0 | 100% | 100% | 100% | 19,383 | 80% / 80% |
| HC | XSGE | HC | 2014-03-21 | 30 / 18 / 0 | all 12 | 0 | 98% | 100% | 100% | 286 | 79% / 67% |
| MA | XZCE | MA | 2014-06-17 | 19 / 7 / 0 | all 12 | 0 | 89% | 100% | 100% | 32,205 | 95% / 91% |
| LR | XZCE | LR | 2014-07-08 | 13 / 7 / 0 | 1,3,5,7,9,11 | 0 | 28% | 100% | 100% | 0 | 0% / 0% |
| SF | XZCE | SF | 2014-08-08 | 26 / 14 / 0 | all 12 | 0 | 42% | 100% | 100% | 1 | 61% / 57% |
| SM | XZCE | SM | 2014-08-08 | 26 / 14 / 0 | all 12 | 0 | 38% | 100% | 100% | 1 | 63% / 61% |
| CS | XDCE | CS | 2014-12-19 | 11 / 5 / 0 | 1,3,5,7,9,11 | 0 | 100% | 100% | 100% | 852 | 74% / 70% |
| NI | XSGE | NI | 2015-03-27 | 18 / 6 / 0 | all 12 | 0 | 100% | 100% | 100% | 53,021 | 72% / 72% |
| SN | XSGE | SN | 2015-03-27 | 18 / 6 / 0 | all 12 | 0 | 95% | 100% | 100% | 250 | 72% / 67% |
| ZC | XZCE | ZC | 2015-05-18 | 8 / 0 / 0 | 5,6,7,8,9,10,11,12 | 0 | 56% | 100% | 100% | 16 | 55% / 51% |

Reading the table: "contracts traded pre-2016" counts every contract with a traded row before
2016 (it includes contracts expiring in 2016); "expired 2005-15 in meta" is the contract master's
count of contracts whose last trade date falls in 2005–2015; the third number — contracts the
master lists in that window but the archive has no traded row for — is **0 for every 品种**.
"Delivery months" are the months *listed by the exchange* (DCE soybean / corn really are odd
months only; SHFE metals really are all 12). `open_interest` is present on 100% of pre-2016
traded rows for every 品种; `pre_close` (→ settle) on ≥ 99.5%.

### Lineages with ≥ 15y (first traded ≤ 2011-07-31)

Share of the 15y window's sessions on which the lineage had a curve, and a curve while clearing
each turnover floor:

| lineage | members | first traded | alive 2026-07 | 15y share curve | curve ∧ ≥¥1亿 | curve ∧ ≥¥10亿 |
|---|---|---|---|---|---|---|
| A.XDCE | A | 2005-01-04 | yes | 100% | 100% | 100% |
| B.XDCE | B | 2005-01-04 | yes | 83% | 54% | 54% |
| C.XDCE | C | 2005-01-04 | yes | 100% | 100% | 100% |
| M.XDCE | M | 2005-01-04 | yes | 100% | 100% | 100% |
| AL.XSGE | AL | 2005-01-04 | yes | 100% | 100% | 100% |
| CU.XSGE | CU | 2005-01-04 | yes | 100% | 100% | 100% |
| FU.XSGE | FU | 2005-01-04 | yes | 71% | 54% | 52% |
| RU.XSGE | RU | 2005-01-04 | yes | 100% | 100% | 100% |
| CF.XZCE | CF | 2005-01-04 | yes | 100% | 100% | 100% |
| GN.XZCE | GN | 2005-01-04 | no | 0% | 0% | 0% |
| PM.XZCE | PM+WT | 2005-01-04 | yes | 14% | 0% | 0% |
| WH.XZCE | WH+WS | 2005-01-04 | yes | 61% | 37% | 8% |
| SR.XZCE | SR | 2006-01-06 | yes | 100% | 100% | 100% |
| Y.XDCE | Y | 2006-01-09 | yes | 100% | 100% | 100% |
| TA.XZCE | TA | 2006-12-18 | yes | 100% | 100% | 100% |
| ZN.XSGE | ZN | 2007-03-26 | yes | 100% | 100% | 100% |
| OI.XZCE | OI+RO | 2007-06-08 | yes | 100% | 99% | 97% |
| L.XDCE | L | 2007-07-31 | yes | 100% | 100% | 100% |
| P.XDCE | P | 2007-10-29 | yes | 100% | 100% | 100% |
| AU.XSGE | AU | 2008-01-09 | yes | 100% | 100% | 100% |
| RB.XSGE | RB | 2009-03-27 | yes | 100% | 100% | 100% |
| WR.XSGE | WR | 2009-03-27 | yes | 36% | 0% | 0% |
| RI.XZCE | ER+RI | 2009-04-20 | yes | 28% | 18% | 2% |
| V.XDCE | V | 2009-05-25 | yes | 100% | 100% | 76% |
| PB.XSGE | PB | 2011-03-24 | yes | 100% | 99% | 65% |
| J.XDCE | J | 2011-04-15 | yes | 100% | 99% | 99% |

Dead or near-dead for long stretches of the window: **B** (豆二), **FU** (燃料油, a curve on
only 71% of the window), **WH/WS** (强麦), **PM/WT** (普麦/硬麦), **WR** (线材), **RI/ER** (早籼稻) — they
have the *data* but not the *market*. **GN** (绿豆) died in 2010.

### Cross-section width per year (median session)

Number of lineages with a curve, and with a curve while clearing each floor — what a
cross-sectional carry book can actually rank on a given day (late listings such as AG, MA, FG,
RM, I, JM fill in as the early dead ones drop out):

| year | 2005 | 2006 | 2007 | 2008 | 2009 | 2010 | 2011 | 2012 | 2013 | 2014 | 2015 | 2016 | 2017 | 2018 | 2019 | 2020 | 2021 | 2022 | 2023 | 2024 | 2025 | 2026 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| curve | 11 | 13 | 16 | 19 | 23 | 23 | 24 | 25 | 29 | 36 | 37 | 37 | 37 | 40 | 46 | 53 | 57 | 56 | 58 | 64 | 69 | 73 |
| curve ∧ ≥¥1亿 | 0 | 10 | 12 | 16 | 17 | 21 | 20 | 22 | 23 | 32 | 32 | 34 | 36 | 37 | 41 | 49 | 53 | 54 | 55 | 61 | 63 | 68 |
| curve ∧ ≥¥10亿 | 0 | 9 | 10 | 14 | 17 | 18 | 20 | 20 | 21 | 27 | 27 | 30 | 34 | 36 | 41 | 47 | 53 | 52 | 53 | 59 | 62 | 65 |

## Settlement: recoverable, and measured rather than asserted

The archive has no `settle` column. jqdata's futures `pre_close` is the **previous settlement**:

* the exchange limit band (`high_limit`, `low_limit`) is centred on `pre_close` (within 0.2%) on
  a median 100% of sessions across one mid-life contract per 品种 (53 品种; ≥ 95% in 46 of them;
  `settlement_evidence` in the JSON) — exchanges set the band around the prior settle. The
  exceptions are dirty limit fields, not a different `pre_close` meaning (trap 8);
* on ten liquid contracts spanning 2006–2015 and all three exchanges (C0609, C1009, C1505,
  M0809, CU0805, CU1405, SR0709, CF1109, RB1201, TA1309), `settle(t) := pre_close(t+1)` sits
  a median **0–4 bp** from the day's VWAP (`money / (volume × multiplier)` — the DCE/SHFE/ZCE
  settlement rule is a volume-weighted price), while `close` sits **8–43 bp** from it;
  `settle == close` on only 1–16% of traded days.

So a settle-based carry is buildable for every session but each contract's last.

## audit_bars / audit_universe on a sample

300 pre-2016 commodity contracts drawn with `seed=0` (`meta.end_date` in 2005-03 … 2015-12),
keyed **`cn.futures.<CODE>.<EXCH>`** (e.g. `cn.futures.CU1405.XSGE`).

| audit run | n | OK | WARN | FAIL | what drives it |
|---|---|---|---|---|---|
| `audit_universe`, equity defaults, all traded rows | 300 | 0 | 0 | 300 | `sample_size` FAIL on all 300 (a contract lives ~1y < the 2y equity floor); `ohlc_sanity` FAIL 150; `constant_series` FAIL 4 |
| `audit_bars`, contract-lifetime floor (`min_years_fail=0.1`, `warn=0.5`), all traded rows | 300 | 36 | 110 | 154 | `ohlc_sanity` FAIL 150 — **5,094 of the 5,095 OHLC violations are on zero-volume rows** |
| same, **volume > 0 rows only** (contracts with ≥ 30 such rows) | 273 | 134 | 138 | **1** | 1 FAIL = `Y0607.XDCE`, one OHLC violation; WARNs = `quote_bounce` 124 (thin deferred months), `sample_size` 24 |
| basket checks | — | — | — | — | `universe_size` OK (300), `survivorship` OK (253 series terminate early — expiries) |

**Pass rate (non-FAIL) on traded rows: 272 / 273 = 99.6%.** The data is clean where it trades;
everything the audit flags is the zero-volume convention below.

## Data traps (for whoever re-opens carry)

1. **NaN padding.** Every contract file is padded to the full 2005-01-04 → 2026-07-31 calendar
   (5,242 rows). Drop `close.isna()` rows before anything that reads span, first/last date or
   liveness — otherwise every contract "spans 21.5y" and `audit_universe`'s survivorship check
   measures the storage policy (qs-g8ml's lesson, same archive family).
2. **Zero-volume rows are not prices.** On an untraded day jqdata stamps
   `open = high = low = pre_close` (yesterday's settle) and `close` = the exchange-set settle of
   the untraded month — so `close` falls outside a degenerate `[low, high]` and that is where
   5,094 of the 5,095 sampled OHLC violations live. 3% (CU) to 74% (WR) of a 品种's pre-2016
   traded rows are zero-volume, concentrated in deferred months. A carry signal that
   reads the curve off those rows is reading points nobody traded: mask to
   `volume > 0 & open_interest > 0` (as `curve` does here).
3. **No `settle` column** — use `pre_close.shift(-1)` within a contract (see above).
4. **Symbol keys.** Use `cn.futures.<CODE>.<EXCH>`; `Symbol.parse` splits on the first two dots
   only, so the jqdata exchange suffix (`.XDCE/.XSGE/.XZCE/.XINE/.GFEX`) stays in `code` and the
   key round-trips to the file name. This is the futures twin of the `.XSHG/.XSHE` trap: do not
   strip the suffix, and do not key futures as `cn.stock.*` (that would pull the A-share market
   yaml and calendar). There is no `config/markets/cn_futures.yaml`, so `audit_bars`'
   `calendar_gaps` check is skipped by construction; the gap-session census above replaces it.
5. **Per-contract audits need a contract-lifetime floor.** The equity default
   (`min_years_fail=2.0`) FAILs every single contract; pass `min_years_fail≈0.1` or audit the
   spliced series instead.
6. **Exchange re-codes** (ME→MA, TC→ZC, WS→WH, WT→PM, ER→RI, RO→OI): chain them or lose the
   pre-re-code years of methanol, rapeseed oil, wheat and rice.
7. **Do not use `<VAR>8888`** for returns (spliced roll gap, systematically against carry —
   podK's README); build the curve from the per-contract files.
8. **Limit-band fields are dirty before 2016** (all commodity contracts, traded rows): SHFE
   1.9% of pre-2016 rows have a band not centred on `pre_close` and 2.2% a `close` outside the
   stated band; ZCE 4.1% carry placeholder limits (`high_limit` ≈ 1.07e9 / `low_limit` ≤ 1);
   DCE ≤ 0.6%. From 2016 on, all exchanges are ≤ 0.02%. A limit-lock filter ("涨跌停锁死日不可
   成交") must rebuild the band from `pre_close` × the exchange limit % for the pre-2016 years
   instead of trusting `high_limit` / `low_limit`.
9. **Where "2016" came from:** `config/data_contracts/xa_cn_futures.yaml` (`coverage.start:
   '2016-01-01'`, path = continuous files only, "55 liquid products"),
   `docs/deep/data-warehouse.md` (same row) and `cn_futures_panel(since="2016-01-01")` /
   `research/cn_fut_carry_round2.py` (default since). `research/data_status.md` already shows
   the true 2005-01-04 span. Correcting the contract is out of this ticket's scope — flagged for
   the PM.

## Acquisition (only needed for pre-2005, which the ticket does not ask for)

Nothing needs to be bought: 2005-01-04 → 2026-07-31 is on disk. For completeness (desk notes,
not verified this session, no accounts or keys created): the archive's own start is the
downloader's `START`, so whether the jqdata licence reaches before 2005 is untested — a single
`get_price` call with an earlier start on an existing licence would answer it at zero cost.
The exchanges publish historical daily statistics on their websites (and akshare/Tushare wrap
those), but before 2005 the commodity cross-section is the 12 lineages already present on
2005-01-04 (A, B, C, M, CU, AL, RU, FU, CF, GN, WS, WT — several thin), so extending earlier
would add little usable width. **Not worth pursuing.**

## DATA DECISION

Ticket rule: *if ≥ 15y across ≥ 20 品种 is reachable ⇒ re-open carry with k = 14 inherited.*

| reading of "≥ 15y across ≥ 20 品种" | count | rule |
|---|---|---|
| contract-level data with a curve by 2011-07-31, alive at freeze | **25** lineages | met |
| …and first ≥ ¥1亿 / ≥ ¥10亿 turnover by 2011-07-31 | 23 / 20 | met / met |
| …tradable (curve ∧ ≥ ¥1亿) on ≥ 90% of the 15y window | 19 | one short |
| …tradable (curve ∧ ≥ ¥10亿) on ≥ 90% of the 15y window | 17 | not met |
| cross-section width ≥ 20 (curve ∧ ≥ ¥1亿), median session | from 2010 → **16.6y** | met |
| cross-section width ≥ 20 (curve ∧ ≥ ¥10亿), median session | from 2011 → **15.6y** | met |

For a *cross-sectional* book the relevant reading is the width one (the names ranked on a given
day, not a fixed 20 surviving throughout), and both width readings clear 15y. **Rule met ⇒
recommend re-opening the carry pod with k = 14 inherited.**

`breakeven_sharpe(14, T·252)` from `quant.experiment.stats` (all in the JSON):

| history T | start (rule) | breakeven @ k=14 | CHARTER admit floor (breakeven − 0.15) |
|---|---|---|---|
| 10.5y | 2016 (qs-2ytu.2's assumption) | 1.045 | 0.895 |
| 15.6y | 2011, width ≥ 20 @ ¥10亿 | 0.858 | 0.708 |
| 16.6y | 2010, width ≥ 20 @ ¥1亿 | 0.831 | 0.681 |
| 18.6y | 2008, width ≥ 15 @ ¥1亿 | 0.785 | 0.635 |
| 20.6y | 2006, width ≥ 10 @ ¥1亿 | **0.746** | **0.596** |

Against the priors in qs-2ytu.2's notes — literature OOS **0.75 gross** (Li–Liu–Zhao, 2005–2020)
and the in-house full-window `cn_fut_carry` ledger row **0.66** (`cnfut2hist05`, 2015-09 → 2026-07):

* the re-open is **admissible only with a 2006–2008 start** (prior 0.66 ≥ floor 0.596–0.635);
  a ≥ 20-wide start (2010/2011) puts the floor at 0.68–0.71, above the in-house prior;
* the early years are thin (10–16 tradable names), so terciles hold 3–5 names a leg —
  noisier, but that is the sample the literature effect was estimated on;
* even at 20.6y the bar (0.746, or **0.753 at k = 15** once the re-open charges its own arm;
  `minimum_gate_length(15, 0.75)` = 20.75y ≈ the entire archive) sits *on* the gross literature
  effect. Expect a marginal result; a REJECT on `deflated_sharpe` is the modal outcome.

## What I would do next

1. **Re-open carry as ONE pre-registered arm, k = 15** (14 inherited + 1): curve built from
   per-contract files, `volume > 0 & OI > 0` rows only, settle-based annualised roll yield between
   the two most-OI contracts, lineages chained, PIT ¥1亿 liquidity screen, CCFX excluded, start
   **2006-01** fixed in the README *before* the run, full `cost_profile` + 1 tick + roll legs,
   limit-locked days untradable. No start-date or floor sweep after seeing results without
   charging it.
2. **Fix the data layer's self-description** (separate eng ticket, not this one):
   `xa_cn_futures.yaml` coverage → 2005-01-04, add a per-contract dataset contract
   (`cn_futures/daily/{contract}.parquet`, with the zero-volume and `pre_close`=settle semantics
   written into it), and a `cn_futures_contracts()` accessor in `quant.data.crossasset` so the
   next pod does not re-derive the curve from a glob. That 10.5y misreading cost one admission.
