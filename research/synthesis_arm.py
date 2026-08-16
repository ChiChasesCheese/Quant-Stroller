"""qs-ijga A/B: does the SAME factor pool survive the gate when it is aggregated instead of
selected? Answers "are our REJECTs dying of the factors, or of how we organised the campaign?"

The control arm already exists in the ledger: ``research/library_battery.py`` runs the ta pool
one indicator at a time, charging ``charge_batch(pool x 2)`` (direction is searched, so x2), and
``family_history`` accumulates that across runs — ``tabat_us_tsfresh_*`` rows sit at
``n_trials_effective`` 3088 / 3474 with ``dsr_prob`` ~1e-13. Under that accounting a single
factor essentially cannot pass, whatever its Sharpe.

This is the treatment arm: the identical pool enters ONE model as features, produces ONE result,
and is charged ``charge_synthesis`` — the synthesiser's own hyper-parameter grid, not the pool
size (qs-ijga). To keep the comparison honest rather than flattering, the arm is deliberately
built with nothing to tune:

* **no IC pre-screen.** ``screen_pool`` drops factors below an IC floor; that is selection, and
  keeping it would smuggle the pool-sized charge back in through feature selection. Every
  computable indicator goes in.
* **PIT direction, not searched direction.** The control arm flips a factor's sign by its
  full-sample IC (hence its x2 charge). Here the sign at time t comes from an EXPANDING-window
  rank IC computed strictly before t, shifted — no lookahead, and no knob.
* **equal weight.** No IC weighting, no ridge, no lookback. ``hyperparam_grid = 1``, the
  smallest charge the mint will issue: if the aggregated arm still fails at a charge of 1, the
  factors are the problem and no accounting fix rescues them.

Run (US committed baseline, offline, no fornax needed):

    uv run python research/synthesis_arm.py

    uv run python research/synthesis_arm.py --market cn.stock   # on fornax, jqdata PIT panels
"""

from __future__ import annotations

import argparse
import hashlib
import json
import signal
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pandas as pd

from quant import vault
from quant.alpha.library import compute_ta, load_ta
from quant.data.baseline import load_us_stock_panels
from quant.experiment.battery import SynthesisSpec, resolve_charge, synthesis_provenance
from quant.experiment.vault_gate import gate_vault_factor

ROOT = Path(__file__).resolve().parents[1]
FWD = 5


def load_panels(market: str, start: str, cn_universe: str) -> dict[str, pd.DataFrame]:
    """Same two sources ``library_battery.py`` uses, so both arms see identical panels."""
    if market == "cn.stock":
        from quant.data.panel import ohlcv_panels

        since = datetime.fromisoformat(start).replace(tzinfo=UTC)
        return ohlcv_panels("cn.stock", since, datetime.now(tz=UTC), cn_universe=cn_universe)
    return load_us_stock_panels()


def pit_directed_rank(factor: pd.DataFrame, close: pd.DataFrame, fwd: int) -> pd.DataFrame:
    """Rank-pct normalise, then orient by the sign of an EXPANDING rank IC known before t.

    The control arm picks a factor's sign from its whole-sample IC and honestly pays x2 for it.
    Doing that here would be lookahead (the treatment arm is one result, so a searched sign is
    not separately charged — it has to be causal instead). Cross-sectional rank IC per bar is
    averaged expanding, then shifted by ``fwd + 1`` so the sign in force at t used only returns
    that had already realised."""
    ranked = factor.rank(axis=1, pct=True)
    fwd_ret = close.pct_change(fwd, fill_method=None).shift(-fwd)
    per_bar = ranked.corrwith(fwd_ret, axis=1, method="spearman")
    # expanding mean of realised IC, then lag past the forward window it was measured over
    known = per_bar.expanding(min_periods=60).mean().shift(fwd + 1)
    sign = np.sign(known).replace(0.0, np.nan).ffill().fillna(1.0)
    return ranked.mul(sign, axis=0)


