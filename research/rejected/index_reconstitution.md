# REJECTED — A-share index reconstitution (forced-flow event alpha)

**Date:** 2026-07-18   **Ticket:** qs-wkf (stack = alpha, A-share long-only)
**Script:** `research/pods/podB_index_recon/eval.py` (+ `results.json`); pod runner in alpha-fleet batch.
**Verdict:** REJECT under the routine's strict acceptance (I)+(II), and it fails two hard gates
outright (`data_quality` and `deflated_sharpe`). The Western "index effect" is **double-killed in
A-share by the short-selling constraint and high costs**: half the mechanism is unshortable, and the
residual long-only signal is too weak at 21 bps and is mostly market beta.

## What we tried

The **index-reconstitution / forced-flow event** anomaly: when a name is *added* to a major index,
passive funds must buy it; when *deleted*, they must sell. The classic edge is to front-run that
forced flow (long the adds, short the deletes) and fade the post-event reversal.

- **Events:** derived from **PIT index membership** (HS300 / ZZ500 / ZZ1000 / SZ50) by differencing
  adjacent-period constituent lists — **5319 add events** spanning 2005–2026, plus the matched
  delete events. Universe is **survivorship-free** (9 names that delisted mid-sample are retained).
- **Structure — the constraint bites immediately:** A-share retail (and, for single names, most
  institutions) **cannot short single stocks**. So the "short the forced sell-pressure on deletes"
  leg is **infeasible**. The deployable headline is therefore **long-only**: long the add basket +
  a long post-delete reversal. The full long/short pressure leg is kept only as a *diagnostic* of
  mechanism strength, never as a tradeable result.

## Result — long-only index effect is dead in A-share

| metric (long-only add basket + post-delete reversal, cn.stock frictions) | value |
|---|---|
| harness Sharpe | **0.065** |
| 5-fold OOS Sharpe (per fold) | **[0.20, −0.12, −0.08, −0.32, 0.71]** |
| mean fold / worst fold | **0.077 / −0.32** |
| correlation vs market | **0.79** |
| param stability (hold days 10 / 15 / 30) | **0.22 / 0.155 / 0.0001** |
| cost basis (single side) | 21 bps |
| `data_quality` gate | **FAIL** (40-name audit → 2 bad) |
| `deflated_sharpe` gate | **FAIL** |
| n_trials (pre-registered) | 8 |

## Why — short constraint removes half the mechanism; the rest is beta and fragile

1. **Half the engine is amputated.** The index effect is symmetric — the delete/forced-sell leg is
   as much of the premium as the add leg. A-share's single-name short ban makes that leg untradeable,
   so we only ever capture the weaker long half.
2. **What's left is mostly beta.** 0.79 correlation with the market means the residual long-only
   "signal" is largely index exposure, not event alpha. You are being paid for beta you could get
   more cheaply by just holding the index.
3. **It's fragile.** Extending the hold window from 10 → 30 days collapses the Sharpe from 0.22 to
   **0.0001** — a signal that evaporates the moment you relax one knob was never robust; it lives on a
   knife-edge of a single lookback.
4. **It fails the machine gates.** Both `data_quality` (audit flagged 2 of 40 sampled names bad) and
   `deflated_sharpe` fire — this is not a marginal-miss, it's below the floor.

**Economic reading:** the Western index-effect works because the forced flow is *two-sided* and
frictions are low. In A-share the **short constraint** cuts the mechanism in half and the **high
transaction cost** (21 bps/side + stamp duty) eats the weak remaining long-only edge. The premium
that survives is indistinguishable from market beta.

## When it would be worth revisiting

- **A borrowable-name subset.** If a market-neutral A-share fund can actually short the deletion names
  within 融券 borrow limits (few names, expensive, recallable), re-test the *two-sided* pressure leg on
  the borrowable universe — that is the only place the real mechanism lives.
- **Index-futures overlay for the short side.** Hedge index beta with IF/IC/IM futures so the 0.79
  market correlation is stripped out, isolating whatever idiosyncratic add-flow alpha remains. Note
  this only neutralizes beta; it does not restore the single-name delete leg, and IM basis is a real
  cost drag (see zz1000 hedged notes).
- **Announcement-window micro-timing.** We used calendar hold windows; the true forced flow clusters
  in the effective-date window. A tighter event-time construction *might* concentrate the signal — but
  the parameter-instability result above says be very skeptical.
- Do **not** re-quote the L/S pressure-leg diagnostic as a result — it requires a single-stock short
  A-share does not permit.
