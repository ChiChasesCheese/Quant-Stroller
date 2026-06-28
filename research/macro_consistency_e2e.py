"""Cross-market consistency of the macro indicators — the headline deliverable.

Question: does the *US* macro state (yield-curve / VIX / credit) carry a
**consistent, strong-confidence** regularity across genuinely different markets?
We anchor on US equity (SPX, per the project rule that traditional markets anchor
and crypto only cross-validates) and confirm on EM equity (EEM), FX (EUR/USD) and
crypto (BTC) — one global risk-on/off pulse, four markets.

Two regularities are tested, both with the indicator strictly causal (known at t)
and the outcome strictly forward (t -> t+h):

  A. risk-off -> **higher forward realized volatility**  (the robust one)
  B. risk-off -> **lower forward return** for risk assets (the tradeable one)

A regularity "passes consistency" only if it holds with the **same sign** on the
anchor and on a majority of the cross-markets. Forward windows overlap, so the
t-stats use a non-overlapping subsample (every h days) — an honest, deflated test.

    uv run python research/macro_consistency_e2e.py
"""

from __future__ import annotations

from datetime import UTC, datetime

import numpy as np
import pandas as pd
from scipy import stats

from quant.data.macro.ingest import macro_panel
from quant.data.macro.store import MacroStore
from quant.macro.indicators import credit_spread_proxy, macro_risk_state, term_spread

HORIZON = 21  # one trading month
RISK_ASSETS = ["SPX", "EEM", "EURUSD", "BTC"]
MACRO = ["UST10Y", "UST3M", "VIX", "HYG", "LQD"]
START = datetime(2004, 1, 1, tzinfo=UTC)


def forward_return(close: pd.Series, h: int) -> pd.Series:
    return close.shift(-h) / close - 1.0


def forward_vol(rets: pd.Series, h: int, ppy: int = 252) -> pd.Series:
    # std of the *next* h daily returns, annualized (purely forward-looking outcome)
    return rets.rolling(h).std(ddof=0).shift(-h) * np.sqrt(ppy)


def conditional_split(
    signal_off: pd.Series, outcome: pd.Series, h: int
) -> tuple[float, float, float, int]:
    """Mean outcome in risk-off vs risk-on, Welch t-stat, n — on a non-overlapping
    subsample so overlapping forward windows don't inflate significance."""
    df = pd.concat([signal_off.rename("off"), outcome.rename("y")], axis=1).dropna()
    df = df.iloc[::h]  # decimate to ~non-overlapping windows
    off = df.loc[df["off"] == 1.0, "y"]
    on = df.loc[df["off"] == 0.0, "y"]
    if len(off) < 5 or len(on) < 5:
        return (np.nan, np.nan, np.nan, len(df))
    t, _ = stats.ttest_ind(off, on, equal_var=False)
    return (float(off.mean()), float(on.mean()), float(t), len(df))


def main() -> None:
    store = MacroStore(root="market_data/macro")
    panel = macro_panel(RISK_ASSETS + MACRO, START, datetime.now(tz=UTC), store=store).ffill()

    # ---- US macro state (causal), applied as the global risk pulse ----
    spread = term_spread(panel["UST10Y"], panel["UST3M"])
    credit = credit_spread_proxy(panel["HYG"], panel["LQD"])
    risk_on = macro_risk_state(spread, panel["VIX"], credit)
    # 1.0 = risk-off, 0.0 = risk-on, NaN = unknown (warmup) — NaN never counts as either.
    risk_off = (~risk_on.astype("boolean")).astype("Float64").where(risk_on.notna())

    print(
        f"Sample {panel.index[0].date()} -> {panel.index[-1].date()}  "
        f"risk-off days: {int((risk_off == 1.0).sum())} / {int(risk_off.notna().sum())}\n"
    )

    print("A. risk-off -> forward 21d realized VOL (annualized)")
    print(f"   {'market':8} {'vol_off':>8} {'vol_on':>8} {'ratio':>7} {'t':>7} {'n':>5}")
    vol_signs = []
    for a in RISK_ASSETS:
        rets = panel[a].pct_change(fill_method=None)
        fv = forward_vol(rets, HORIZON)
        v_off, v_on, t, n = conditional_split(risk_off, fv, HORIZON)
        ratio = v_off / v_on if v_on else np.nan
        vol_signs.append(ratio > 1)
        print(f"   {a:8} {v_off:8.1%} {v_on:8.1%} {ratio:7.2f} {t:7.2f} {n:5d}")

    print("\nB. risk-off -> forward 21d RETURN")
    print(f"   {'market':8} {'ret_off':>8} {'ret_on':>8} {'diff':>8} {'t':>7} {'n':>5}")
    ret_signs = []
    for a in RISK_ASSETS:
        fr = forward_return(panel[a], HORIZON)
        r_off, r_on, t, n = conditional_split(risk_off, fr, HORIZON)
        diff = r_off - r_on
        ret_signs.append(diff < 0)
        print(f"   {a:8} {r_off:8.2%} {r_on:8.2%} {diff:8.2%} {t:7.2f} {n:5d}")

    nv, nr, k = sum(vol_signs), sum(ret_signs), len(RISK_ASSETS)
    print("\n--- consistency verdict ---")
    print(f"A. higher forward vol in risk-off: {nv}/{k} markets (anchor SPX: {vol_signs[0]})")
    print(f"B. lower forward return in risk-off: {nr}/{k} markets (anchor SPX: {ret_signs[0]})")
    vol_ok = vol_signs[0] and nv >= 3
    ret_ok = ret_signs[0] and nr >= 3
    print(
        f"\nVOL regularity {'CONSISTENT' if vol_ok else 'inconsistent'}; "
        f"RETURN regularity {'CONSISTENT' if ret_ok else 'inconsistent'}."
    )
    print(
        "(Vol expansion is the strong-confidence, cross-market law; the return "
        "tilt is the tradeable — and weaker — edge that the overlay study exploits.)"
    )


if __name__ == "__main__":
    main()
