## 2026-08-30 · The short-vol pod's bottleneck is not "21 more days"; this gate cannot reach this asset class (qs-y1na.8, #713)

- **Measurement (39 days of real chains)**: the fornax forward cron has accumulated **39 dated
  observations** since 2026-07-23 (78 snapshots each for BTC/ETH, 7.2 MB). Rechecking the 2026-07-26
  cost conclusion with 10x the previous round's sample, **the direction is unchanged and the numbers
  slightly looser**: for the BTC tradable subset (ATM +/-5%, <=10DTE) the half-spread median is
  **8.5%** and p90 **76.6%** (previous round, 4 days: 9.7% / 92%); ETH independently reproduces
  **8.0% / 30.8%**. Each coin gives the same shape: **the tradable part is the most expensive part of
  the chain**, a cross-validation the 4-day sample could not do.
- **New** `simulate_variance_harvest(..., min_span_days=)`: the old `len(dates) < 60` was
  **hardcoded** and its meaning ambiguous (it read both as a statistical bar and as a code gate). It
  is now split: the module constant `VERDICT_SPAN_DAYS = 60` is the **verdict floor**, while
  `min_span_days` can be lowered to get **diagnostic quantities** (dispersion / tail shape / rolling
  regime), and any run below the verdict floor is stamped by the simulator itself with
  `diagnostics["exploratory"] = True`: numbers from a short sample **structurally cannot pass as a
  verdict**. Default behaviour is bit-for-bit unchanged (pinned by a test: lowering the floor does
  not change the book it would have produced).
- **Conclusion (using the project's own `minimum_track_record_length` / `minimum_gate_length`, not a
  fourth statistics implementation)**: the shape of the daily P&L of a short straddle can only come
  from a real chain: measured **skew -5.33 / kurt 33.0** (ETH -5.82 / 38.3), and negative skew with
  fat tails **lengthens** the requirement in both formulas. At the pod's own estimated Sharpe 0.76: a
  single pre-registered hypothesis needs **5.7 years**; passing the project's own DSR gate
  (n_trials=1) needs **9.5 years**; charging the 45 searches the pod actually burned needs **28.5
  years**. The forward archive has **0.11 years**, and the 60-day floor is **0.16 years**: **by the
  time the floor is reached, only about 1.7% of the required record has elapsed**. Liquid Deribit
  options history is about 7 years, which **cannot even fit the n_trials=1 column**.
- **The most obvious escape route is closed**: "add coins to buy back time" does not hold: BTC and
  ETH book daily returns correlate at **rho=+0.96**, so the effective number of independent books is
  **1.02 of 2**. Two coins are the same bet in two costumes. Sampling more often does not help
  either: time span is measured in **calendar years**, and frequency cancels out in the formulas.
- **Cross-validation**: the measured annualised sigma of **23.8%** (default util 30%) matches the
  sigma ~ 22.8% implied by the same-tier CAGR +15.3% / Sharpe ~ 0.67 of the historical path replay
  (two data sources, two methods, 4% apart).
- **The verdict is still DATA-BLOCKED, but the nature of the block has changed**: it used to be
  recorded as "judgeable after accumulating 21 more days", and is now recorded as "**cannot be judged
  under the project's current evidence standard within the history length of this asset class**".
  The way out is three **decisions**: a larger effect size, genuine pre-registration (n_trials=1 is
  the only column that fits), or saying plainly that the evidence standard is lowered for this pod;
  not more days of accumulation. Script `research/crypto_sellvol_sample_size.py`, report
  `research/logs/crypto_sellvol_sample_size_20260830.{txt,json}`.
