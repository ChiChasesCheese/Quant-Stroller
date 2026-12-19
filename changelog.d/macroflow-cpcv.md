## 2026-08-24 · Learner seam moves up + CPCV gets its first real caller + uniqueness weights (#711)

- **Change (seam moves up)**: the supervised-learner seam `fit_predict(spec, xtr, ytr, xte, names)`
  moves from `quant.macroflow.model` (private) up to **`quant.model.learners`** (public); macroflow
  keeps a re-export. Reason: the qs-5acp cross-sectional version needs the same learners, and a
  private copy would be a second implementation. Two deepenings: new **`pcr` / `pls`** kinds (the
  right medicine for the k/n disease: with 28 features / 283 independent observations the noise
  floor is R^2 ~ 0.10, and dimension reduction is the only direct way to cut k); and every kind
  accepts **`sample_weight`** (weighted normal equations for ridge, weighted component regression for
  PCR/PLS, LightGBM `weight=`, weighted MSE for MLP), with weights normalised to mean 1 so uniform
  weights are bit-for-bit identical to an unweighted fit.
- **New** `quant.model.weights.uniqueness_weights(index, horizon)`: de Prado average uniqueness. An
  h-day forward-looking label is shared by ~h rows on daily rows, so equal-weight fitting
  overstates the effective sample size by ~h times; weight = mean of 1/concurrency over the label's
  lifetime: 1 for non-overlapping, ~1/h for fully overlapping, higher at the edges. Counting is on
  the business-day calendar (not row position), so rows thinned by h get weight 1.
- **New** `quant.experiment.cpcv_learn.cpcv_predict`: the **first real caller in `src/` of
  `combinatorial_purged_split` / `reconstruct_cpcv_paths`** (previously exported and called by
  nobody). One call fits the learner on every C(N,k) purged/embargoed split and stitches back
  C(N-1,k-1) complete OOS paths, so IC/R^2 become a distribution across paths instead of a single
  number; `cpcv_pbo_from_predictions` feeds each learner's sign(pred) x fwd into the existing
  `cpcv_pbo` to get a cross-model PBO. It lives in `experiment` rather than `model` (evaluation
  machinery; import-linter allows experiment->model, all 9 contracts KEPT).
- **Change**: `quant macroflow train` now defaults to **`--protocol cpcv`** (with uniqueness weights,
  path distribution and PBO); `--protocol yearly` is kept for comparison against the published
  snapshot. Metrics gain `n_paths / ic_path_min / ic_path_max / ic_path_std / ic_paths_positive` and
  `pbo`, shown in the report and CLI.
- **Fix**: MLP early stopping pinned the val loss at 0 when the holdout weight mass was zero, so the
  first epoch was "best" and training stopped 20 epochs later in the initial state (always
  reproducible when excluding a segment of samples with zero weights); it now trains the full
  budget when there is no holdout mass.
- **Criteria fixed up front**: whether the ML framework is "enough" was measured with three
  mainstream missing pieces: dimension reduction (PCR k=2 lifts R^2 from -0.307 to -0.064, removing
  80% of the overfit, but IC does not turn positive), non-overlapping training (IC -0.059 -> +0.012,
  showing the old negative value was partly methodological noise from overlapping labels), and a
  5-seed ensemble (no improvement). **None of the three changes the verdict**: the bottleneck is
  data, not machinery. This round only wires up capability that was already paid for.
