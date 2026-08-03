"""podI's lockup screen vs the falsification arms it was never made to face.

``excess_dsr.py`` established that podI's avoid-screen scores excess Sharpe 2.00 (P=0.99 at 84
trials) over the un-screened equal-weight basket, where its *book* correctly fails
``deflated_sharpe``. That fixed the "graded the wrong series" problem. It did **not** ask the
question that decides whether the screen's *identity* matters:

    does avoiding the names facing a large unlock beat avoiding the *same number* of
    names picked some other way?

``podM_billboard_screen`` showed why this is not a formality. On the same zz1000 basket it found a
statistically strong mechanism (-17.4 bps/day at t=-4.27 for flagged names) that nevertheless
produced **nothing** as a monthly screen, and — decisively — was beaten by a trailing-return
control built from free public data. It also measured something podI needs: dropping ~23 of ~966
names at random *costs* 20-33 bps/yr in turnover. Every screen carries that hurdle, so "positive
excess over the un-screened basket" is a weaker claim than it looks: part of the comparison is just
whether the screen's names were bad enough to pay for the churn.

This script re-runs podI's pre-registered headline against count-matched controls, on the identical
bundle, with both legs charged the measured cn cost:

* ``ctl_random_s<seed>`` x3 — same drop count per date, names chosen by RNG. Three seeds because
  one draw is a noisy null (podM's three spread 1.6 Sharpe apart).
* ``ctl_momentum`` — same drop count, names with the highest trailing 20-day return. Free public
  information. If it matches the lockup arm, the unlock schedule adds nothing.
* ``ctl_lowvol`` — same drop count, names with the highest trailing 60-day volatility. A large
  unlock lands disproportionately on jumpy small names, so this asks whether the screen is really
  just a low-vol tilt wearing a supply-shock costume.

Decision: podI's screen survives only if its excess beats **every** control by a clear margin. If
it does not, the one surviving result behind the "screen stack" thesis is a construction artifact
and the thesis has nothing left standing.

Run on fornax::

    CN_DATASET=~/dataset/cn_stock PYTHONPATH=src python research/pods/podI_lockup_supply/controls.py
"""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from quant.alpha.cn_lockup_supply import (
    _equal_weight,
    _fallback_empty_rows,
    _hold,
    annualized_turnover,
)
from quant.experiment.gates import deflated_sharpe_gate

HERE = Path(__file__).resolve().parent
RNG_SEEDS = (20260802, 20260803, 20260804)
MOM_WINDOW = 20
VOL_WINDOW = 60
MARGIN = 0.5  # a control must be beaten by this much for the screen's identity to count


def _load_eval() -> Any:
    spec = importlib.util.spec_from_file_location("podI_eval", HERE / "eval.py")
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules["podI_eval"] = mod
    spec.loader.exec_module(mod)
    return mod


def _stats(r: pd.Series, ppy: int) -> dict[str, float | int]:
    r = r.dropna()
    if r.empty or r.std() == 0:
        return {"n_obs": len(r), "sharpe": float("nan")}
    eq = (1.0 + r).cumprod()
    return {
        "n_obs": len(r),
        "ann_return": float((1.0 + r.mean()) ** ppy - 1.0),
        "ann_vol": float(r.std() * np.sqrt(ppy)),
        "sharpe": float(r.mean() / r.std() * np.sqrt(ppy)),
        "max_dd": float((eq / eq.cummax() - 1.0).min()),
        "hit_rate": float((r > 0).mean()),
    }


def _drop_top_n(rank: pd.DataFrame, live: pd.DataFrame, n_per_date: pd.Series) -> pd.DataFrame:
    """Keep-mask dropping, per date, the ``n_per_date`` live names ranking highest."""
    ranked = rank.where(live).rank(axis=1, ascending=False, method="first")
    n = n_per_date.reindex(ranked.index).fillna(0.0).to_numpy()[:, None]
    drop = ranked.le(n) & ranked.notna()
    return live & ~drop


def _weights(keep: pd.DataFrame, close: pd.DataFrame) -> pd.DataFrame:
    return _hold(_equal_weight(_fallback_empty_rows(keep, close.notna())), close, monthly=True)


