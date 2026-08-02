"""UniversePanel — the market-agnostic cross-sectional research contract.

A cross-sectional equity factor only needs two aligned (date x code) panels: an adjusted,
survivorship-free close (non-members NaN) and the point-in-time membership mask. Both the CN
(:func:`quant.data.cn_ashare.cn_panel`) and US (:func:`sp500_panel`) data layers produce that
shape, so a factor written against ``UniversePanel`` runs on either market — the per-market
data dirty-work (jqdata pre_close adjustment vs Yahoo, different index files) stays behind the
respective builders. ``Panel`` is the plain concrete holder adapters return.

**panel_view (qs-v1nr) vs ohlcv_panels/us_ohlcv_panels — which to call.**
:func:`quant.data.panel_view.panel_view` is the cadence-generic primitive (design:
``docs/superpowers/specs/2026-07-28-cadence-invariant-panel-contract.md`` §1.1; moved to its own
module by qs-08jf — this file had grown to 503 lines mixing it with the batch builders below):
given native-cadence per-symbol ``bars`` (daily, 1m, tick — whatever the source hands over) and a
declared set of decision ``moments``, it produces the SAME ``field -> (moment x code)`` panel
shape either engine consumes, without caring what cadence the input arrived at.
``ohlcv_panels``/``us_ohlcv_panels`` (this module) are NOT superseded by it and are not rewritten
here — they remain the batch, US-market, daily-only, PIT-masked + artifact-repaired entry point
every existing caller (qlib mining, ``run_experiment`` gating, deployment) already uses. The
precise relationship: ``ohlcv_panels("us.stock", ...)`` is what you get by (a) handing
``panel_view`` bars that are ALREADY daily-cadence, (b) declaring a single moment — the session's
CLOSE anchor — so every requested field is read off that one anchor's own row, and (c) layering
the SAME PIT membership mask + ``clean_panel`` + ``repair_adjustment_artifacts`` treatments
(this module's own logic) on top, which ``panel_view`` itself deliberately does NOT perform (see
its own docstring). Call ``ohlcv_panels`` for the batch US/CN/basket research path unchanged;
reach for ``panel_view`` when a caller (a finer-cadence VectorEngine window, or a live
BookStrategy/papertrack replay) needs the same field-panel CONTRACT off bars that are not already
at the book's decision cadence — see ``quant.data.panel_view.panel_view``'s own docstring for the
full contract.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Protocol, runtime_checkable

import pandas as pd

from quant.data.panel_view import _rescale_prices

if TYPE_CHECKING:
    from quant.data.universe import SP500Universe

_OHLCV = ["open", "high", "low", "close", "volume"]


@runtime_checkable
class UniversePanel(Protocol):
    """Aligned (date x code) cross-sectional inputs. ``close`` is adjusted + PIT-masked (non-member
    cells NaN); ``members`` is the boolean point-in-time index-membership mask on the same grid."""

    @property
    def close(self) -> pd.DataFrame: ...

    @property
    def members(self) -> pd.DataFrame: ...


@dataclass(frozen=True)
class Panel:
    """Concrete :class:`UniversePanel` holder — what market adapters return."""

    close: pd.DataFrame
    members: pd.DataFrame


def sp500_panel(
    start: datetime,
    end: datetime,
    *,
    store: object | None = None,
    source: object | None = None,
    universe: SP500Universe | None = None,
) -> Panel:
    """US adapter: the survivorship-free, PIT-masked S&P 500 close panel as a UniversePanel.

    A thin wrapper over :func:`quant.data.universe.sp500_close_panel` (which already returns the
    masked close + membership matrix), so US cross-sectional research uses the same contract as
    CN's :func:`quant.data.cn_ashare.cn_panel`."""
    from quant.data.universe import sp500_close_panel

    close, members, _missing = sp500_close_panel(
        start, end, store=store, source=source, universe=universe
    )
    return Panel(close=close, members=members)


