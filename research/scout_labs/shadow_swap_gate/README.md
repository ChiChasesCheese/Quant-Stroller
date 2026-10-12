# qs-3c2x · Shadow-before-swap paired-NLL model replacement

**Status: isolated spike. No verdict, no ledger row, no `n_trials` charged.** No model of
anything real is compared to any other here. The paired-difference series in the tests are
drawn from distributions whose mean we set, so the gate's error rates can be measured
against a known truth.

## The claim (not tested here)

Periodic blind retraining swaps a working model for a challenger on a **calendar**, which is
not evidence. The alternative: the challenger runs in **shadow** (it forecasts, it holds no
capital), both models are scored on the same realised outcomes, and the swap happens only
when the paired log-likelihood difference is significant.

The trap is that "watch until it looks significant" is optional stopping. A fixed-sample
p-value checked every day at `alpha = 0.05` rejects the null with probability approaching 1
— the protocol would guarantee a swap eventually, regardless of merit.

## Mechanism — why an e-process and not a p-value

Let `d_t` be the per-period paired NLL difference (incumbent minus challenger, positive =
challenger better), clipped to `[-c, c]`. Under the null "the challenger is no better",
`E[d] <= 0`, and Hoeffding's lemma gives `E[exp(lam X)] <= exp(lam^2 c^2 / 2)` for
`X` in `[-c, c]` with `E[X] <= 0`. So

```
E_t = exp( lam * sum_{i<=t} d_i  -  t * lam^2 * c^2 / 2 )
```

is a non-negative supermartingale with `E_0 = 1`, and **Ville's inequality** bounds the
probability that it *ever* crosses `1/alpha`:

```
P( exists t : E_t >= 1/alpha )  <=  alpha
```

Valid at every stopping time. You may look every day, forever, and the false-swap rate is
still at most `alpha`. That is what turns "shadow until convinced" into a protocol.

| Function | What it does |
| --- | --- |
| `gaussian_nll` | per-observation `-log N(y; mu, sigma)`; raises on `sigma <= 0` |
| `paired_nll_difference` | `d_t`, paired on the same realised outcome (removes the common difficulty of the period — far more powerful than comparing two unpaired loss averages) |
| `evaluate_swap` | the e-process, the Ville boundary, the `min_obs` floor, and a `SwapDecision` receipt carrying the whole path |

Three design decisions worth naming:

* **Clipping is mandatory and counted.** The bound needs bounded increments; without it one
  blown-up observation buys an unbounded e-value. `n_clipped` is reported, so a run that is
  mostly clipping is visibly not the run that was intended.
* **`lam` is pre-registered, not fitted** — derived from a declared `target_effect` (the
  per-period NLL gain worth switching for) as `lam = target_effect / c^2`. Choosing `lam`
  after seeing the data voids the guarantee.
* **`min_obs` is a floor, never a ceiling.** The gate cannot fire before the shadow period
  has run its declared minimum, however strong the evidence — a two-week-old shadow model
  has not yet met a regime change.

**The one real usability trap, documented in the code:** validity holds for *any* positive
`clip`, but **power does not**. Hoeffding's bound is loose when `clip` is much larger than
the dispersion of `d`, and an over-generous `clip` produces a gate that simply never fires.
Measured on the synthetic series used in the tests (`sd(d) = 0.3`, horizon 750,
`target_effect = 0.05`):

| `clip` | type-I rate (null true) | power at effect 0.08 |
| --- | --- | --- |
| 0.20 | 0.010 | 0.98 |
| 0.30 | 0.004 | 1.00 |
| 0.50 | 0.000 | **0.997** |
| 1.00 | 0.000 | **0.000** |

`clip` must be pre-registered near the scale of `d` — from a design document or a *disjoint*
warm-up, never fitted to the series being tested.

## Implemented vs stubbed

* **Implemented:** everything above, for Gaussian point-plus-scale forecasts.
* **Stubbed / absent:**
  * **Other likelihoods.** Only Gaussian NLL is provided. `evaluate_swap` takes the
    difference series directly, so any proper scoring rule (pinball, CRPS, Brier) drops in
    with no change to the gate.
  * **Mixture / adaptive `lam`.** A mixture e-process over `lam` removes the need to guess
    `target_effect` and would materially improve power. It is the obvious next step and is
    still anytime-valid.
  * **Swap-back and hysteresis.** Nothing here stops a challenger swapping in and
    immediately degrading. A real protocol needs a symmetric gate and a cool-down.
  * **Multiple simultaneous challengers.** Running `k` shadows needs a family-wise budget
    (`alpha/k`, or an e-value merge by averaging). Not implemented; running `k` gates each
    at `alpha` would silently be a `k`-fold peek.