def build(market: str, start: str, cn_universe: str, spec_timeout: int, limit: int | None):
    # A per-spec wall-clock budget needs its handler INSTALLED: Python's default SIGALRM
    # disposition terminates the process, so `signal.alarm()` alone silently kills the run
    # at the first slow indicator (ta's parabolic SAR loops per row) instead of skipping it.
    # Mirrors research/library_battery.py's _alarm.
    def _alarm(_sig: int, _frm: object) -> None:
        raise TimeoutError(f"spec exceeded {spec_timeout}s wall-clock budget")

    signal.signal(signal.SIGALRM, _alarm)

    panels = load_panels(market, start, cn_universe)
    close = panels["close"]
    specs = load_ta()
    names = sorted(specs)[:limit] if limit else sorted(specs)
    print(
        f"pool: {len(names)} ta specs | panel {close.shape} {close.index[0].date()}"
        f"->{close.index[-1].date()}",
        flush=True,
    )

    # Streaming accumulation, NOT a list of panels: 77 factors x (5682 x 823) float64 is ~3GB
    # resident and several times that once stacked, which OOMs. Running sum + running count of
    # non-missing gives the identical equal-weight mean with two panels in memory.
    total = pd.DataFrame(0.0, index=close.index, columns=close.columns)
    count = pd.DataFrame(0, index=close.index, columns=close.columns, dtype="int32")
    used: list[str] = []
    skipped: dict[str, str] = {}
    for i, name in enumerate(names, 1):
        try:
            signal.alarm(spec_timeout)
            try:
                feats, sk = compute_ta({name: specs[name]}, panels)
            finally:
                signal.alarm(0)
            if name in sk:
                skipped[name] = str(sk[name])
                continue
            d = pit_directed_rank(feats[name], close, FWD).reindex(
                index=close.index, columns=close.columns
            )
            present = d.notna()
            total = total.add(d.fillna(0.0))
            count = count.add(present.astype("int32"))
            used.append(name)
            del feats, d, present
        except Exception as exc:  # never silently drop — a skip is reported
            skipped[name] = f"{type(exc).__name__}: {exc}"
        print(f"  {i}/{len(names)} {name[:44]:44s} usable={len(used)}", flush=True)

    if len(used) < 2:
        raise SystemExit(f"only {len(used)} usable factors — nothing to aggregate")

    # equal-weight mean of PIT-oriented rank-pct panels, re-ranked to a clean cross-section
    composite = total.div(count.where(count > 0)).rank(axis=1, pct=True)
    return composite, used, skipped, close


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--market", default="us.stock")
    ap.add_argument("--start", default="2010-01-01")
    ap.add_argument("--cn-universe", default="zz1000")
    ap.add_argument("--holding", type=int, default=21)
    ap.add_argument("--frac", type=float, default=0.2)
    ap.add_argument("--spec-timeout", type=int, default=120)
    ap.add_argument("--limit", type=int, default=None, help="smoke only; does NOT cut the charge")
    ap.add_argument("--ledger-root", default=str(ROOT / "research"))
    args = ap.parse_args()

    composite, used, skipped, close = build(
        args.market, args.start, args.cn_universe, args.spec_timeout, args.limit
    )

    # The feature set is declared by hashing the exact pool that went in — the audit hook that
    # makes "this was aggregation, not selection" checkable after the fact.
    sha = hashlib.sha256("\n".join(sorted(used)).encode()).hexdigest()
    spec = SynthesisSpec(hyperparam_grid=1, n_features=len(used), feature_set_sha=sha)
    honest = resolve_charge(1, synthesis=spec)
    prov = synthesis_provenance(1, n_features=len(used), feature_set_sha=sha)
    print(
        f"\ncharge: {int(honest)} (aggregation, {len(used)} features, grid=1) "
        f"vs selection would be {2 * len(used)}",
        flush=True,
    )

    market_short = args.market.split(".")[0]
    exp_id = f"synth_{market_short}_ta_equalweight"
    long_fmt = (
        composite.rename_axis(index="datetime", columns="instrument")
        .stack(future_stack=True)
        .rename("value")
        .reset_index()
        .dropna()
    )
    vault.save_factor(
        long_fmt,
        vault.FactorMeta(
            factor_id=exp_id,
            name="ta pool equal-weight composite (PIT-directed)",
            family="synth_ta",
            source="research/synthesis_arm.py (qs-ijga)",
            recipe="mean of PIT-sign-oriented rank-pct over the whole ta pool, re-ranked",
            metrics={"n_features": len(used)},
            extra=prov,
        ),
        root=None,
        overwrite=True,
    )
    res = gate_vault_factor(
        exp_id,
        {"close": close},
        ledger_root=Path(args.ledger_root),
        lookback=FWD,
        holding=args.holding,
        frac=args.frac,
        long_short=True,
        n_trials=int(honest),
        family="synth_ta",
        market=args.market,
        exp_id=exp_id,
    )
    out = {
        "exp_id": exp_id,
        "market": args.market,
        "verdict": res.verdict,
        "sharpe": float(res.sharpe),
        "n_features": len(used),
        "skipped": len(skipped),
        **prov,
        "selection_charge_would_be": 2 * len(used),
    }
    print("\n" + json.dumps(out, indent=2, ensure_ascii=False), flush=True)
    dest = ROOT / "research" / "logs" / f"synthesis_arm_{market_short}.json"
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(json.dumps({**out, "features": used}, indent=2), encoding="utf-8")
    print(f"saved {dest}", flush=True)


if __name__ == "__main__":
    main()
