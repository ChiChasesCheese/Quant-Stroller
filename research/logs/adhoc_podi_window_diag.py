"""Throwaway: why do controls.py and excess_dsr.py report different book/ew *levels*?

Both scripts run podI's identical ``ew_weights`` arm on an identical zz1000 panel, yet report
ann_return 0.41% vs 3.65% with near-identical vol and the same n_obs=1416 — while the *excess*
reproduces exactly. A common shift to both legs that cancels in the excess means the two runs are
scoring the same strategy over a different stretch of time. This prints the OOS index of each so
that guess is either confirmed or killed.

    CN_DATASET=~/dataset/cn_stock PYTHONPATH=src python research/logs/adhoc_podi_window_diag.py
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from typing import Any

import pandas as pd

PODI = Path("research/pods/podI_lockup_supply/eval.py").resolve()


def _load() -> Any:
    spec = importlib.util.spec_from_file_location("podI_eval", PODI)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules["podI_eval"] = mod
    spec.loader.exec_module(mod)
    return mod


def main() -> None:
    ev = _load()
    locked = ev._locked_frame()
    events = ev.lockup_events(locked, prefer=ev.RATE_PREF, winsor=ev.RATE_WINSOR)
    events_r1 = ev.lockup_events(locked, prefer="rate1", winsor=1.0)
    close, at_limit = ev._load_fornax("zz1000")
    dates = pd.DatetimeIndex(close.index)
    codes = list(close.columns)
    unlock = ev.unlock_matrix(ev._align_codes(events, codes), dates, codes)
    unlock_r1 = ev.unlock_matrix(ev._align_codes(events_r1, codes), dates, codes)
    ppy = ev.daily_periods_per_year("XSHG")

    lean = {
        "close": close,
        "at_limit": at_limit,
        "pressure_ahead": ev.window_pressure(unlock, window=ev.AHEAD_WINDOW, direction="ahead"),
    }
    rich = dict(lean)
    rich.update(
        {
            "pressure_pre": ev.window_pressure(unlock, window=ev.PRE_WINDOW, direction="ahead"),
            "pressure_long": ev.window_pressure(unlock, window=ev.LONG_WINDOW, direction="ahead"),
            "pressure_rate1": ev.window_pressure(
                unlock_r1, window=ev.AHEAD_WINDOW, direction="ahead"
            ),
            **{
                f"pressure_post_{k}": ev.window_pressure(unlock, window=k, direction="behind")
                for k in ev.POST_K_GRID
            },
        }
    )

    for tag, bundle in (("lean(controls.py)", lean), ("rich(excess_dsr.py)", rich)):
        res = ev._ew_arm(bundle, ppy, f"windiag_{tag[:4]}")
        oos = res.detail["oos_returns"]
        print(
            f"{tag:22s} n={len(oos):5d}  {oos.index.min().date()} -> {oos.index.max().date()}  "
            f"mean={oos.mean() * 1e4:+.3f}bps  ann={(1 + oos.mean()) ** ppy - 1:+.4%}"
        )


if __name__ == "__main__":
    main()
