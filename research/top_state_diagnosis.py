"""Why did every 逃顶 top-state fail? — timing forensics, not another backtest.

The gate said REJECT; this asks *why*. Three questions per state, all answered on
the raw state vs the book, with no fitting:

1. **Does it fire where the pain is?** Share of the book's worst-decile drawdown
   days that the state covers, vs the unconditional base rate. A state that adds
   nothing scores ~1.0 (lift); a useful top-state scores >1.
2. **Does it lead or trail the peak?** For every major equity peak (a running-max
   day followed by a >15% fall), the signed distance in trading days to the
   nearest state activation. Negative = fired before the top (useful), positive =
   fired after (a bear-market coincident indicator, which the naive baselines
   already are).
3. **Is the conditional forward return actually worse?** Mean/median forward
   21d/63d book return on state-on vs state-off days. This is the quantity the
   overlay monetizes; if it is not negative, the overlay cannot help.

    uv run python research/top_state_diagnosis.py
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))

from top_funding_saturation_e2e import spot_close_panel
from top_issuance_supply_e2e import nearhigh_state
from top_news_elasticity_e2e import sentiment_panel
from top_overlay_e2e import drawdown_state, load_close, ma200_state, momentum

from quant.alpha.top_states import (
    funding_saturation_state,
    issuance_supply_state,
    news_elasticity_state,
)
from quant.config import PROJECT_ROOT
from quant.data.funding import annualized_funding, load_funding
from quant.data.issuance.store import IssuanceStore


def book_returns(close: pd.DataFrame) -> pd.Series:
    """Naked committed book return (causal: yesterday's weights, today's move)."""
    w = momentum({"close": close})
    rets = close.pct_change(fill_method=None)
    return (w.shift(1) * rets).sum(axis=1, min_count=1).fillna(0.0)


def _drawdown(returns: pd.Series) -> pd.Series:
    eq = (1 + returns).cumprod()
    return eq / eq.cummax() - 1.0


def pain_lift(state: pd.Series, returns: pd.Series, *, q: float = 0.10) -> tuple[float, float]:
    """(coverage of worst-decile drawdown days, lift vs unconditional base rate)."""
    dd = _drawdown(returns)
    pain = dd <= dd.quantile(q)
    on = (state.reindex(returns.index).fillna(0.0) > 0).astype(bool)
    base = float(on.mean())
    cov = float(on[pain].mean()) if pain.any() else float("nan")
    return cov, (cov / base if base > 0 else float("nan"))


def major_peaks(returns: pd.Series, *, min_fall: float = 0.15) -> list[pd.Timestamp]:
    """Running-max days followed by a >= min_fall drawdown before a new high."""
    eq = (1 + returns).cumprod()
    peaks = []
    running_max, peak_date = -np.inf, None
    for date, value in eq.items():
        if value >= running_max:
            if peak_date is not None and running_max > 0:
                trough = eq.loc[peak_date:date].min()
                if trough / running_max - 1.0 <= -min_fall:
                    peaks.append(peak_date)
            running_max, peak_date = value, date
    return peaks


def lead_lag(state: pd.Series, peaks: list[pd.Timestamp], index: pd.DatetimeIndex) -> list[int]:
    """Trading days from each peak to the nearest state activation (neg = early)."""
    on_dates = index[(state.reindex(index).fillna(0.0) > 0).to_numpy()]
    if len(on_dates) == 0:
        return []
    pos = pd.Series(np.arange(len(index)), index=index)
    out = []
    for p in peaks:
        if p not in pos.index:
            continue
        deltas = pos.reindex(on_dates).to_numpy() - pos[p]
        out.append(int(deltas[np.abs(deltas).argmin()]))
    return out


def conditional_forward(state: pd.Series, returns: pd.Series, horizon: int) -> tuple[float, float]:
    """(mean forward return | state on, | state off) over `horizon` trading days."""
    fwd = returns.rolling(horizon).sum().shift(-horizon)
    on = state.reindex(returns.index).fillna(0.0) > 0
    return float(fwd[on].mean()), float(fwd[~on].mean())


def diagnose(name: str, state: pd.Series, close: pd.DataFrame) -> dict[str, object]:
    rets = book_returns(close)
    peaks = major_peaks(rets)
    cov, lift = pain_lift(state, rets)
    lags = lead_lag(state, peaks, rets.index)
    on21, off21 = conditional_forward(state, rets, 21)
    on63, off63 = conditional_forward(state, rets, 63)
    return {
        "state": name,
        "on_rate": float((state > 0).mean()),
        "pain_cov": cov,
        "lift": lift,
        "n_peaks": len(peaks),
        "median_lag": float(np.median(lags)) if lags else float("nan"),
        "early_share": float(np.mean([x < 0 for x in lags])) if lags else float("nan"),
        "fwd21_on": on21,
        "fwd21_off": off21,
        "fwd63_on": on63,
        "fwd63_off": off63,
    }


def print_table(rows: list[dict[str, object]], title: str) -> None:
    print(f"\n=== {title} ===")
    print(
        f"{'state':22} {'on%':>5} {'pain_cov':>9} {'lift':>6} {'peaks':>6} "
        f"{'med_lag':>8} {'early%':>7} {'fwd21_on':>9} {'fwd21_off':>10} "
        f"{'fwd63_on':>9} {'fwd63_off':>10}"
    )
    for r in rows:
        print(
            f"{r['state']:22} {r['on_rate']:>5.0%} {r['pain_cov']:>9.0%} "
            f"{r['lift']:>6.2f} {r['n_peaks']:>6} {r['median_lag']:>8.0f} "
            f"{r['early_share']:>7.0%} {r['fwd21_on']:>+9.2%} {r['fwd21_off']:>+10.2%} "
            f"{r['fwd63_on']:>+9.2%} {r['fwd63_off']:>+10.2%}"
        )


def main() -> None:
    close = load_close()
    rows = [
        diagnose(
            "issuance_supply",
            issuance_supply_state(IssuanceStore().read(), close.index),
            close,
        ),
        diagnose(
            "news_elasticity",
            news_elasticity_state(sentiment_panel(list(close.columns)), close),
            close,
        ),
        diagnose("base_ma200", ma200_state(close), close),
        diagnose("base_ddguard", drawdown_state(close), close),
        diagnose("guard_nearhigh", nearhigh_state(close), close),
    ]
    print_table(rows, "us.stock — 12-1 momentum book, 2004→2026")

    ccl = spot_close_panel()
    ann = annualized_funding(load_funding(PROJECT_ROOT / "data" / "funding"))
    ann.index = pd.DatetimeIndex(ann.index, tz="UTC")
    shared = [c for c in ccl.columns if c in ann.columns]
    ccl, ann = ccl[shared], ann.reindex(ccl.index)[shared]
    crypto_rows = [
        diagnose("funding_saturation", funding_saturation_state(ann), ccl),
        diagnose("base_ma200", ma200_state(ccl), ccl),
    ]
    print_table(crypto_rows, "crypto.spot — same book shape, 2020→2026")

    print(
        "\nReading: lift ~1.0 means the state is no more present in the book's worst "
        "days than on a random day — it cannot cut drawdown by construction. "
        "median_lag > 0 means it fires AFTER the peak (coincident bear indicator, "
        "which is what the naive baselines already are). fwd_on >= fwd_off means "
        "there is no forward loss to avoid."
    )


if __name__ == "__main__":
    main()
