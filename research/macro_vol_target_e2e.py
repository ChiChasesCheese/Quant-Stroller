"""Forward-aware vol targeting vs reactive vol targeting — the validated macro use.

The consistency study proved the macro state predicts *forward* volatility. The
payoff: size the book to a vol target using a macro-boosted estimate so it shrinks
*before* the spike, instead of reacting after. We compare, at the same target vol,
on SPX:

  * raw buy & hold
  * reactive vol target (portfolio.construction.vol_target — trailing realized vol)
  * macro vol target   (MacroVolTarget — trailing vol boosted while macro risk-off)

Through the gated harness + crisis decomposition. If the macro-aware sizer cuts the
COVID/2022 drawdown at equal-or-better Sharpe, the forecast adds real value over the
reactive baseline; if not, reactive vol targeting is already enough.

    uv run python research/macro_vol_target_e2e.py
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pandas as pd

from quant.backtest.regime import regime_breakdown
from quant.data.macro.ingest import macro_panel
from quant.data.macro.store import MacroStore
from quant.experiment.harness import run_experiment
from quant.macro.indicators import credit_spread_proxy, macro_risk_state, term_spread
from quant.macro.overlay import MacroVolTarget
from quant.portfolio.construction import vol_target

START = datetime(2004, 1, 1, tzinfo=UTC)
LEDGER = Path("research/ledger")
TARGET_VOL = 0.12
WINDOW = 63


def _setup() -> tuple[dict[str, pd.DataFrame], pd.Series]:
    store = MacroStore(root="market_data/macro")
    m = (
        macro_panel(
            ["SPX", "UST10Y", "UST3M", "VIX", "HYG", "LQD"],
            START,
            datetime.now(tz=UTC),
            store=store,
        )
        .ffill()
        .dropna(subset=["SPX"])
    )
    spread = term_spread(m["UST10Y"], m["UST3M"])
    credit = credit_spread_proxy(m["HYG"], m["LQD"])
    risk_off = ~macro_risk_state(spread, m["VIX"], credit).astype("boolean")
    return {"close": m[["SPX"]]}, risk_off


def buy_hold(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
    return pd.DataFrame(1.0, index=bundle["close"].index, columns=["SPX"])


def main() -> None:
    bundle, risk_off = _setup()
    print(
        f"SPX {bundle['close'].index[0].date()} -> {bundle['close'].index[-1].date()}  "
        f"target_vol={TARGET_VOL:.0%}\n"
    )

    def reactive(w: pd.DataFrame, b: dict[str, pd.DataFrame]) -> pd.DataFrame:
        return vol_target(
            w, b["close"].pct_change(fill_method=None), target_vol=TARGET_VOL, window=WINDOW
        )

    macro_vt = MacroVolTarget(risk_off, target_vol=TARGET_VOL, window=WINDOW, boost=0.5)

    constructs = {"raw": None, "reactive_vt": reactive, "macro_vt": macro_vt}
    results = {}
    for tag, con in constructs.items():
        res = run_experiment(
            buy_hold,
            bundle,
            family="macro_vol_target",
            lookback=WINDOW,
            holding=1,
            n_trials=2,
            ledger_root=LEDGER,
            exp_id=f"e2e_mvt_{tag}",
            construct=con,
        )
        results[tag] = res
        print(
            f"{tag:12} {res.verdict:7} Sharpe {res.sharpe:+.2f}  MaxDD {res.detail['max_dd']:+.1%}"
        )

    print("\n--- crisis decomposition (OOS total return) ---")
    print(f"{'regime':12} " + "  ".join(f"{t:>12}" for t in constructs))
    bds = {t: regime_breakdown(r.detail["oos_returns"]) for t, r in results.items()}
    for rg in ("covid_2020", "hike_2022"):
        cells = []
        for t in constructs:
            v = bds[t].loc[rg, "total_return"] if rg in bds[t].index else np.nan
            cells.append(f"{v:>+11.1%}" if not np.isnan(v) else f"{'n/a':>12}")
        print(f"{rg:12} " + "  ".join(cells))

    react, macro = results["reactive_vt"], results["macro_vt"]
    better_sharpe = macro.sharpe >= react.sharpe - 0.03
    better_dd = macro.detail["max_dd"] >= react.detail["max_dd"]  # less negative = smaller DD
    print(
        f"\nmacro_vt vs reactive_vt: Sharpe {macro.sharpe:+.2f} vs {react.sharpe:+.2f}, "
        f"MaxDD {macro.detail['max_dd']:+.1%} vs {react.detail['max_dd']:+.1%}"
    )
    print(
        "Macro forecast ADDS VALUE over reactive sizing."
        if (better_sharpe and better_dd)
        else "Macro forecast does NOT beat reactive sizing here — reactive vol target suffices."
    )


if __name__ == "__main__":
    main()