def gate_assembled_panels(
    panels: dict[str, pd.DataFrame], *, audit: bool = True
) -> dict[str, pd.DataFrame]:
    """装配器的出口闸(qs-zzrq)—— 每个公开装配器返回前的最后一步。

    这道闸原本只装在 `ohlcv_panels` **分发器**里,而三个装配器都是公开可直接 import 的
    函数,research/ 里有 16 处正是这么用的(us 1 / cn 9 / smallcap 6)。于是最需要它的那条
    路径完全没有它:`smallcap_ohlcv_panels` 服务的是小微盘 + 长退市尾巴,复权 artifact
    最密集的宇宙。

    一道**只装在某一个入口上**的硬闸不是硬闸,是那个入口的礼貌。把它下沉到装配器之后,
    没有任何调用方式能绕过去 —— 包括直接 import。

    `audit=False` 仍然保留:原始面板的诊断/取证需要看未经审计的数据,而那是**显式**的选择。
    """
    if audit:
        from quant.data.quality import audit_panels

        audit_panels(panels).raise_if_failed()
    return panels


def ohlcv_panels(
    market: str,
    start: datetime,
    end: datetime,
    *,
    raw_root: str | Path | None = None,
    universe: SP500Universe | None = None,
    codes: list[str] | None = None,
    cn_universe: str = "hs300+zz500",
    audit: bool = True,
) -> dict[str, pd.DataFrame]:
    """One L2 OHLCV entry point across markets — callers stop branching per market.

    Returns aligned ``{open,high,low,close,volume,vwap}`` for ``market`` with the
    correct per-market layering behind the seam:

    * ``cn.stock`` → :func:`quant.data.cn_ashare.cn_ohlcv_panels` (jqdata pre_close,
      survivorship-free, PIT-masked);
    * ``us.stock`` → :func:`us_ohlcv_panels` (lake L1 adjusted + SP500 PIT mask + clean);
    * ``fx.spot`` / ``crypto.spot`` → the lake basket (adjusted L1 + clean; a fixed
      basket has no index-membership/survivorship concept, so no PIT mask).

    Mining, gating and deployment all call this, so they share one universe per market.
    """
    if market == "cn.stock":
        from quant.data.cn_ashare import cn_ohlcv_panels

        panels = cn_ohlcv_panels(cn_universe, start=start, end=end)
    elif market == "us.stock":
        panels = us_ohlcv_panels(start, end, raw_root=raw_root, universe=universe)
    elif market in ("fx.spot", "crypto.spot"):
        if not codes:
            raise ValueError(
                f"{market} needs an explicit codes=[...] basket (a fixed basket has no "
                "index-membership concept to default to) — an empty basket would silently "
                "return empty panels"
            )
        exchange = "FOREX" if market == "fx.spot" else "CC"
        panels = _raw_basket_panels(exchange, codes, raw_root=raw_root, start=start, end=end)
    else:
        raise ValueError(f"no L2 ohlcv_panels for market {market!r}")

    # qs-zzrq: 闸已下沉到各装配器(`gate_assembled_panels`),分发器只对它自己内联装配的
    # 那条私有路径(`_raw_basket_panels`)兜底。分发器不再是闸的唯一住处 —— 它曾经是,
    # 而那正是直接 import 装配器就能绕过去的原因。
    if market in ("fx.spot", "crypto.spot"):
        return gate_assembled_panels(panels, audit=audit)
    return panels


def _raw_basket_panels(
    exchange: str,
    codes: list[str],
    *,
    raw_root: str | Path | None,
    start: datetime,
    end: datetime,
) -> dict[str, pd.DataFrame]:
    """L2 for a fixed basket (FX/crypto): lake L1 (adjusted) + clean, no PIT mask."""
    from quant.data.artifacts import clean_panel, repair_adjustment_artifacts
    from quant.data.raw import raw_ohlcv_panels

    panels = raw_ohlcv_panels(exchange, codes, root=raw_root, start=start, end=end)
    empty = {f: pd.DataFrame() for f in [*_OHLCV, "vwap"]}
    if panels["close"].empty:
        return empty
    # qs-yhs1: date-local adjustment repair BEFORE the cleaner, so an unadjusted split costs one
    # bar's return instead of the instrument's whole history. ``scale`` carries the same
    # multiplier to open/high/low so the OHLC bar stays internally coherent.
    repaired, scale, _repairs = repair_adjustment_artifacts(panels["close"], panels["volume"])
    cleaned, _n, dropped = clean_panel(repaired)
    cleaned = cleaned[[c for c in cleaned.columns if c not in set(dropped)]]
    cleaned = cleaned.dropna(how="all", axis=1).dropna(how="all", axis=0)
    if cleaned.empty:
        return empty
    cell = cleaned.notna()
    out = {
        f: _rescale_prices(panels[f], scale, f)
        .reindex(index=cleaned.index, columns=cleaned.columns)
        .where(cell)
        for f in _OHLCV
    }
    out["close"] = cleaned
    out["vwap"] = (out["high"] + out["low"] + out["close"]) / 3.0
    return out


