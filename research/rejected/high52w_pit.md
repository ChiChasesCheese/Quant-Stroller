# REJECTED — Cross-sectional 52-week-high momentum (George-Hwang 2004), PIT re-run

**Branch:** `agent/strategy-2026-06-26-high52w-pit`
**Date:** 2026-06-26
**Verdict:** REJECT. Fails (I) and the topic-specific gate. Supersedes the
survivorship-biased reject on `agent/strategy-2026-06-26-high52w`.
**Harness:** `research/high52w_pit.py` (`uv run python research/high52w_pit.py`).

## What this run is

George & Hwang (2004) claim a stock's proximity to its trailing 52-week high
(`ratio = close / rolling_252d_max(close)`) predicts the cross-section *better*
than Jegadeesh-Titman 12-1 price momentum, and that the anchor **dominates and
subsumes** plain momentum — *precisely on a broad universe*. The first agent run
rejected 52wh on a **narrow current-survivor** universe (~60 hand-picked
large-caps): long-only Sharpe 0.59, 0.82 correlated with plain momentum, "momentum
in disguise." That did not test GH's actual claim, which is about breadth. This run
re-runs on a **de-biased point-in-time S&P 500** panel.

## Data (survivorship-free, PIT-masked) — the headline change

Prebuilt PIT close panel (read directly, no re-fetch):
`data/pit/close.parquet`, `data/pit/membership.parquet`.

- 733 tickers x 5637 bars, 2004-01-02 -> 2026-05-29.
- Membership-masked: NaN when a name is not an S&P 500 member that day.
  ~414 members/day, ~389 with a valid price/day.
- **253 true members purged** (no Yahoo price; bankruptcies/old delistings) ->
  panel covers ~80% of true historical membership. Disclosed.
- Index exits liquidated by the mask (NaN after exit at last price).

**`audit_universe` survivorship flag flipped** — the whole point of the PIT
universe:

```
universe.universe_size: OK — 53 symbols (sampled)
universe.survivorship : OK — 10 series terminate early (delistings present)
```

vs the narrow run's `survivorship: WARN — no series ends early → survivorship-biased
upward`. 155 of 664 ever-present names terminate before the panel end. Full receipt
in `research/high52w_pit_audit.json`. (Per-symbol OHLC/constant WARNs are an
artifact of the close-only panel — open/high/low synthesised to close — and are
irrelevant to the survivorship test, which keys only off each name's last `ts`.)

## Results (basket / full universe, US 5bps double-sided, monthly rebalance)

### Long-only top-50 tilt (decile-ish of ~400 names) — shippable headline, PortfolioEngine

| metric | value |
|---|---|
| full-sample Sharpe (5bps) | **0.42** |
| full-sample Sharpe (10bps, 2x) | 0.42 |
| 70/30 OOS Sharpe | **0.31** |
| 5-fold WF Sharpe (per fold) | +0.47 / +1.13 / +0.48 / +0.24 |
| 5-fold mean / **worst** | +0.58 / **+0.24** |
| 2x-cost 5-fold worst | +0.18 |

Param stability (full Sharpe, 5bps): k30 0.39, k50 0.42, k75 0.43, w200 0.37,
w300 0.38, h63 0.30 — tight band ~0.37-0.43 (drift <=29%) at monthly cadence.
(h10 daily = 0.80 but that is a turnover-heavy different animal, **not** taken as
headline — no cherry-pick.) MaxDD -44% (>30% ceiling).

Regime decomposition (long-only): GFC 2008-09 **-0.73**, Bull 2020-21 +0.66,
**Hike 2022 -1.19**, 2023-25 +0.75. No crisis defense.

### Long-short 30/30 spread — *this is the actual GH thesis* (anchor dominates momentum)

Beta-neutral, per-name daily returns winsorised at +/-30% (the unadjusted panel has
reverse-split spikes among the distressed "losers" leg that otherwise drive equity
below zero / -8000% MaxDD; clipping is conservative for a short leg):

| metric | 52wh L/S | plain 12-1 L/S |
|---|---|---|
| full Sharpe (5bps) | **-0.26** | -0.05 |
| full Sharpe (10bps, 2x) | -0.30 | — |
| 5-fold worst fold | **-0.75** | — |
| MaxDD | -85% | -71% |

L/S regimes: GFC -0.52, Bull 2020-21 -0.36, Hike 2022 +0.04, 2023-25 -0.09 — no
regime is positive beyond noise.

## The topic gate: does 52wh beat plain momentum on the CLEAN broad universe? NO.

On the same PIT panel:

| signal (long-only top-50) | Sharpe |
|---|---|
| **high52w** | **0.42** |
| plain 12-1 momentum | 0.80 |
| cs_momentum (28d) | 0.48 |
| EW market proxy | 1.13 |

Correlation matrix (long-only daily returns):

```
             high52w  plain_mom  cs_momentum  EW_mkt