* **Not wired:** no `quant.*` import; nothing in `src/` imports this.

## What the tests actually prove

`tests/scout_labs/shadow_swap_gate/test_shadow_swap.py` — 16 tests, ~1.6s:

1. **The loss is right.** `gaussian_nll` matches `scipy.stats.norm.logpdf` elementwise;
   identical models give exactly zero difference; a biased incumbent loses by the exact
   analytic margin (0.5 for a unit error at unit sigma).
2. **The supermartingale property.** Over 4000 synthetic null runs, `E[E_T] <= 1` within
   3 Monte-Carlo standard errors — the property Ville's inequality consumes.
3. **The anytime type-I bound — the load-bearing test.** 2500 replications, 750 observations
   each, gate re-evaluated at every one of them: false-swap rate `0 < rate <= alpha`. The
   *strictly positive* half matters as much as the bound: a gate that never fires would
   satisfy a one-sided assertion while proving nothing.
4. **Power.** A challenger genuinely better by 0.08 nats/period is caught in >90% of runs,
   with a median stop before observation 400.
5. **It cannot fire on a tie or on a worse challenger.** With `d == 0` the e-process decays
   strictly monotonically; 200 runs of a challenger that is *worse* produce zero swaps.
6. **Protocol properties.** The `min_obs` floor holds against overwhelming evidence; a single
   1000-sized outlier is clipped and cannot buy a swap; `lam` is exactly
   `target_effect / clip^2`; the path is deterministic and fully reported.
7. **No look-ahead.** The stop index computed on the prefix equals the one computed on the
   full series, and corrupting every observation after the stop does not move it. An
   anytime gate that changed its mind about the past would be useless live.

## What data would be needed to reach a verdict

This ticket is unusual: it needs **no market data axis at all**, but it does need something
the repo does not currently have.

| Requirement | Detail |
| --- | --- |
| A live forecasting model with a challenger | the ticket says it plainly: *"当前无持续在线重训的生产预测模型可保护"*. There is nothing to protect yet |
| Paired forecasts | both models' `(mu, sigma)` per period on the *same* realised outcomes, out-of-sample, causally produced |
| Horizon | enough shadow periods for the gate to have power — at 0.05 nats/period and `sd(d) = 0.3`, order 200-400 observations |
| Reachable? | **Not applicable.** The blocker is organisational, not a data path. The gate can be validated entirely on synthetic streams — which is what these tests do |

## Pre-registered decision rule

This is **protocol machinery**, not an alpha and not an overlay. It is judged on calibration,
never on the PnL of whatever it happens to swap in.

* **Family:** none, and no `n_trials`. A replacement gate does not open a research direction.
  Anything it swaps in is judged by the ordinary double gate on its own family.
* **Calibration, before any live use** (all on synthetic streams, so it can be done today):
  * anytime type-I rate over a 750-observation horizon within `[0, alpha]` for
    `alpha` in {0.01, 0.05, 0.10}, `sd(d)` in {0.1, 0.3, 1.0}, >= 2000 replications;
  * power >= 0.8 against the declared `target_effect` within the declared `min_obs` budget.
  Failing either means the parameterisation is wrong — most likely `clip` — and it must not
  be used.
* **Adoption criterion:** replay it against the repo's existing `promote` / `incubation_gate`
  history. Report how many past swaps it would have *blocked* and how many it would have
  *delayed*. If it would have blocked none and delayed none, it adds nothing over the
  current calendar policy and the honest answer is **do not adopt** — a good REJECT for a
  protocol ticket.
* **Explicitly forbidden:**
  * tuning `clip`, `lam` or `min_obs` on the same series the gate is then evaluated on;
  * running `k` challengers at `alpha` each and reporting the winner — that is a `k`-fold
    peek and needs `alpha/k` or an e-value merge;
  * reading a swap as evidence that the challenger is *good*. The gate only says it is
    *better than the incumbent*; both may be worthless.

## Seam this would plug into if it survives

`quant.experiment.promotion` (`promote` / `incubation_gate`) as an alternative to a calendar
retrain trigger, with the `SwapDecision` receipt persisted next to the promotion record.
**No `src/quant` change is proposed by this spike** — and per the ticket, the prerequisite is
a live retrained model to protect, which does not exist yet.