def us_ohlcv_panels(
    start: datetime,
    end: datetime,
    *,
    raw_root: str | Path | None = None,
    universe: SP500Universe | None = None,
    audit: bool = True,
) -> dict[str, pd.DataFrame]:
    """US L2 OHLCV builder: EODHD lake (L1 adjusted) + SP500 PIT mask + clean.

    The US twin of :func:`quant.data.cn_ashare.cn_ohlcv_panels`. Composes the three
    layers explicitly and in order:

    * **L1** — :func:`quant.data.raw.raw_ohlcv_panels` reads the archived lake on the
      adjusted basis (splits/dividends/spinoffs folded; the MO-class phantom is gone);
    * **L2 mask** — :class:`SP500Universe`'s point-in-time membership matrix NaNs any
      cell for a date the ticker was not an index member (survivorship-free: a name
      that later left the index is held only while it belonged, then liquidated);
    * **L2 clean** — :func:`quant.data.artifacts.clean_panel` drops whole-ticker
      garbage feeds and impossible ticks, applied coherently across all OHLCV fields.

    Returns ``{open,high,low,close,volume,vwap}`` on one aligned (date x code) grid, so
    the same universe feeds qlib mining, ``run_experiment`` gating, and deployment —
    no caller re-masks L1 by hand. ``vwap`` is the typical price (H+L+C)/3."""
    from quant.data.artifacts import clean_panel, repair_adjustment_artifacts
    from quant.data.raw import raw_ohlcv_panels
    from quant.data.universe import SP500Universe

    uni = universe or SP500Universe()
    codes = uni.tickers_in_range(pd.Timestamp(start), pd.Timestamp(end))
    panels = raw_ohlcv_panels("US", codes, root=raw_root, start=start, end=end)
    close = panels["close"]
    empty = {f: pd.DataFrame() for f in [*_OHLCV, "vwap"]}
    if close.empty:
        return empty
    idx = close.index
    assert isinstance(idx, pd.DatetimeIndex)
    members = uni.membership_matrix(idx).reindex(columns=close.columns, fill_value=False)
    # qs-yhs1: repair adjustment artifacts per DATE before cleaning. A leaked split / spinoff
    # step / terminal merger print used to cost the name its entire history (whole-ticker
    # exclusion) — an outcome-correlated edit, since the criterion is a realized return and the
    # names it deletes are disproportionately the merger delistings a survivorship-free panel
    # exists to carry. The volume panel supplies the evidence that separates artifact from event.
    masked_close = close.where(members)
    masked_volume = panels["volume"].reindex(columns=close.columns).where(members)
    repaired, scale, _repairs = repair_adjustment_artifacts(masked_close, masked_volume)
    cleaned, _n, dropped = clean_panel(repaired)
    keep_cols = [c for c in cleaned.columns if c not in set(dropped)]
    cleaned = cleaned[keep_cols].dropna(how="all", axis=1).dropna(how="all", axis=0)
    if cleaned.empty:
        return empty
    cell_mask = cleaned.notna()  # PIT + clean, coherent across fields
    out = {
        f: _rescale_prices(panels[f], scale, f)
        .reindex(index=cleaned.index, columns=cleaned.columns)
        .where(cell_mask)
        for f in _OHLCV
    }
    out["close"] = cleaned
    out["vwap"] = (out["high"] + out["low"] + out["close"]) / 3.0
    # qs-zzrq: 闸在装配器里,不在分发器里 —— 直接 import 也绕不过去。
    return gate_assembled_panels(out, audit=audit)


