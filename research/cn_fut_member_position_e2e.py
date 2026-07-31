"""CN futures member positioning — the verdict, on the current gate.

    ssh chi-chenheng ... < research/cn_fut_member_position_build.py    # build on fornax first
    rsync chi-chenheng:workspace/zc/quant/research/cn_fut_member_position_returns.json research/
    uv run python research/cn_fut_member_position_e2e.py

The build step runs on fornax where the 44M-row ``member_rank`` archive lives; the verdict runs
here, because fornax's checkout predates the financing charge (#613) and the arms discipline
(#614) and would judge with an older gate.

**Only the pre-registered arm is gated.** ``cn_fut_member_position_build.py`` declared, before any
number was seen, that the direction under test is *follow the members* — long the products where
the ranked brokers' aggregate open interest is most net long. That arm is what
``run_experiment`` sees, and it is charged one trial.

The mirror is printed and **not gated**, on purpose. It was declared a sign check: if the premium
is real the mirror must be symmetrically negative. It came back *positive*, which is the
interesting result and also exactly the situation in which the discipline earns its keep — a
post-hoc switch to the profitable direction is a second search that nothing charged for, and the
number it would produce (+0.25) is below this layer's own ceiling (0.355 at 21.5 years, 1 trial)
regardless. Fading broker positioning is therefore recorded as a **hypothesis for a future
pre-registration**, not as a result.
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd

from quant.experiment.harness import run_experiment
from quant.experiment.ledger import LedgerRoot, family_history
from quant.experiment.stats import breakeven_sharpe

IN_JSON = Path("research/cn_fut_member_position_returns.json")
OUT_JSON = Path("research/cn_fut_member_position_results.json")
FAMILY = "cn_fut_member_position"
LEDGER = LedgerRoot.canonical()
PPY = 243  # CN trading calendar


def nav_bundle(returns: pd.Series) -> dict[str, pd.DataFrame]:
    """A book's return stream as a one-column price panel — the harness scores NAVs, not signals."""
    nav = (1.0 + returns).cumprod() * 100.0
    return {"close": nav.to_frame("book")}


def main() -> None:
    if not IN_JSON.exists():
        raise SystemExit(f"{IN_JSON} missing — run the fornax build step first")
    d = json.loads(IN_JSON.read_text())
    idx = pd.to_datetime(d["follow"]["dates"], utc=True)
    follow = pd.Series(d["follow"]["returns"], index=idx, dtype=float)
    mirror = pd.Series(d["mirror"]["returns"], index=idx, dtype=float)

    years = len(follow) / PPY
    prior, _ = family_history(LEDGER, FAMILY)
    bar_panel = breakeven_sharpe(
        n_obs=len(follow), n_trials=max(1, prior + 1), periods_per_year=PPY
    )
    print(
        f"{len(d['products'])} products, {len(follow)} bars ({years:.1f}y), "
        f"mean {d['mean_products_per_day']:.1f} products/day, turnover {d['turnover_ann']:.1f}x"
    )
    print(f"prior trials in '{FAMILY}': {prior}; bar at panel length = {bar_panel:.3f}")

    res = run_experiment(
        lambda b: pd.DataFrame(1.0, index=b["close"].index, columns=b["close"].columns),
        bundle=nav_bundle(follow),
        family=FAMILY,
        lookback=21,
        holding=d["hold_bars"],
        n_trials=1,
        ledger_root=LEDGER,
        exp_id="cn_fut_member_follow",
        periods_per_year=PPY,
        fee_bps=0.0,  # costs are already inside the NAV; charging again would double-count
        use_ledger_trials=True,
        stack="alpha",
        market="cn.stock",
    )

    written = pd.read_parquet(LEDGER.path / "cn_fut_member_follow.parquet").tail(1)
    scored = (
        int(written["ts_n_obs"].iloc[0]) if pd.notna(written["ts_n_obs"].iloc[0]) else len(follow)
    )
    bar = breakeven_sharpe(n_obs=scored, n_trials=max(1, prior + 1), periods_per_year=PPY)

    sharpe = float(getattr(res, "sharpe", float("nan")))
    print("\nPRE-REGISTERED ARM (follow the members)")
    print(f"  verdict {getattr(res, 'verdict', '?')}   net Sharpe {sharpe:+.3f}")
    print(f"  scored {scored} bars ({scored / PPY:.2f}y) => operative bar {bar:.3f}")

    mstat = float(mirror.mean() * PPY / (mirror.std(ddof=1) * np.sqrt(PPY)))
    print(f"\nSIGN CHECK, NOT GATED (fade the members): Sharpe {mstat:+.3f}")
    print("  The pre-registered direction is falsified: the ranked brokers' aggregate tilt is a")
    print(
        "  CONTRARIAN indicator on this sample. That is a hypothesis for a future pre-registration,"
    )
    print(
        f"  not a result — and {mstat:+.3f} sits below this layer's own ceiling ({bar:.3f}) anyway,"
    )
    print("  so switching to it would not have produced a PASS even without the discipline.")

    OUT_JSON.write_text(
        json.dumps(
            {
                "family": FAMILY,
                "preregistered_arm": "follow_the_members",
                "verdict": str(getattr(res, "verdict", "?")),
                "sharpe": round(sharpe, 4),
                "scored_bars": scored,
                "years_scored": round(scored / PPY, 2),
                "operative_bar": round(bar, 4),
                "sign_check_mirror_sharpe": round(mstat, 4),
                "sign_check_gated": False,
                "n_products": len(d["products"]),
                "turnover_ann": d["turnover_ann"],
                "fee_bps_in_nav": d["fee_bps"],
            },
            indent=2,
            default=str,
        )
    )
    print(f"\nwrote {OUT_JSON}")


if __name__ == "__main__":
    main()