high52w        1.000      0.154        0.177   0.107
plain_mom      0.154      1.000        0.246   0.744
cs_momentum    0.177      0.246        1.000   0.568
```

- **Long-only corr to plain momentum dropped from 0.82 (narrow) to 0.15 (broad).**
  This is the *only* thing the de-biased universe changed: the top-50 "near-high"
  long-only basket tilts toward steady low-vol names rather than the highest-return
  winners, so it decorrelates from momentum. But per the tightened acceptance rules,
  **low correlation + sub-0.5 Sharpe is explicitly not alpha** — and the standalone
  Sharpe (0.42) is actually *lower* than the narrow run (0.59), so breadth made it
  worse, not better.
- **At the cross-sectional spread level (the real GH test), 52wh L/S is 0.81
  correlated with plain momentum L/S and underperforms it** (-0.26 vs -0.05).
  Incremental value (52wh L/S minus plain L/S): mean **-3.9%/yr**, Sharpe-of-diff
  **-0.37**. The anchor does **not** dominate momentum — it is a *worse* relabel.

**George-Hwang's central claim is falsified on this PIT panel:** the 52-week-high
anchor neither dominates nor subsumes plain momentum on a broad, survivorship-free
universe. It is a lower-Sharpe momentum proxy long-only and a negative-alpha,
momentum-correlated spread long-short.

## Acceptance scorecard

- **(I).1 independent alpha** (basket OOS Sharpe >=1.0, worst fold >=0, MaxDD <=30%):
  FAIL. Long-only full 0.42, OOS 0.31, MaxDD -44%. L/S negative.
- **(I).2 true diversifier** (OOS Sharpe >=0.5 net AND corr <0.4): FAIL. Long-only
  corr 0.15 < 0.4 but Sharpe 0.42 < 0.5 (OOS 0.31). Low-corr-near-zero-Sharpe is
  the exact case the rules now exclude.
- **Topic gate** (beat plain momentum): FAIL. Loses long-only (0.42<0.80) and L/S
  (-0.26<-0.05; incremental -0.37).
- (II) 2x-cost survival: long-only survives (cost-insensitive, low turnover) but the
  edge it would survive on does not exist; L/S stays negative.

## Did the de-biased universe change the verdict?

**No — still REJECT, for a stronger reason.** The narrow reject was "momentum in
disguise, 0.82-correlated, lower Sharpe." The PIT reject is "the GH thesis is
falsified": on the clean broad universe the long-only is a *worse* momentum (Sharpe
fell 0.59 -> 0.42 despite breadth), and the long-short anchor spread — the form in
which GH claim dominance — has **negative** OOS alpha and is still ~0.81 correlated
with plain momentum. A wider universe did not rescue it; it removed the only thing
that looked good (the spurious survivor-driven concentration).

## When would it be worth revisiting

- Industry-adjusted 52wh (GH's actual specification ranks *within industry*) — needs
  a GICS/sector map joined to the PIT panel; could remove the sector tilt that drags
  the raw spread. Lowish prior given how negative the raw L/S is.
- Split-adjusted close panel + a proper short-borrow/locate cost model before trusting
  any short-leg number (the losers leg is full of hard-to-borrow distressed names).
- Combine 52wh-proximity as a *filter* on a momentum book rather than a standalone
  ranker. Not a new strategy — a feature.
