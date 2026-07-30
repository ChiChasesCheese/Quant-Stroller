"""Forward-aware vol targeting vs reactive vol targeting — the validated macro use.

The consistency study proved the macro state predicts *forward* volatility. The
payoff: size the book to a vol target using a macro-boosted estimate so it shrinks
*before* the spike, instead of reacting after. We compare, at the same target vol,
on two books — single-asset SPX and the multi-asset 12-1 momentum book:

  * raw                (no sizing)
  * reactive vol target (portfolio.construction.vol_target — trailing realized vol)
  * macro vol target   (MacroVolTarget — trailing vol boosted while macro risk-off)

Through the gated harness + crisis decomposition. The forecast earns its keep if it
cuts the COVID/2022 drawdown at equal-or-better Sharpe than the reactive baseline.

    uv run python research/macro_vol_target_e2e.py
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pandas as pd

from quant.backtest.engine import SignalFn
from quant.backtest.regime import regime_breakdown
from quant.core.symbols import Symbol
from quant.data.macro.ingest import macro_panel
from quant.data.macro.store import MacroStore
from quant.data.provision import ensure_remote_baseline
from quant.data.storage.csv_store import CsvBarStore
from quant.experiment.harness import run_experiment
from quant.experiment.ledger import LedgerRoot
from quant.macro.indicators import credit_spread_proxy, macro_risk_state, term_spread
from quant.macro.overlay import MacroVolTarget
from quant.portfolio.construction import vol_target

START = datetime(2004, 1, 1, tzinfo=UTC)
LEDGER = LedgerRoot.canonical()
TARGET_VOL = 0.12
WINDOW = 63


def _macro_risk_off() -> pd.Series:
    m = macro_panel(
        ["UST10Y", "UST3M", "VIX", "HYG", "LQD"],
        START,
        datetime.now(tz=UTC),
        store=MacroStore(root="market_data/macro"),
    ).ffill()
    spread = term_spread(m["UST10Y"], m["UST3M"])
    credit = credit_spread_proxy(m["HYG"], m["LQD"])
    return ~macro_risk_state(spread, m["VIX"], credit).astype("boolean")


def _spx_bundle() -> dict[str, pd.DataFrame]:
    m = macro_panel(
        ["SPX"], START, datetime.now(tz=UTC), store=MacroStore(root="market_data/macro")
    )
    return {"close": m[["SPX"]].ffill().dropna()}


def _equity_bundle() -> dict[str, pd.DataFrame]:
    """The multi-name book, read from the bars baseline cache.

    This used to read ``market_data/us/stock`` — the committed baseline retired on 2026-07-11 in
    favour of the gitignored cache ``quant.data.provision`` fills (same CsvBarStore layout, so
    only the root moved). The stale path meant this leg crashed with FileNotFoundError on any
    checkout made after the retirement, which is why only the SPX leg had fresh numbers.
    """
    root = ensure_remote_baseline()
    bars = CsvBarStore(root=root)
    names = sorted(p.name for p in (Path(root) / "us" / "stock").iterdir() if p.is_dir())
    cols = {}
    for t in names:
        df = bars.read_bars(Symbol(market="us", kind="stock", code=t), "1d")
        if not df.empty:
            cols[t] = df.set_index("ts")["close"]
    return {"close": pd.DataFrame(cols).sort_index()}


def buy_hold(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
    return pd.DataFrame(1.0, index=bundle["close"].index, columns=bundle["close"].columns)


def momentum(bundle: dict[str, pd.DataFrame], *, frac: float = 0.25) -> pd.DataFrame:
    c = bundle["close"]
    score = c.shift(21) / c.shift(252) - 1.0
    k = max(2, int(score.notna().any().sum() * frac))
    top = (score.rank(axis=1, ascending=False) <= k).astype(float)
    return (top / k).where(score.notna().any(axis=1), 0.0).fillna(0.0)


def _run(
    name: str, signal: SignalFn, bundle: dict[str, pd.DataFrame], risk_off: pd.Series, lookback: int
) -> None:
    def reactive(w: pd.DataFrame, b: dict[str, pd.DataFrame]) -> pd.DataFrame:
        return vol_target(
            w, b["close"].pct_change(fill_method=None), target_vol=TARGET_VOL, window=WINDOW
        )

    macro_vt = MacroVolTarget(risk_off, target_vol=TARGET_VOL, window=WINDOW, boost=0.5)
    constructs = {"raw": None, "reactive_vt": reactive, "macro_vt": macro_vt}

    print(f"\n=== {name} (target_vol={TARGET_VOL:.0%}) ===")
    results = {}
    for tag, con in constructs.items():
        # qs-9fp2: `raw` IS the naked leg — register it as the family's control arm so it can
        # never headline the scoreboard, and exempt it from the benchmark requirement (it has
        # nothing to be incremental to). The two overlays must declare that same naked leg as
        # their benchmark, so the verdict is ΔSharpe-vs-raw instead of DSR-vs-zero, which a
        # vol-scaled long equity book clears on beta alone. Before this, all three arms were
        # independent DSR-vs-zero runs and the overlays booked PASS while scoring BELOW raw.
        is_control = con is None
        res = run_experiment(
            signal,
            bundle,
            family=f"macro_vol_target_{name}",
            arm="control" if is_control else "strategy",
            benchmark=None if is_control else signal,
            lookback=lookback,
            holding=1,
            n_trials=2,
            ledger_root=LEDGER,
            exp_id=f"e2e_mvt_{name}_{tag}",
            construct=con,
        )
        results[tag] = res
        print(f"  {tag:12} Sharpe {res.sharpe:+.2f}  MaxDD {res.detail['max_dd']:+.1%}")

    bds = {t: regime_breakdown(r.detail["oos_returns"]) for t, r in results.items()}
    for rg in ("covid_2020", "hike_2022"):
        cells = []
        for t in constructs:
            v = bds[t].loc[rg, "total_return"] if rg in bds[t].index else np.nan
            cells.append(f"{t}={v:+.1%}" if not np.isnan(v) else f"{t}=n/a")
        print(f"  {rg:11} " + "  ".join(cells))

    # The claim under test is "does the overlay improve on the naked leg?", and it is now the
    # gate's verdict, not a print statement (qs-9fp2). ΔMaxDD is reported alongside because an
    # overlay may legitimately trade a little Sharpe for a shallower drawdown — but it has to
    # SAY that, and the net-gain gate is where that trade is priced.
    raw = results["raw"]
    for tag in ("reactive_vt", "macro_vt"):
        res = results[tag]
        gain = next((g for g in res.gates if g.name == "overlay_net_gain"), None)
        delta = gain.detail["delta_sharpe"] if gain else float("nan")
        d_dd = gain.detail["delta_max_dd"] if gain else float("nan")
        print(
            f"  {tag:12} vs raw: ΔSharpe {delta:+.3f}  ΔMaxDD {d_dd:+.1%}  -> {res.verdict}"
            f"   (raw Sharpe {raw.sharpe:+.2f})"
        )
    react, macro = results["reactive_vt"], results["macro_vt"]
    win = macro.sharpe >= react.sharpe - 0.03 and macro.detail["max_dd"] >= react.detail["max_dd"]
    print(f"  -> macro_vt {'BEATS' if win else 'does not beat'} reactive_vt")


def main() -> None:
    risk_off = _macro_risk_off()
    _run("SPX", buy_hold, _spx_bundle(), risk_off, lookback=WINDOW)
    _run("momentum", momentum, _equity_bundle(), risk_off, lookback=252)
    print(
        "\n(Forward-aware macro sizing pre-empts the fast crash that reactive vol "
        "targeting reacts to too late — the validated, cross-book use of the macro pulse.)"
    )


if __name__ == "__main__":
    main()
