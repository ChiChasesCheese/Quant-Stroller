"""Short-rate resolution for financing costs (qs-be5w).

The data-layer half of :mod:`quant.core.financing`. That module is pure arithmetic — it takes a
rate and charges it — because a costing primitive in ``core`` must not import ``data`` (it would
make the top-level packages cyclic, and ``lint-imports`` rejects that). Finding out *what* the
rate was on a given day is a data question, so it lives here.

**Time-varying on purpose.** A flat 4% is wrong by ~400bp in both 2009 and 2023, and the financing
charge is large enough for that error to matter: 4%/yr on a 9.2%-vol book is 0.44 of Sharpe, so a
400bp misestimate is worth more Sharpe than most of the alphas this repo hunts.
"""

from __future__ import annotations

import pandas as pd

from quant.core.financing import DEFAULT_ANNUAL_RATE

#: The committed macro series used as the USD financing rate (percent, daily, 1990->).
_SERIES = "UST3M"


def short_rate_series(index: pd.DatetimeIndex) -> tuple[pd.Series, str]:
    """``(annual rate aligned to index, source label)``.

    Never returns zero and never raises: an absent macro store (off-host), an empty read, or an
    index that predates the series all fall back to :data:`~quant.core.financing.DEFAULT_ANNUAL_RATE`
    for the uncovered stretch, and the label says which happened. A silent zero is the failure
    mode the whole charge exists to remove, so it is not among the outcomes.
    """
    fallback = pd.Series(DEFAULT_ANNUAL_RATE, index=index, dtype=float)
    if len(index) == 0:
        return fallback, "default"
    try:
        from quant.data.macro.ingest import macro_panel
        from quant.data.macro.store import MacroStore

        panel = macro_panel(
            [_SERIES],
            index[0].to_pydatetime(),
            index[-1].to_pydatetime(),
            store=MacroStore(root="market_data/macro"),
        )
    except Exception:
        return fallback, "default"
    if panel.empty or _SERIES not in panel.columns:
        return fallback, "default"
    # The macro series is quoted in percent; a 5.25% print means 0.0525 of financing.
    rate = (panel[_SERIES].astype(float) / 100.0).reindex(index.union(panel.index)).ffill()
    rate = rate.reindex(index)
    if not rate.notna().any():
        return fallback, "default"
    covered = float(rate.notna().mean())
    return rate.fillna(DEFAULT_ANNUAL_RATE), (
        "ust3m" if covered > 0.99 else f"ust3m+default({1 - covered:.0%})"
    )
