# Fleet idea pool (seed for the PM's queue evolution)

Refreshed 2026-10-12 from a web scout (2024–2026 literature) + an internal ledger diagnosis;
weekly refresh 2026-10-19 (tick 15) added #14–#18; 2026-10-26 (tick 29) added #19–#20;
2026-11-02 (tick 42) added #21–#22; 2026-11-09 (tick 53) added #23; 2026-11-16 (tick 66) added #24.
2026-11-23 (tick 77): nothing new. 2026-11-30 (tick 91) added #25. 2026-12-07 (tick 105) added #26. 2026-12-14 (tick 116) added #27.
Admission still applies per ticket (CHARTER step 3). Magnitudes are as published, gross unless
noted. "Long history" = ≥10y reachable, which is what clears the DSR gate (92% of past deaths).

## Internal — prescriptions the project left untested (cheapest, run first)
| Idea | Why | Data |
|---|---|---|
| podI-v2 lockup avoid-screen, 500-name lot-feasible zz1000 + `book_e2e` | excess Sharpe 2.00 at 84 trials, dose-response ρ −0.84; execution gate never run (`docs/ideas/cn-lockup-expiry.md`) | cn_stock locked_shares 2010→ |
| qs-kuuy.9 tsmom re-judge with financing | 0 new trials, 53y; decides whether one confirmed sleeve exists | committed |
| qs-zj9f US fundamentals×PV, quarterly rebalance + buffer band | gross excess 0.61 @10bps killed by 11× turnover | EDGAR FSDS 2011→ |
| qs-zi3f pre-registered GBDT vs IC-weighted fundamentals (charge 6) | IC 0.65, excess +0.51 | EDGAR FSDS |
| qs-5acp macro-state cross-sectional ranking (inherit 25+ trials) | breadth lowers required IC by √N | npz to 06-29 |
| qs-6yn issuance → CVaR/tail hedge | only candidate aimed at the never-fired tail gate | in repo |

