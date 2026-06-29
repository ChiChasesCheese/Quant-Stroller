# G10 FX value — forward OOS confirmation verdict (2026-06-29)

**Pre-registered, params locked, `n_trials=1` (does not add to the FX multiple-testing count).**
Script: `research/fx_value_forward_oos_e2e.py`. Ledger: `fx_value_forward_oos_2013_2025`.

## Question

The project's strongest lead — G10 FX value — is a *borderline* full-sample pass (2003-2025,
Sharpe 0.61, clears all four gates at honest `n_trials=2`, flips REJECT at `n_trials=3`). Before
trusting it, does it survive a **time-out-of-design** test: still clear the gates on data *after*
the factor was published (Asness-Moskowitz-Pedersen, 2013)?

## Result

| era (locked params, gross) | Sharpe |
|---|---|
| 2004-2012 (pre-publication design) | **+0.58** |
| 2013-2019 (post-publication) | **+0.59** |
| 2020-2025 (recent) | **+0.70** |

**No decay** — the gross edge is stable, even slightly stronger recently. The factor did *not*
get arbitraged away after publication.

**But the gated forward-only test REJECTs.** On the post-publication window alone (2013-2025,
3 bps cost, `n_trials=1`): Sharpe **+0.56**, MaxDD −14.6%, and **deflated_sharpe = FAIL**
(data-quality / truncation / crowding all OK). A 0.56 Sharpe over ~13 years is simply too short
to clear the Deflated-Sharpe bar — even with the multiple-testing deflation set to its minimum.

## Verdict — do not deploy on this evidence

The edge is **real and persistent** (no post-publication decay) but **not statistically
confirmable out-of-design on its own**: the borderline full-sample PASS leaned on the longer
pre-2013 history. This *lowers* deployment confidence rather than raising it. FX value is a
genuine, stable, but **weak** premium — not a confirmed, deployable edge at the discipline bar.

**Next (not more digging on FX):** this is the honest ceiling for single-factor G10 FX value.
A real improvement needs a *different* lever (a cleaner PPP/REER value anchor, or an orthogonal
confirmed factor to combine — earlier work showed carry and value+carry don't help). Until then,
FX value stays a documented lead, **not** a live strategy.
