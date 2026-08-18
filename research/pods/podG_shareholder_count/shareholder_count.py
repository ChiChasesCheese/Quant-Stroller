"""Shareholder-count change factor: chip concentration from A-share holder headcount.

The cross-sectional factors in :mod:`quant.alpha.cross_section` read a price panel; this module is
their *ownership-structure* twin. A-share issuers disclose the number of registered shareholders
(``share_holders``) each reporting period; the count is a direct read on how *dispersed* the float
is. The mechanism traded here:

- **Rising holder count** = retail piling in / float fragmenting → historically *underperforms*.
- **Falling holder count** = float concentrating into fewer (often informed / institutional)
  hands → historically *outperforms* ("被吸筹").

So the signal is the quarter-over-quarter change ``Δlog(share_holders)`` anchored to the disclosure
date, and the tradeable *concentration score* is its NEGATIVE — the names whose holder base shrank
the most score highest. A-share single-name shorts are forbidden, so this is expressed **long-only**
(hold the most-concentrated tail) via :func:`quant.alpha.cross_section.monthly_long`.

**Strict PIT.** The new count is only public on its ``pub_date`` (公布日), which lags the report
period end (``end_date``) by weeks. Every construction here anchors visibility to ``pub_date`` and
never to ``end_date`` — the death line reused from :func:`quant.alpha.fundamental_events` is that a
value becomes visible from its disclosure instant, forward-filled, and never a bar earlier. The
count is quarterly, so the panel is ffilled to the daily grid and expires when it goes stale (a
delisted / stopped-reporting name is not a live signal).

Honest caveat (project note): holder-count changes co-move with recent returns and liquidity, so
:func:`residualize_cross_section` strips per-date cross-sectional controls (recent return, log size)
and the eval reports residualized vs raw side by side.
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "_shared"))

from fundamental_events import pit_event_panel

# jqdata ``finance_extra/holder_num.parquet`` columns we depend on.
HOLDER_COL = "share_holders"
CODE_COL = "code"
PUBDATE_COL = "pub_date"
PERIOD_COL = "end_date"


def holder_delta_events(
    records: pd.DataFrame,
    *,
    value_col: str = HOLDER_COL,
    code_col: str = CODE_COL,
    pub_col: str = PUBDATE_COL,
    period_col: str = PERIOD_COL,
) -> pd.DataFrame:
    """Per-issuer quarter-over-quarter ``Δlog(share_holders)``, anchored to the disclosure date.

    For each ``code`` the first disclosure of each reporting period is kept (earliest ``pub_date``
    per ``end_date`` — a later restatement never rewrites history), periods are ordered by
    ``end_date``, and the change is ``log(holders_q) - log(holders_{q-1})``. The event is stamped
    with the *current* period's ``pub_date`` — the instant the new count is public. Non-positive
    or missing counts are dropped (log undefined). Returns columns ``[code, pub_date, dlog_holders,
    concentration]`` where ``concentration = -dlog_holders`` (float shrinking → positive score).
    """
    empty = pd.DataFrame(columns=[code_col, pub_col, "dlog_holders", "concentration"])
    if records.empty:
        return empty
    df = records[[code_col, pub_col, period_col, value_col]].copy()
    df[pub_col] = pd.to_datetime(df[pub_col], utc=True)
    df[period_col] = pd.to_datetime(df[period_col], utc=True)
    df = df[df[value_col] > 0.0].dropna(subset=[value_col, pub_col, period_col])
    if df.empty:
        return empty
    # first print per (code, period): earliest disclosure wins; a restatement is a later row.
    df = df.sort_values([code_col, period_col, pub_col]).drop_duplicates(
        [code_col, period_col], keep="first"
    )
    frames: list[pd.DataFrame] = []
    for _code, g in df.groupby(code_col, sort=False):
        g = g.sort_values(period_col)
        dlog = np.log(g[value_col].to_numpy()) - np.log(g[value_col].shift(1).to_numpy())
        out = pd.DataFrame(
            {
                code_col: g[code_col].to_numpy(),
                pub_col: g[pub_col].to_numpy(),
                "dlog_holders": dlog,
            }
        ).dropna(subset=["dlog_holders"])
        if not out.empty:
            frames.append(out)
    if not frames:
        return empty
    ev = pd.concat(frames, ignore_index=True)
    ev["concentration"] = -ev["dlog_holders"]
    return ev


def shareholder_pit_panel(
    events: pd.DataFrame,
    dates: pd.DatetimeIndex,
    *,
    value_col: str = "concentration",
    stale_days: int = 180,
    code_col: str = CODE_COL,
    pub_col: str = PUBDATE_COL,
) -> pd.DataFrame:
    """(date x code) strictly-causal PIT panel of ``value_col``, visible from each ``pub_date``.

    Thin adapter over :func:`quant.alpha.fundamental_events.pit_event_panel` (the same disclosure-
    date death line, tests-as-spec) — a value is visible from its ``pub_date`` and never before,
    forward-filled across the quarter, and a name whose latest disclosure is older than
    ``stale_days`` (default one quarter + margin) reads NaN. ``stale_days`` covers a quarter's gap
    so a live issuer never goes NaN between prints, while a delisted one lapses.
    """
    ev = events.rename(columns={code_col: "ticker", pub_col: "filed_date"})
    return pit_event_panel(ev, dates, value_col=value_col, stale_days=stale_days)


def residualize_cross_section(
    score: pd.DataFrame, controls: dict[str, pd.DataFrame], *, min_names: int = 8
) -> pd.DataFrame:
    """Per-date cross-sectional OLS residual of ``score`` on ``controls`` (with an intercept).

    Holder-count changes are correlated with recent returns and firm size, so a raw ranking may
    just re-express momentum / size. On each date the cross-section of ``score`` is regressed on the
    same-date cross-section of every control (columns aligned, intercept added); the residual is the
    holder-count signal orthogonal to those controls. Dates with fewer than ``min_names`` jointly
    non-NaN names are passed through unchanged (no reliable fit). Purely cross-sectional and
    same-date — no time leakage. NaN cells stay NaN.
    """
    ctrl_names = list(controls)
    out = pd.DataFrame(np.nan, index=score.index, columns=score.columns)
    ctrl_aligned = {
        k: v.reindex(index=score.index, columns=score.columns) for k, v in controls.items()
    }
    for dt in score.index:
        y = score.loc[dt]
        xs = pd.DataFrame({k: ctrl_aligned[k].loc[dt] for k in ctrl_names})
        mask = y.notna() & xs.notna().all(axis=1)
        if int(mask.sum()) < min_names:
            out.loc[dt] = y
            continue
        yv = y[mask].to_numpy(dtype=float)
        xv = xs[mask].to_numpy(dtype=float)
        xd = np.column_stack([np.ones(len(yv)), xv])
        beta, *_ = np.linalg.lstsq(xd, yv, rcond=None)
        resid = yv - xd @ beta
        row = pd.Series(np.nan, index=score.columns)
        row[y[mask].index] = resid
        out.loc[dt] = row
    return out