def cross_market_close_panel(
    codes: Sequence[str],
    *,
    exchange: str = "INDX",
    min_years: float = 0.0,
    max_abs_return: float | None = 1.0,
    root: Path | str | None = None,
) -> tuple[pd.DataFrame, pd.DataFrame, dict[str, dict[str, object]]]:
    """``(close, traded, audit)`` for a basket spanning MULTIPLE trading calendars.

    The multi-country / multi-asset panel builder: ``ohlcv_panels`` keys off a single market and
    therefore a single calendar, but a global-macro study reads eleven exchanges at once and the
    calendar seam is the whole difficulty. It lives in the data layer (and not in the research
    script that needed it) for two reasons — the layer discipline forbids research code from
    reading the raw zone at all, and the seam below is a data-correctness rule, not a strategy
    choice, so every future cross-calendar study must inherit the same handling:

    * ``close`` is forward-filled across the union index. A market that is shut does not move, so
      holding its last print is the correct mark — it is not a fabricated observation.
    * ``traded`` marks each series' OWN sessions. Any per-series statistic that averages over
      time — realized volatility above all — must be computed on this mask, because the
      forward-filled zeros are not realized observations: counting them deflates the volatility
      estimate and hence inflates whatever position sizes on it. This is the failure mode that
      makes a naive global panel look less risky than the sum of its parts.

    ``max_abs_return`` drops any series carrying a physically impossible daily move (default: a
    100% one-day change in an *index* is a vendor misprint, not a market). This exists because
    :func:`quant.data.quality.audit_bars` rates a **single** bad tick only WARN at series level
    while the harness's panel-level ``data_quality`` gate FAILs on any such bar — so a helper whose
    job is to hand the harness a clean panel has to apply the stricter rule itself. Measured cost of
    not doing so: ``BCOMPR`` prints 224.50 -> 1496.35 on 2023-12-25 (**+567% on Christmas Day**),
    which sailed through the per-series audit as WARN and then failed the experiment's own data
    gate, voiding the run. Pass ``None`` to disable — appropriate for crypto, where >100% days are
    real.

    ``min_years`` drops series shorter than a bar-count threshold (252 bars/year) and records the
    reason in the returned audit dict. Every kept series is passed through
    :func:`quant.data.quality.audit_bars` and its worst severity reported; a FAIL raises, because
    FAIL-grade data is unusable rather than a warning to scroll past.
    """
    from quant.data.quality import Severity, audit_bars
    from quant.data.raw import raw_bars, raw_has_exchange

    if not raw_has_exchange(exchange, root=root):
        return pd.DataFrame(), pd.DataFrame(), {}
    series: dict[str, pd.Series] = {}
    audit: dict[str, dict[str, object]] = {}
    for code in codes:
        bars = raw_bars(exchange, code, root=root)
        if bars.empty:
            audit[code] = {"kept": False, "reason": "missing"}
            continue
        years = len(bars) / 252.0
        # Length filter BEFORE the audit, deliberately: a series that this call is about to
        # discard for being too short must not be able to abort the whole panel. The first
        # version audited first and a 1.2-year member of a 59-code enumeration raised
        # DataQualityError("too short to claim alpha") — a FAIL about a series nobody was going
        # to use, which made the helper unusable for exactly the broad baskets it exists for.
        if years < min_years:
            audit[code] = {"kept": False, "years": round(years, 1), "reason": f"< {min_years:g}y"}
            continue
        close_col = bars.set_index("ts")["close"].astype(float)
        if max_abs_return is not None:
            worst = float(close_col.pct_change(fill_method=None).abs().max())
            if worst > max_abs_return:
                when = close_col.pct_change(fill_method=None).abs().idxmax()
                audit[code] = {
                    "kept": False,
                    "years": round(years, 1),
                    "reason": f"impossible {worst:+.0%} move on {str(when)[:10]}",
                }
                continue
        rep = audit_bars(bars)
        rep.raise_if_failed()  # a FAIL on a series we ARE keeping is fatal, as it should be
        audit[code] = {
            "kept": True,
            "bars": len(bars),
            "years": round(years, 1),
            "start": str(bars["ts"].iloc[0])[:10],
            "audit": rep.worst.value,
            "warn_checks": [c.name for c in rep.checks if c.severity is Severity.WARN],
        }
        series[code] = close_col
    if not series:
        return pd.DataFrame(), pd.DataFrame(), audit
    close = pd.DataFrame(series).sort_index()
    return close.ffill(), close.notna(), audit
