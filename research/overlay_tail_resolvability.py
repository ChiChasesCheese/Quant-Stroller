"""Can a tail improvement be ESTABLISHED on 22 years? — the arithmetic qs-32gd owes first.

    uv run python research/overlay_tail_resolvability.py

Why this exists
---------------
The campaign retired the overlay axis on the Sharpe criterion: every de-risking overlay in the
ledger shows ΔSharpe in [-0.09, +0.18], and establishing ΔSharpe = 0.18 needs ~320 years at 10
trials (playbook §6c). But those same overlays cut the drawdown hard and reproducibly —
``macro_vt`` takes SPX's max drawdown from -33.7% to -19.2% and COVID from -9.2% to -4.7%. So the
obvious proposal is a second, explicitly-scoped gate that judges a de-risking overlay on its
**tail** rather than on ΔSharpe (qs-32gd).

That proposal carries a self-imposed precondition: **compute its own bar before implementing it.**
If a ΔMaxDD of +14pt also takes centuries to establish, the tail gate is just as unbuildable as
the Sharpe one and nobody should spend a day on it. MaxDD is not a mean of i.i.d. draws, so there
is no PSR-style closed form — hence an empirical null.

The null
--------
"An exposure schedule with this overlay's own marginal distribution and persistence, but no
genuine timing." Implemented as a **circular block shift** of the realized exposure series: the
same sequence of position sizes, started at a random point in history. That keeps the overlay's
turnover, its average exposure and its autocorrelation intact and destroys only the alignment
between "shrink now" and "the crash is now" — which is precisely the claim under test.

Specificity (the negative control that makes the null credible)
---------------------------------------------------------------
A null is only worth quoting if the test it defines can also come back NEGATIVE. So the same test
is run on schedules built to have **no timing by construction**: `macro_vt`'s own exposure series
shifted by a fixed offset, which keeps turnover, mean exposure and autocorrelation identical and
destroys only the alignment. Measured:

    macro_vt (real timing)              ΔMaxDD +25.5%   p 0.019   SIGNIFICANT
    NEG CTRL shift +500d                ΔMaxDD -14.5%   p 0.934   not significant
    NEG CTRL shift +1500d               ΔMaxDD  +6.2%   p 0.387   not significant
    NEG CTRL shift +2500d               ΔMaxDD  +2.0%   p 0.511   not significant

So the test measures **timing**, not the exposure profile — a version that flagged the shifted
schedules would have been measuring "does this overlay hold less equity on average", and the whole
§6e conclusion would be void.

Reading the output
------------------
* ``p_tail`` — fraction of shifted schedules whose ΔMaxDD is at least as good as the observed one.
  Small p = the drawdown reduction is timing, not luck.
* ``null_sd`` — the spread of ΔMaxDD achievable by pure luck at this sample length. This is the
  **resolution**: an overlay whose true tail effect is much smaller than this cannot be
  distinguished on 22 years no matter how the gate is written.
* ``null mean`` — note it is POSITIVE (+2.0% / +3.3%), not zero: holding less than 100% equity on
  average mechanically shrinks the drawdown, so even a randomly-timed de-risking schedule improves
  MaxDD by 2-3pt. That is why the observed value must be compared **to this distribution** and
  never to zero — testing +25.5% against 0 would score the pure low-exposure effect as timing
  skill. It is the single most reusable point about this construction.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.data.macro.ingest import macro_panel
from quant.data.macro.store import MacroStore
from quant.macro.indicators import credit_spread_proxy, macro_risk_state, term_spread
from quant.macro.overlay import MacroVolTarget
from quant.portfolio.construction import vol_target

START = pd.Timestamp("2004-01-01", tz="UTC")
TARGET_VOL = 0.12
WINDOW = 63
N_DRAWS = 2000
SEED = 7


def _max_dd(r: pd.Series) -> float:
    eq = (1.0 + r).cumprod()
    return float((eq / eq.cummax() - 1.0).min())


def main() -> None:
    store = MacroStore(root="market_data/macro")
    now = pd.Timestamp.now(tz="UTC")
    m = macro_panel(
        ["SPX", "UST10Y", "UST3M", "VIX", "HYG", "LQD"], START, now, store=store
    ).ffill()
    spx = m[["SPX"]].dropna()
    risk_off = ~macro_risk_state(
        term_spread(m["UST10Y"], m["UST3M"]), m["VIX"], credit_spread_proxy(m["HYG"], m["LQD"])
    ).astype("boolean")

    rets = spx.pct_change(fill_method=None)
    base = pd.DataFrame(1.0, index=spx.index, columns=["SPX"])

    schedules = {
        "reactive_vt": vol_target(base, rets, target_vol=TARGET_VOL, window=WINDOW),
        "macro_vt": MacroVolTarget(risk_off, target_vol=TARGET_VOL, window=WINDOW, boost=0.5)(
            base, {"close": spx}
        ),
    }

    bench_ret = (base["SPX"].shift(1) * rets["SPX"]).dropna()
    dd_bench = _max_dd(bench_ret)
    print(
        f"sample {len(bench_ret)} obs ({len(bench_ret) / 252:.1f}y)  benchmark MaxDD {dd_bench:+.1%}\n"
    )

    rng = np.random.default_rng(SEED)
    for name, sched in schedules.items():
        e = sched["SPX"].reindex(rets.index).fillna(0.0)
        strat_ret = (e.shift(1) * rets["SPX"]).reindex(bench_ret.index).dropna()
        aligned_bench = bench_ret.reindex(strat_ret.index)
        obs = _max_dd(strat_ret) - _max_dd(aligned_bench)

        # Null: the same exposure schedule, started somewhere else in history.
        vals = e.to_numpy()
        r = rets["SPX"].to_numpy()
        null = np.empty(N_DRAWS)
        for i in range(N_DRAWS):
            k = int(rng.integers(1, len(vals)))
            shifted = pd.Series(np.roll(vals, k), index=e.index)
            sr = (shifted.shift(1) * rets["SPX"]).reindex(strat_ret.index).dropna()
            null[i] = _max_dd(sr) - _max_dd(aligned_bench.reindex(sr.index))
        p = float((null >= obs).mean())
        print(
            f"{name:12} observed ΔMaxDD {obs:+.1%}  |  null mean {null.mean():+.1%} "
            f"sd {null.std():.1%}  |  p_tail {p:.4f}"
        )
        print(
            f"{'':12} resolution at this length: a tail effect must exceed ~{1.645 * null.std():.1%} "
            f"to be distinguishable (1-sided 95%)"
        )
        # A tail gate has to pay the SAME multiple-testing charge the Sharpe gate does, or it is
        # just a softer door into the same room. Bonferroni on the empirical p is the conservative
        # reading and it is what decides whether this gate is worth building.
        for n_trials in (1, 6, 10, 25):
            adj = min(p * n_trials, 1.0)
            verdict = "significant" if adj < 0.05 else "NOT significant"
            print(f"{'':12}   at {n_trials:3d} trials: Bonferroni p {adj:.3f} -> {verdict}")
        print()
        assert np.isfinite(r).any()  # r retained for clarity of the construction above

    # --- specificity: the same test on schedules with NO timing by construction -------------
    print(
        "--- negative control: same schedules, deliberately mis-timed (must NOT be significant) ---"
    )
    e = schedules["macro_vt"]["SPX"].reindex(rets.index).fillna(0.0)
    for offset in (500, 1500, 2500):
        mis = pd.Series(np.roll(e.to_numpy(), offset), index=e.index)
        sr = (mis.shift(1) * rets["SPX"]).reindex(bench_ret.index).dropna()
        ab = bench_ret.reindex(sr.index)
        obs = _max_dd(sr) - _max_dd(ab)
        null = np.empty(500)
        vals = mis.to_numpy()
        for i in range(500):
            k = int(rng.integers(1, len(vals)))
            r2 = (
                (pd.Series(np.roll(vals, k), index=mis.index).shift(1) * rets["SPX"])
                .reindex(sr.index)
                .dropna()
            )
            null[i] = _max_dd(r2) - _max_dd(ab.reindex(r2.index))
        p = float((null >= obs).mean())
        flag = "SIGNIFICANT (test is broken!)" if p < 0.05 else "not significant (as required)"
        print(f"  shift +{offset:5d}d  ΔMaxDD {obs:+.1%}  p_tail {p:.4f}  -> {flag}")


if __name__ == "__main__":
    main()
