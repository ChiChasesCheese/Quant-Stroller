"""Cleaned, content-hashed data artifacts. Cleaning happens once here, not per agent.

v1 cleaner = spike-and-reversal removal (kills unadjusted-split corrupt ticks like the
TIE 7213x glitch that manufactured a fake +0.67 Sharpe). Adjusted-close-primary cleaning
(spec section 3.3) is a follow-up that requires exposing v8 ``adjclose`` in YahooChartSource.

qs-yhs1 adds :func:`repair_adjustment_artifacts` — **date-local** repair of adjustment
artifacts (unadjusted split / spinoff step / terminal merger garbage print). It exists because
the alternative research scripts kept reaching for — excluding the whole *name* — is a biased
edit: the exclusion criterion ("this ticker had a >50% single-day move") is a function of
realized returns, so it silently correlates the surviving universe with outcomes, and it
deletes precisely the merger-delisted names a survivorship-free panel exists to carry.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

# A corporate action can plausibly rescale a price by up to ~20x (a 1:20 reverse split is the
# far tail of real actions). Beyond that a level break is not an unadjusted action — it is a
# garbage feed, and back-adjusting the whole prior history by it would corrupt, not repair.
_MAX_STEP_RATIO = 20.0
# Bars of continuing history required to treat a level break as a mid-series *step*. Fewer than
# this and the break is a terminal print (the CBE/MYL merger-delisting class, 79.4 -> 0.07):
# there is no continuing series to splice onto, so the tail is dropped instead of rescaled.
_MIN_HISTORY_AFTER = 5
# Fewer prior traded sessions than this = a fresh IPO with no trailing baseline. Matches
# ``quant.data.quality._IPO_HISTORY_MIN`` so detector and repairer exempt the same cells.
_IPO_HISTORY_MIN = 5


@dataclass(frozen=True)
class Repair:
    """One date-local repair. ``kind``:

    * ``"step"`` — a plausible corporate-action level break: every bar *strictly before*
      ``date`` is multiplied by ``ratio``, exactly as a vendor back-adjustment would, so the
      series becomes continuous and only the one fictitious return disappears.
    * ``"terminal"`` — a garbage print with no continuing history: that bar and everything
      after it are NaN'd. The name's earlier history is untouched.
    * ``"drop_bar"`` — a mid-series break too extreme to be any corporate action: that single
      bar is NaN'd (both returns touching it become NaN) and the rest of the name stays.
    """

    code: str
    date: str
    kind: str
    ratio: float
    n_bars: int


def volume_corroborated(
    close: pd.DataFrame,
    volume: pd.DataFrame | None,
    hits: pd.DataFrame,
    *,
    real_volume_spike: float = 3.0,
    volume_window: int = 60,
) -> pd.DataFrame:
    """Which flagged moves traded like a real market event (qs-1i0).

    A crash / squeeze / merger premium prints enormous volume; a vendor adjustment artifact
    prints an ordinary day. ``True`` where the same-day volume is at least ``real_volume_spike``
    x the trailing ``volume_window``-day median (the day itself excluded). Missing volume is not
    exoneration — it yields ``False`` (conservative), and with no volume panel nothing is
    corroborated at all."""
    empty = pd.DataFrame(False, index=hits.index, columns=hits.columns)
    if volume is None or volume.empty or real_volume_spike <= 0:
        return empty
    vol = volume.reindex(index=close.index, columns=close.columns)
    med = vol.shift(1).rolling(volume_window, min_periods=volume_window // 3).median()
    return (hits & (vol >= real_volume_spike * med) & med.gt(0)).fillna(False).astype(bool)


def repair_adjustment_artifacts(
    close: pd.DataFrame,
    volume: pd.DataFrame | None = None,
    *,
    threshold: float = 0.5,
    real_volume_spike: float = 3.0,
    volume_window: int = 60,
    max_step_ratio: float = _MAX_STEP_RATIO,
    min_history_after: int = _MIN_HISTORY_AFTER,
) -> tuple[pd.DataFrame, pd.DataFrame, list[Repair]]:
    """Repair adjustment artifacts **per date**, never per name.

    Flags every ``|daily return| >= threshold`` that is (a) not corroborated by a volume spike —
    see :func:`volume_corroborated` — and (b) not on a name too young to have a baseline, then
    repairs each flagged date in chronological order per the :class:`Repair` kinds.

    Volume is the *evidence* that separates an artifact from an event, so with no ``volume``
    panel nothing is repaired: the panel is returned unchanged. That keeps every pre-qs-yhs1
    caller byte-identical and makes the repair opt-in by data rather than by flag.

    Successive step repairs compose correctly: a mis-scaled *segment* (the EP/GR class, a bad
    stretch bracketed by a step down and a step back up) is rescaled into line with its
    neighbours, because the second back-adjustment also scales the segment the first one landed.

    Returns ``(repaired_close, price_scale, repairs)``. ``price_scale`` is a (date x code) float
    panel — ``repaired_close == close * price_scale`` — so callers apply the *same* multiplier to
    open/high/low and the OHLC bar stays internally coherent (NaN marks a dropped cell)."""
    scale = pd.DataFrame(1.0, index=close.index, columns=close.columns)
    if volume is None or volume.empty or close.empty:
        return close, scale, []

    rets = close.pct_change(fill_method=None)
    hits = rets.abs() >= threshold
    if not bool(hits.to_numpy().any()):
        return close, scale, []
    corroborated = volume_corroborated(
        close, volume, hits, real_volume_spike=real_volume_spike, volume_window=volume_window
    )
    trailing_obs = close.notna().shift(1).rolling(volume_window, min_periods=1).sum()
    flagged = hits & ~corroborated & (trailing_obs >= _IPO_HISTORY_MIN)

    repairs: list[Repair] = []
    for col in close.columns[flagged.any()]:
        col_scale, col_repairs = _repair_column(
            close[col],
            flagged[col],
            code=str(col),
            max_step_ratio=max_step_ratio,
            min_history_after=min_history_after,
        )
        scale[col] = col_scale
        repairs.extend(col_repairs)
    return close * scale, scale, repairs


def _repair_column(
    col: pd.Series,
    flagged: pd.Series,
    *,
    code: str,
    max_step_ratio: float,
    min_history_after: int,
) -> tuple[pd.Series, list[Repair]]:
    """Price multiplier for one name (NaN = dropped bar) plus the repairs applied to it."""
    obs = col.dropna()
    scale = pd.Series(1.0, index=obs.index)
    dropped = pd.Series(False, index=obs.index)
    work = obs.to_numpy(dtype=float).copy()
    positions = {ts: i for i, ts in enumerate(obs.index)}
    repairs: list[Repair] = []
    for ts in flagged.index[flagged.to_numpy()]:
        i = positions.get(ts)
        if i is None or i == 0:
            continue
        prev, cur = work[i - 1], work[i]
        if not (np.isfinite(prev) and np.isfinite(cur)) or prev <= 0 or cur <= 0:
            continue
        ratio = float(cur / prev)
        n_after = len(obs) - 1 - i
        if n_after < min_history_after:  # terminal garbage print — no series to splice onto
            dropped.iloc[i:] = True
            work[i:] = np.nan
            repairs.append(Repair(code, str(ts.date()), "terminal", ratio, n_after + 1))
        elif 1.0 / max_step_ratio <= ratio <= max_step_ratio:  # plausible corporate action
            scale.iloc[:i] *= ratio
            work[:i] *= ratio
            repairs.append(Repair(code, str(ts.date()), "step", ratio, i))
        else:  # too extreme for any corporate action — drop the single bar, keep the name
            dropped.iloc[i] = True
            work[i] = np.nan
            repairs.append(Repair(code, str(ts.date()), "drop_bar", ratio, 1))
    return scale.mask(dropped).reindex(col.index, fill_value=1.0), repairs


def clean_panel(
    close: pd.DataFrame,
    *,
    hard_return: float = 1.0,
    max_hard_per_ticker: int = 2,
    max_abs_return: float = 0.5,
    reversal_tol: float = 0.5,
    volume: pd.DataFrame | None = None,
    real_volume_spike: float = 3.0,
    volume_window: int = 60,
) -> tuple[pd.DataFrame, int, list[str]]:
    """Remove corrupt data from a wide close panel. Four mechanisms, evidence-driven:

    0. **Date-local adjustment repair** (qs-yhs1) — when a ``volume`` panel is supplied,
       :func:`repair_adjustment_artifacts` runs first and splices out unadjusted split /
       spinoff steps and terminal merger prints *at their dates*, keeping the name. Without a
       volume panel there is no evidence to separate artifact from event, so it is skipped and
       the remaining three mechanisms behave exactly as they always did.
    1. **Drop a whole ticker** if it has >= ``max_hard_per_ticker`` bars with |daily return|
       > ``hard_return`` (default 100%). A real stock essentially never doubles in a day, let
       alone repeatedly — that's the signature of a garbage feed (Yahoo returns junk for some
       delisted names: a "stock" at $30,000, or 1.4 -> 10100 -> 9900). NOT unadjusted splits —
       Yahoo's close is already split-adjusted.
    2. **NaN isolated impossible bars** (a single |ret| > ``hard_return``) on otherwise-clean
       tickers — a one-off bad tick.
    3. **NaN spike-and-reversal** transient ticks (|ret| > ``max_abs_return`` that reverses next
       bar). Real one-way crisis moves (50-90%, no reversal) are KEPT — they're not corruption.

    Returns ``(cleaned, n_cells_nan'd, dropped_tickers)``. Call
    :func:`repair_adjustment_artifacts` directly when the ``price_scale`` panel (to keep OHLC
    coherent) or the audit trail of repairs is needed."""
    original = close
    if volume is not None and not volume.empty:
        close, _scale, _repairs = repair_adjustment_artifacts(
            close,
            volume,
            threshold=max_abs_return,
            real_volume_spike=real_volume_spike,
            volume_window=volume_window,
        )
    rets = close.pct_change(fill_method=None)
    hard = rets.abs() > hard_return
    per_ticker = hard.sum()
    dropped = sorted(str(t) for t in per_ticker[per_ticker >= max_hard_per_ticker].index)

    out = close.copy()
    if dropped:
        out[dropped] = np.nan  # 1. whole-ticker garbage

    isolated = hard.copy()
    if dropped:
        isolated[dropped] = False
    out = out.mask(isolated)  # 2. isolated impossible bar

    fwd = close.shift(-1) / close - 1.0
    spike = rets.abs() > max_abs_return
    reversal = (np.sign(rets) != np.sign(fwd)) & (fwd.abs() > reversal_tol)
    sr = spike & reversal
    if dropped:
        sr[dropped] = False
    out = out.mask(sr)  # 3. spike-and-reversal transient

    n_removed = int(out.isna().to_numpy().sum() - original.isna().to_numpy().sum())
    return out, n_removed, dropped


def build_artifact(
    close: pd.DataFrame, *, name: str, root: Path, extra: dict[str, Any] | None = None
) -> dict[str, Any]:
    cleaned, n_removed, dropped = clean_panel(close)
    digest = hashlib.sha256(
        pd.util.hash_pandas_object(cleaned.fillna(0.0), index=True).to_numpy().tobytes()
    ).hexdigest()[:16]
    out_dir = Path(root) / name
    out_dir.mkdir(parents=True, exist_ok=True)
    cleaned.to_parquet(out_dir / f"{digest}.parquet")
    manifest = {
        "name": name,
        "version": digest,
        "built": datetime.now(tz=UTC).isoformat(),
        "rows": int(cleaned.shape[0]),
        "cols": int(cleaned.shape[1]),
        "n_removed": n_removed,
        "dropped_tickers": dropped,
        "cleaner": "robust_v2",
        **(extra or {}),
    }
    (out_dir / f"{digest}.manifest.json").write_text(json.dumps(manifest, indent=2))
    return manifest


def load_artifact(name: str, version: str, *, root: Path) -> pd.DataFrame:
    path = Path(root) / name / f"{version}.parquet"
    df = pd.read_parquet(path)
    if not isinstance(df.index, pd.DatetimeIndex):
        df.index = pd.to_datetime(df.index, utc=True)
    return df
