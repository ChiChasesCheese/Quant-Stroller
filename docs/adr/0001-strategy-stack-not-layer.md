# Strategy-stack dimension goes into the single ledger, and the field is named stack, not layer

The 2026-07-07 scoreboard layer-mixing incident (a macro vol-target overlay's PASS sat on the
same board as cross-sectional alpha and was read as "6 alphas pass", when it was really 2-3
overlays under repeated aliases) showed that two layers were missing a dimension. We decided
**not to split into two ledgers**. Instead we add a `stack ∈ {alpha, overlay, book}` dimension to
the one ledger. Splitting would break per-family cumulative DSR accounting (the cross-round
memory of multiple testing is the framework's core asset) and double the toolchain. A dimension
keeps one honest ledger, and the presentation layer (scoreboard/CLI/reports) groups by stack. The
field is named `stack` rather than the intuitive `layer` because "layer" is already the canonical
word in this repo for the data layers L0/L1/L2 (CI `test_layer_discipline`, the docs data-layer
page). One word with two meanings was the root of this confusion. Legacy rows are backfilled by
family-name prefix (`infer_stack`); new experiments can pass `stack=` explicitly.

## Consequences

- An overlay's PASS no longer passes for alpha, but it is still measured with alpha's gate (DSR
  vs zero). The question an overlay should answer is "net gain vs the bare benchmark", which is
  a follow-up ticket (BACKLOG: overlay benchmark gate).
- Family naming hygiene becomes an explicit convention: one name per direction. Aliases bypass
  the stack backfill and the cumulative N (see CONTEXT.md, "family").