## External — new mechanisms (structural / forced flow first)
| # | Idea | Ref | Data | Note |
|---|---|---|---|---|
| 1 | CN commodity futures cross-sectional term-structure carry + basis momentum | Li-Liu-Zhao 2023 JCM (OOS SR 0.75, 1.08 crash-scaled); Curve Momentum in China JFM 2026 | cn_futures — needs ALL contract months | hedgers pay speculators; not TSMOM |
| 2 | CN predicted-ST exclusion on the zz1000 sleeve (+ ST-removal long leg) | 2020/2024 delisting rules | financials + earnings preannouncements + OHLCV | filter on existing sleeve |
| 9 | CN IC/IM futures basis roll-down vs CSI500/1000 TR | Cao et al. 2022 CFRI | cn_futures (IC 2015→, IM 2022→) | prices the sleeve's hedge cost too |
| 3 | Pension/balanced-fund month-end rebalancing, drift-signed (+ FX 4pm-fix variant) | Harvey-Mazzoleni-Melone 2025 NBER w33554 | US daily, HistData FX ticks | unconditional month-end must be ≈0 |
| 7 | CN earnings-preannouncement absence/timing, orthogonal to SUE | Johnson-So 2018 JFQA | jqdata | inherits podF/podL family trials (41) |
| 12 | (done) CN lockup — see podI-v2 | | | |
| 13 | CN fund quarter-end window-dressing reversal (sell-timing only) | EMR 2020 | needs fund top-10 holdings — check | |
| 4 | VRP term-structure spread, vega-neutral calendar, CN 50ETF/300 options | Andries et al. RoF 2025 | cn_options 2015→ | pure CN VRP already −0.22 |
| 8 | CN index-option day/night asymmetry as execution overlay for #4 | Muravyev-Ni 2020 JFE | cn_options (needs open) | not standalone |
| 10 | Gamma-conditioned end-of-day SPY momentum | Baltussen et al. 2021 JFE | options mirror (short) | decay documented |
| 11 | US cross-sectional end-of-day reversal | Baltussen-Da-Soebhag 2025 | 1-min US bars | long-only |
| 5/6 | Delta-hedged call writing / pre-earnings straddles | Zhan et al. 2022 RFS; Gao-Xing-Zhang 2018 | options mirror 85 names, 2023→ | evidence-horizon blocked |
| 14 | (done) UST pre-auction dip, 2/5/10y | Lou-Yan-Zhang 2013 RFS (SR ~1 gross, 0.9 net) | FRED CMT + fiscaldata auctions 1979→ | podAO REJECT: cost + post-2013 decay |
| 15 | UST month-end index extension | Hartley-Schwarz 2019 WP (SR ~1) | FRED CMT 1962→ | podAO: money real (OOS 0.52), extension dose wrong sign ⇒ qs-2ytu.29 reinvestment dose |
| 16 | (done) US dividend-month premium | Hartzmark-Solomon 2013 JFE (+37bp/mo) | eodhd div/US 2000→ incl. delisted | podAP REJECT: gone post-publication |
| 17 | Commodity-index roll front-running (GSCI/USO roll window) | Mou 2011; practitioner notes | needs US multi-maturity futures | DATA_GATED (see `us-commodity-carry.md`) |
| 18 | UST auction dose = primary-dealer take-down share | LYZ mechanism; NY Fed dealer data 2008→ | fiscaldata `primary_dealer_takedown` | REJECT(admission) tick 16: k=3 @17y breakeven 0.606 vs prior net ≈0.07 |
| 19 | (done) CN futures delivery-month natural-person forced exit (near−next spread, OI/ADV dose) | exchange rulebooks only; no published magnitude | cn_futures per-contract OI 2005→ | podAR prior 2005–13 (0 trials): net SR −0.41, dose t 1.49, gross 6bp vs ~17bp spread round trip ⇒ gate pod DENIED; OI exit is all-account roll, not retail |
| 20 | CN convertible-bond forced redemption → underlying selling pressure, avoid-screen on zz1000 sleeve | broker event studies (2020→, 75 events); no academic magnitude | needs CB master + conversion data — **absent on fornax** | DATA_GATED (jqdata pull stopped 2026-08) |
| 21 | FX 4pm-fix month-end equity-hedging flow: fade relative month-to-date equity in the 15:00–16:00 London hour (the un-run podZ/#3 variant) | Melvin-Prins 2015 JFM (10 ccy, 2004–12: β −0.0142, R² 0.03, ≈5bp gross per event) | `fx.ib_forex` 1h 2005→, `fx.histdata_m1q` 2007→ | REJECT(admission) tick 42: k=3 @10.7y scored breakeven 0.764, floor 0.614 vs PM prior net ≈0.2 (undecayed ≈0.9); scored half is all post-sample and post-2015 fix reform; needs ~80% of the published gross to survive |
| 22 | Mutual-fund forced-sale pressure (flows × predetermined holdings), +1–6 months | Wang 2026 arXiv 2605.30672 (US funds 2003–24; abstract gives no long-short magnitude) | needs fund-level stock holdings: no US contract in the catalog; CN `FUND_PORTFOLIO_STOCK` absent (podAH) | DATA_GATED |
| 23 | (done) Threshold-triggered 60/40 rebalancing, equity vs 10y (the un-run branch of #3) | Harvey-Mazzoleni-Melone, Jan 2026 version (Threshold + Calendar combined 1997–2023: SR 1.11 gross, ≈1 net, skew 5.23, 0.90 ex-2008/2020; no standalone threshold SR) | SPX TR + DGS10 1988→ | podAS prior 1988–2007 (0 trials): intercept t 0.77 over calendar + equity MTD, net 0.17, 2× cost −0.06 ⇒ gate pod DENIED; costs eat 58% of gross |
| 24 | Anomaly-Driven Demand (ADD): monthly change in a stock's net count of anomaly long-leg minus short-leg entries → mechanical factor-rebalancing price pressure, next month | Posselt-Kjær Mar 2026 WP (209 Chen-Zimmermann anomalies; +24bp/mo per 1σ, long-short SR 0.61 gross per secondary summaries; effect is all open-to-close; paper's sample period unverified) | needs a broad anomaly zoo on PIT US stocks: price/volume subset from bars, fundamentals only EDGAR FSDS 2011→ (≈15y) | REJECT(admission) tick 66: new family k=1 @15y breakeven 0.559, floor 0.409 vs PM prior net ≤0.3 (a change signal ⇒ ≈100% monthly turnover; a partial zoo dilutes the dose). Needs the paper's net SR ≥0.45 at our breadth before a re-look |
| 25 | Leveraged-ETF close rebalancing: LETF daily re-leveraging flow is a known function of the day's return ⇒ late-day continuation / next-open reversal in the underlying, dosed by LETF AUM × leverage | "Preying on Leveraged ETFs", arXiv 2608.03703 (Aug 2026; claims ≈$50bn peak-day US flow in 2026, concentrated at the close; **strategy magnitude not read**) | 1-min US bars + LETF AUM history (AUM source not in the catalog — check) | NOT ADMITTED (tick 91): same family as #10/#11 end-of-day momentum and the per-minute-intraday REJECTs — inherit those trials; needs the paper's net-of-cost number and a dose (AUM-scaled) test, not another EOD-momentum re-cut |
| 26 | VIX-futures ETP rebalancing pressure: leveraged/inverse VIX ETPs' daily leverage rebalancing + calendar roll is a mechanical function of the day's VX move and ETP AUM ("ETF futures gamma", EFG) ⇒ sign(EFG) predicts VX futures returns | Todorov, BIS WP 952 (2021; a search summary quotes SR 1.78 for the sign-of-EFG VX trade — **paper not read, cost treatment and sample unverified**, and the Feb-2018 XIV wipe-out cut the ETP AUM that drives the dose) | per-contract VX futures + VIX ETP AUM/shares history — neither is in the data catalog (`vix` appears only as an index level) | NOT ADMITTED (tick 105): DATA_GATED, and it is the futures-side sibling of #25 (LETF close flow) and #17 (roll front-running); short-vol exposure is data-blocked already. Needs a data contract + the paper's post-2018 net number before a ticket |
| 27 | Market-wide dividend-payment price pressure: aggregate dividend dollars paid on a day are known in advance and partly reinvested ⇒ higher market return on high-payment days, dosed by payout size | Hartzmark-Solomon, "Predictable Price Pressure" (NBER w30688; AER 2025 per search results; a search summary quotes a price multiplier ≈1.9 — **paper not read; no strategy Sharpe, sample or cost number found**) | eodhd div/US 2000→ incl. delisted (pay dates + amounts) + SPY/ES bars | NOT ADMITTED (tick 116): a single-asset market-timing signal ⇒ inherits the calendar-dummy / macro-return-timing trials (count needs the canonical ledger, fornax down); sibling of the dead #16 dividend-month premium and of #15/qs-2ytu.29 reinvestment dose. Needs the paper's post-publication net number and a payout-dose test (not a pay-day dummy) before a ticket |

**Do not re-run** (ledger REJECTs): pairs/cointegration, TSMOM variants, calendar dummies, static
factor zoos, per-minute intraday, macro return timing, CN margin flow / dragon-tiger list / shareholder count
/ index add-delete / call auction / futures member rank, preannouncement drift (podF/F2/L, closed
at 41 trials), overnight-ETF variants, crypto-only, dividend-month premium (podAP, incl. yield/universe re-cuts),
UST auction-dip timing (podAO), threshold-rebalancing band re-cuts (podAS). **Short-vol** is data-blocked (US options
history = purchase decision qs-knh4; Deribit archive 75 days vs ~9.5y needed).
