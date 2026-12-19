## 2026-08-23 · macroflow: global liquidity / fund-flow data axis + lightweight ML predictability health check (#709)

- **New**: `quant.data.macro` grows a **global liquidity axis**: 32 free, key-less series enter the
  catalog (Fed balance sheet WALCL/TGA/RRP/reserves, US/EU/China/Japan M1-M2, ECB/BoJ assets,
  SOFR/EFFR/IORB/SONIA/ECB DFR, HY/IG OAS, MOVE, total stablecoin market cap, OKX futures OI/volume,
  and a stitched series of Polymarket's probability of a cut at the next FOMC). New `MacroSource`s:
  DBnomics (ECB BSI / IMF IFS), Eastmoney (China M0/M1/M2, full history from 2008), DefiLlama, OKX
  rubik, Polymarket; `FredCsvMacroSource` is wired into the default composite chain. Contract:
  `config/data_contracts/macro_flow.yaml`. Before this the repo had **nothing at all** on this axis.
- **Change (PIT contract)**: `MacroSeries` gains `freq` / `pub_lag_bdays` / `group` / `country`;
  `macro_pit_panel(lags=)` supports **per-column publication lags**, and `MacroProvider` reads them
  from the catalog by default. Monthly M2 used to share the 1-business-day lag of daily rates, which
  is implicit look-ahead; each series is now aligned to its own publication cadence (M2 20 bd, NBS
  25 bd, etc.).
- **New**: `quant.macroflow`: 40 causal features (net liquidity, global M2 in USD, SOFR-IORB,
  credit/vol z-scores, stablecoin and OI changes, prediction markets), 7 forward targets, three
  models (ridge / LightGBM / small MLP) behind one `fit_predict` seam, rolling year-block OOS
  (purge=horizon), CLI `quant macroflow refresh|train|report`, and a web monitoring page
  `/reports/macroflow` (60-second polling).
- **Verdict (REJECT is a deliverable)**: 21 combinations (3 models x 7 targets), rolling OOS,
  2003->2026, 15 OOS years. All seven return-type targets have negative R^2 and non-overlapping IC
  within +/-0.11; the gate e2e (`research/macroflow_gate_e2e.py`, family `macroflow_ml_timing`,
  n_trials=21) is **12/12 REJECT and every leg underperforms its own buy-and-hold** (SPX
  0.58/0.52/0.38 vs BH 0.73). The only stable result is the non-tradable control `spx_fwd_rv` (IC
  +0.29 to +0.40, same sign in 80-100% of years): the **fourth independent replication of "macro =
  a cross-market volatility law, not a return-timing signal"**, this time with an entirely new
  liquidity axis. Details in `research/macroflow/report.md` (#709).
- **Fix**: Yahoo `^TNX`/`^IRX` now print percentages directly (4.72). The old x10 conversion
  (`yahoo_scale=0.1`) wrote 0.47 into the 2026-07 tail of UST10Y/30Y/3M after the EODHD subscription
  lapsed; scale is now 1.0, the polluted rows are cleared and the tail re-pulled.
- **Fix**: on macOS, LightGBM and torch each bundle a libomp, so fitting an MLP after a LightGBM fit
  in the same process deadlocks (a whole training round went >10 minutes with no output, while a
  standalone MLP fit takes 0.08 s). The CPU path now pins `torch.set_num_threads(1)`; the repro test
  `tests/macro/test_macroflow_openmp.py` went from a 120-second timeout to passing in 3.9 s.
- **New (front-end pivot)**: once the verdict was in, `/reports/macroflow` was reordered to "current
  state first, model last". New `quant.macroflow.state` and `/api/reports/macroflow/state`: 14 gauges
  in four groups (liquidity level / money stock / funding conditions / market stress), each with a
  **3-year rolling percentile** and an "easing / tightening" direction (declared by `up_is_easier`:
  TGA up = tightening, VIX down = easing), plus a **realised flows** table (1/3/12-month relative
  returns for EM vs US, credit vs duration, crypto vs equities, equities vs USD). Relative return is
  not a proxy for flow: it is the choice marginal capital has already made, settled in price. The
  model matrix moves to the bottom of the page under a verdict banner. **This section does not
  predict; it only describes.** (#709)
- **New (cause-of-death analysis)**: answers "why can't it beat SPX". (a) There is no in-sample
  signal: the noise floor for fitting 28 features on 283 independent observations is R^2 ~ 0.099,
  ridge measures +0.127, while the control `spx_fwd_rv` gets +0.412. (b) Inverting the Fundamental
  Law, IR 0.58 needs a sustained IC of 0.169, but the 2-sigma upper bound of IC at 283 observations
  is only 0.12: the requirement is above what is measurable. (c) All five literature fixes were
  tried (Goyal-Welch, Campbell-Thompson, forecast combination, long horizon, volatility scaling);
  long-horizon R^2_GW turns positive but IC is negative throughout (calibration, not ranking). (d)
  The only dimension not ruled out is **breadth, not feature count**: a 6-asset mini cross-section
  gets rank-IC +0.118 and an equal-risk long-short 0.39, still under the bar; there is headroom only
  once extended to the fornax panel (ticket qs-5acp). Details in `research/macroflow/README.md`
  (#709)
- **Fix**: `flow_state`'s change windows are in **business days**, not **number of prints**: on
  monthly M2 a 252-print lookback means 21 years back, and it once rendered "US M2 252-day +16,642"
  (base 23,155); after the fix it reads +799.9 = +3.5% yoy (#709)
