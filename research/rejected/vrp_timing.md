# Variance Risk Premium (VRP) timing — REJECTED 2026-06-24

**Verdict:** does **not** meet acceptance bar (I)#1 (basket 5-fold OOS
Sharpe ≥ 1.0) and does **not** meet acceptance bar (I)#2 (basket OOS
Sharpe ≥ 0.5 net **and** corr < 0.4 with the existing procyclical book).

This was the top P0 item on the BACKLOG (entry C2 from
`research/SCOUT_INBOX.md`) — it deserved a try, but the empirical edge in
its honest, single-knob form is structurally a *less-procyclical buy-and-
hold*, not an independent alpha. Same failure family as the rejected
Moreira-Muir vol-managed strategies (PR #28 / PR #45 / BACKLOG entry C3).

---

## What was tested

- **Universe:** SPY, QQQ, IWM, DIA (four major US equity ETFs).
  Yahoo v8 chart endpoint, 2003-01-02 → 2026-06-18, daily OHLC.
- **Signal:** `VRP_t = (VIX_t/100)^2 − RV_t(21d)`, z-scored over the
  trailing 1260 days (5y).  Long the equity when `z_lag > 0` (above the
  trailing median wedge), flat otherwise. The z-score is the
  literature-default normalization so the threshold is regime-stable.
- **Cost:** 5 bps per side per state change (10 bps round-trip per the
  CLAUDE.md US-equity schedule); robustness re-run at 10 bps per side.
- **Code:** `quant.alpha.vrp.VarianceRiskPremium`,
  `quant.strategy.vrp_timing.VRPTiming`,
  research harness `research/vrp_timing.py`.

The code is fully tested (16 unit tests under `tests/test_vrp.py`,
covering empty / NaN / lookahead / wedge-sign / threshold monotonicity)
and passes `ruff check . && ruff format . && mypy src` cleanly. The
*infrastructure* is therefore reusable — the rejection is on the alpha
content, not the implementation.

---

## Headline numbers (full sample, 2003-01 → 2026-06, 5 bps cost)

| metric                         | strategy | buy-and-hold |
|--------------------------------|---------:|-------------:|
| basket Sharpe                  |   **0.580**  |        0.618 |
| basket CAGR                    |    6.9%  |       10.7%  |
| basket MaxDD                   |  -23.7%  |      -55.1%  |

The strategy lowers the MaxDD substantially (the canonical observation
for any vol-conditioned timing rule), but does *not* clear the
risk-adjusted-return hurdle. Sharpe is **lower** than passive — the gain
in drawdown comes from being out of the market during the GFC and 2022,
but the equity is also missing the recovery legs.

## 5-fold OOS basket Sharpe (where the bar is set)

| fold | 5 bps | 10 bps (2x) |
|:---:|---:|---:|
|  1  | +0.711 | +0.668 |
|  2  | +0.867 | +0.769 |
|  3  | +0.347 | +0.182 |
|  4  | +0.547 | +0.487 |
|  5  | +0.728 | +0.642 |
| **worst** | **+0.347** | **+0.182** |
| mean | +0.640 | +0.550 |

Worst fold ≥ 0 ✓ ; 2x-cost survival ✓ — both gates (II) pass — but
**mean OOS Sharpe = 0.64 is below the 1.0 bar** for criterion (I)#1.

## Why it cannot rescue itself as a "diversifier" (criterion (I)#2)

Daily-return correlation of the strategy vs buy-and-hold of each anchor:

| anchor | corr |
|---|---:|
| SPY | **+0.761** |
| QQQ | +0.711 |
| IWM | +0.706 |
| DIA | +0.725 |
| basket buy-and-hold | **+0.760** |

The new acceptance standard explicitly rules out the "low-correlation
diversifier" escape hatch when standalone Sharpe is mediocre, and in any
case this strategy is **not** low-correlation: it is long-equity 60-70%
of the time, with a mechanical correlation > 0.7 to passive. There is no
diversification story left to lean on.

## Parameter sensitivity sanity check

| rv_window | z_window | threshold | Sharpe |
|---:|---:|---:|---:|
| 15 | 1260 | 0.00 | +0.651 |
| 21 | 1260 | 0.00 | **+0.580** (chosen) |
| 30 | 1260 | 0.00 | +0.424 |
| 21 |  756 | 0.00 | +0.538 |
| 21 | 1890 | 0.00 | +0.518 |
| 21 | 1260 | -0.25 | +0.592 |
| 21 | 1260 | +0.25 | +0.454 |

central-vs-best drift +0.097 (well within ±30%), and no parameter
neighbourhood breaks the 1.0 ceiling. The empirical surface is flat and
mediocre, not knife-edge sensitive — which is *consistent* (the signal
is real) but *insufficient* (the magnitude is not).

## Regime decomposition

| regime                                  | strat Sharpe | BH Sharpe | strat CAGR | strat MaxDD |
|-----------------------------------------|---:|---:|---:|---:|
| GFC (2007-08-01..2009-06-30)            | +0.245 | -0.399 | +3.0%  | -23.7% |
| Post-GFC bull (2009-07..2019-12)        | +0.775 | +0.908 | +8.6%  | -17.0% |
| COVID (2020-01..2021-12)                | +1.001 | +0.873 | +19.1% | -23.4% |
| 2022 hike bear (2022-01..2022-12)       | **-0.256** | -0.807 | -5.8%  | -15.9% |
| 2023-25 reflation                       | +0.777 | +1.198 | +9.6%  | -17.0% |
| Full sample                              | +0.580 | +0.619 | +6.9%  | -23.7% |

This is the most interesting row: in **2022**, the strategy was less-bad
than buy-and-hold (Sharpe -0.26 vs -0.81), but it is **not** "positive
contribution" in the sense the routine demands ("如声称抗跌/防御，2022
... 必须是实测正贡献"). It just dropped less. So the "defensive" claim,
if we wanted to lean on it, doesn't clear the gate either.

In the GFC, by contrast, the strategy did fully protect (CAGR +3% at
MaxDD -24% across a window where buy-and-hold lost ~55%). That is the
genuine VRP edge — implied vol prints high before realized vol catches
up, and the gate stays closed through the worst of the drawdown.

## What was honestly tried before declaring failure

These were exploratory ablations, **all on the same in-sample data** — I
do *not* claim any of them as a valid OOS Sharpe, but they document why
no simple knob saves the strategy:

| variant | Sharpe | corr-vs-BH |
|---|---:|---:|
| raw wedge > 0 (no z-norm)              | +0.661 | +0.847 |
| raw wedge > 0.005                       | +0.693 | +0.822 |
| raw wedge > 0.01                        | +0.648 | +0.769 |
| raw wedge > 0.02 (very selective)       | +0.633 | +0.654 |

Even the most permissive Sharpe is +0.69, and correlation never drops
below ~0.65. The selectivity knob trades full-time exposure for less-
correlated exposure, but the residual exposure pattern is still long-
equity-most-of-the-time.

## Why this fails — mechanism, not luck

Decomposed honestly, the VRP signal here is doing two things:

1. *Cutting exposure when VIX is high and RV is rising*: which is great
   in the GFC and 2022, where it dampens drawdown.
2. *Cutting exposure when VIX collapses below RV in the recovery*:
   which costs upside in 2009, 2020, 2023.

Net of (1) + (2), Sharpe is roughly buy-and-hold. The drawdown win
*does* show up — MaxDD is half of passive — but Sharpe is the OOS
criterion, and Sharpe doesn't budge because the recovery costs the same
as the drawdown saves.

This is **exactly** the C3 vol-managed failure pattern from BACKLOG
(rejected PRs #28, #45): inverse-vol-style timing trades drawdown for
upside one-for-one in risk-adjusted terms. The VRP signal is slightly
more interesting than realized-vol alone (it leans on a wedge, not a
level), but the *type* of signal it constructs — risk on/off based on
realized variance — is structurally the same family. The repo has
already concluded that family does not earn its slot.

## When would this be worth revisiting

- **Cross-sectional VRP** across multiple implied-vol indices (VIX +
  VXN + RVX + VXEEM) ranking which markets have the richest premium and
  going long the top quintile. That decouples from a single-index timing
  bet. Needs daily VXN/RVX/VXEEM histories — **not** in the
  raw.githubusercontent.com allowlist today.
- **VRP as one feature in a multi-feature regime model** (alongside
  yield-curve slope, credit spreads). The standalone signal would not be
  the headline; the joint regime would. Different research question.
- **VRP futures / options carry**: rolling short-VIX-future positions
  (the literal VRP harvest). Requires futures data and is structurally
  different from an equity timing overlay — also gated on data.
- **Selling index puts / variance swap mimicking**: directly harvest
  the VRP rather than time it. Different ABC (options exposure), gated
  on options data (extended allowlist).

None of these are tractable inside the current sandbox without an
allowlist extension. The naive single-asset / multi-anchor timing rule
implemented here is the most honest version we *can* do, and it does
not clear the bar.

## What stays in the repo

The factor and strategy classes (`quant.alpha.vrp`,
`quant.strategy.vrp_timing`) and their tests stay on this research
branch — they are cleanly written, fully tested, and a future agent
implementing a cross-sectional / VRP-features approach will want them.
They are **not** merged to `main` because they would not earn their slot
there. Anyone reading `main` should never see this strategy as a
shippable option.

The harness (`research/vrp_timing.py`) is also kept on-branch as a
reference template for future single-asset timing studies; the
`fetch_yahoo` helper in `research/data_loader.py` *should* be considered
for promotion to a proper DataSource (it unlocks anything ETF-priced
that Yahoo carries) — but that's a separate PR, not this one.

## Pointer back to BACKLOG

`research/BACKLOG.md` is updated in the same commit to move **C2 · VRP
market timing** from TODO/P0 to REJECTED, with this note's path as the
reference. Future routines: **don't re-derive this.** If you want to
revisit, propose a *cross-sectional* or *carry-harvest* variant (see
above), not another single-asset timing knob.