def main() -> None:
    ev = _load_eval()
    if not ev.LOCKED_DIR.exists():
        print(f"NO locked_shares at {ev.LOCKED_DIR} — run on fornax.")
        return

    locked = ev._locked_frame()
    events = ev.lockup_events(locked, prefer=ev.RATE_PREF, winsor=ev.RATE_WINSOR)
    close, at_limit = ev._load_fornax("zz1000")
    dates = pd.DatetimeIndex(close.index)
    codes = list(close.columns)
    unlock = ev.unlock_matrix(ev._align_codes(events, codes), dates, codes)

    bundle: dict[str, pd.DataFrame] = {
        "close": close,
        "at_limit": at_limit,
        "pressure_ahead": ev.window_pressure(unlock, window=ev.AHEAD_WINDOW, direction="ahead"),
    }
    # Same calendar podI's own excess_dsr.py annualizes on — a different ppy would make these
    # excess Sharpes incomparable to the 2.00 headline this script is auditing.
    ppy = ev.daily_periods_per_year("XSHG")
    live = close.notna()

    # The exact per-date count podI's pre-registered headline drops — every control matches it.
    pressure = bundle["pressure_ahead"].reindex(index=dates, columns=codes).fillna(0.0)
    n_dropped = (live & (pressure >= float(ev.THRESH_HEAD))).sum(axis=1)
    print(
        f"headline drops {n_dropped.mean():.1f} names/day of {live.sum(axis=1).mean():.0f}"
        f"  (max {int(n_dropped.max())})"
    )

    for seed in RNG_SEEDS:
        bundle[f"rank_random_{seed}"] = pd.DataFrame(
            np.random.default_rng(seed).random(close.shape), index=close.index, columns=codes
        )
    # Left as NaN rather than filled with -inf. ``rank`` keeps NaN as NaN, so a name with no
    # history yet is simply never selected for dropping — which is the behaviour we want — while
    # an infinity in a bundle panel perturbs the harness's finite-value universe mask and shifts
    # *every* arm's book level (the excess still cancels, but the levels stop being comparable to
    # excess_dsr.py's).
    bundle["rank_momentum"] = close.pct_change(MOM_WINDOW, fill_method=None)
    bundle["rank_vol"] = close.pct_change(fill_method=None).rolling(VOL_WINDOW).std()

    def _ctl(key: str) -> Any:
        return lambda b: _weights(_drop_top_n(b[key], b["close"].notna(), n_dropped), b["close"])

    builders: dict[str, Any] = {
        "headline_avoid_screen": lambda b: ev.avoid_screen_weights(b, threshold=ev.THRESH_HEAD),
    }
    for seed in RNG_SEEDS:
        builders[f"ctl_random_s{seed}"] = _ctl(f"rank_random_{seed}")
    builders["ctl_momentum"] = _ctl("rank_momentum")
    builders["ctl_lowvol"] = _ctl("rank_vol")

    ew = ev._ew_arm(bundle, ppy, "controls")
    ew_oos = ew.detail["oos_returns"]

    arms: dict[str, dict[str, Any]] = {}
    for name, builder in builders.items():
        print(f"== {name} ==")
        res = ev._run(
            builder,
            bundle,
            market=ev.MARKET,
            fee_bps=None,
            cost_scenario=ev.COST_SCENARIO,
            exp_id=f"podI_controls_{name}",
        )
        oos = res.detail["oos_returns"]
        common = oos.index.intersection(ew_oos.index)
        excess = (oos.reindex(common) - ew_oos.reindex(common)).dropna()
        g = deflated_sharpe_gate(excess, 84, periods_per_year=ppy)
        arms[name] = {
            "book": _stats(oos, ppy),
            "excess": _stats(excess, ppy),
            "turnover": float(annualized_turnover(builder(bundle), ppy)),
            "dsr_on_excess_84": {"severity": g.severity.value, "prob": g.detail.get("prob")},
        }
        e = arms[name]["excess"]
        print(
            f"   excess Sharpe {e.get('sharpe', float('nan')):+.2f}  "
            f"ann {e.get('ann_return', float('nan')):+.3%}  DSR {g.severity.value}"
        )

    hs = arms["headline_avoid_screen"]["excess"].get("sharpe", float("nan"))
    ctls = {
        k: v["excess"].get("sharpe", float("nan"))
        for k, v in arms.items()
        if k != "headline_avoid_screen"
    }
    worst_gap = min(hs - v for v in ctls.values())
    beaten = [k for k, v in ctls.items() if not (hs > v + MARGIN)]
    judged = {
        "verdict": "PASS" if not beaten else "REJECT",
        "headline_excess_sharpe": hs,
        "control_excess_sharpes": ctls,
        "smallest_margin_over_a_control": worst_gap,
        "controls_not_beaten_by_margin": beaten,
        "reading": (
            "podI's screen survives its falsification arms — the identity of the avoided names "
            "matters, not just the act of avoiding some."
            if not beaten
            else "podI's excess is not separable from count-matched controls: the screen's "
            "advantage is largely the act of holding fewer names, not which names."
        ),
    }
    out = {
        "pod": "podI_lockup_supply",
        "script": "controls.py",
        "question": "does the identity of the avoided names matter, or only the count?",
        "margin_required": MARGIN,
        "ew_basket": _stats(ew_oos, ppy),
        "arms": arms,
        "self_judgement": judged,
    }
    (HERE / "controls.json").write_text(json.dumps(out, indent=2, default=str))
    print(json.dumps(judged, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
