"""Polymarket FOMC markets stitched into one macro series: P(cut at the *next* meeting).

Polymarket lists one event per FOMC meeting (``Fed Decision in <Month>?``, tag ``fed-rates``)
with a market per outcome bucket (``50+ bps decrease`` / ``25 bps decrease`` / ``No change`` /
``25 bps increase`` / ...). Each event dies at its meeting, so no single market is a time
series. The rule implemented here (catalog tag ``polymarket="fed_cut_next"``):

* P(cut | event) = Σ YES price of every market whose bucket label contains ``decrease``;
* on calendar day ``d`` the series value is P(cut) of the event with the **earliest end
  date strictly after d** — i.e. the next scheduled decision, the same object the fed-funds
  futures "probability of a cut" quotes.

Prices come from CLOB ``/prices-history`` at daily fidelity via the repo's existing
:mod:`quant.data.polymarket.api` client (read endpoints are unauthenticated). Events are
discovered through Gamma ``/events?tag_slug=fed-rates`` in both open and closed states —
Gamma only returns active events by default (api contract #3). The stitched value for a
day is what was tradeable that day (no revision), so ``pub_lag_bdays=1`` is the contract.
"""

from __future__ import annotations

import json
import re
from datetime import datetime
from typing import Any

import pandas as pd
import requests
from loguru import logger

from quant.data.macro.base import MACRO_COLS, MacroSource, empty_series
from quant.data.macro.catalog import SERIES
from quant.data.polymarket.api import GAMMA_BASE, fetch_price_history

_EVENT_RE = re.compile(r"^fed decision in ", re.IGNORECASE)
_UA = {"User-Agent": "Mozilla/5.0 (quant-research)"}


def cut_probability(
    events: list[dict[str, Any]], histories: dict[str, pd.DataFrame]
) -> pd.DataFrame:
    """Stitch per-event cut probabilities into one daily ``[date, value]`` frame.

    ``events`` are Gamma event dicts (``endDate``, ``markets[].groupItemTitle``,
    ``markets[].clobTokenIds``); ``histories`` maps YES token id → ``[ts, price]``.
    """
    per_event: list[tuple[pd.Timestamp, pd.Series]] = []
    for ev in events:
        end = pd.Timestamp(ev.get("endDate") or "", tz="UTC") if ev.get("endDate") else None
        if end is None or pd.isna(end):
            continue
        parts: list[pd.Series] = []
        for m in ev.get("markets") or []:
            label = str(m.get("groupItemTitle") or m.get("question") or "")
            if "decrease" not in label.lower():
                continue
            tokens = m.get("clobTokenIds")
            if isinstance(tokens, str):
                try:
                    tokens = json.loads(tokens)
                except ValueError:
                    tokens = []
            if not tokens:
                continue
            hist = histories.get(str(tokens[0]))
            if hist is None or hist.empty:
                continue
            s = hist.set_index(pd.DatetimeIndex(hist["ts"]).normalize())["price"]
            s = s[~s.index.duplicated(keep="last")]
            parts.append(s)
        if not parts:
            continue
        total = pd.concat(parts, axis=1).ffill().sum(axis=1, min_count=1).clip(0.0, 1.0)
        total = total[total.index < end]
        per_event.append((end, total))
    if not per_event:
        return pd.DataFrame(columns=["date", "value"])
    per_event.sort(key=lambda t: t[0])
    # Next-meeting rule: earliest end date strictly after d wins, so walk events in end order
    # and let earlier meetings overwrite later ones on the days they are still the next one.
    out = pd.Series(dtype=float)
    for _end, s in reversed(per_event):
        out = s.combine_first(out) if not out.empty else s.copy()
    frame = out.sort_index().rename("value").reset_index()
    frame.columns = ["date", "value"]
    return frame


class PolymarketFedSource(MacroSource):
    name = "polymarket_fed"

    def __init__(self, timeout: float = 30.0) -> None:
        self.timeout = timeout

    def fetch(self, series_ids: list[str], start: datetime, end: datetime) -> pd.DataFrame:
        wanted = [s for s in series_ids if s in SERIES and SERIES[s].polymarket == "fed_cut_next"]
        if not wanted:
            return empty_series()
        events = self._events()
        if not events:
            return empty_series()
        histories: dict[str, pd.DataFrame] = {}
        for ev in events:
            for m in ev.get("markets") or []:
                label = str(m.get("groupItemTitle") or m.get("question") or "")
                if "decrease" not in label.lower():
                    continue
                tokens = m.get("clobTokenIds")
                if isinstance(tokens, str):
                    try:
                        tokens = json.loads(tokens)
                    except ValueError:
                        continue
                if not tokens:
                    continue
                tid = str(tokens[0])
                try:
                    histories[tid] = fetch_price_history(
                        tid, fidelity_minutes=1440, timeout=self.timeout
                    )
                except requests.RequestException as exc:
                    logger.warning("Polymarket history {} failed: {}", tid[:12], exc)
        stitched = cut_probability(events, histories)
        if stitched.empty:
            return empty_series()
        lo, hi = _utc(start), _utc(end)
        stitched = stitched[(stitched["date"] >= lo) & (stitched["date"] <= hi)]
        frames = []
        for sid in wanted:
            f = stitched.copy()
            f["series_id"] = sid
            frames.append(f.loc[:, MACRO_COLS])
        return pd.concat(frames).sort_values(["series_id", "date"]).reset_index(drop=True)

    def _events(self) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for closed in ("false", "true"):
            params: dict[str, str | int] = {
                "tag_slug": "fed-rates",
                "limit": 100,
                "closed": closed,
                "order": "endDate",
                "ascending": "false",
            }
            try:
                resp = requests.get(
                    f"{GAMMA_BASE}/events", params=params, headers=_UA, timeout=self.timeout
                )
                resp.raise_for_status()
                rows: list[dict[str, Any]] = resp.json()
            except (requests.RequestException, ValueError) as exc:
                logger.warning("Polymarket events (closed={}) unreachable: {}", closed, exc)
                continue
            out.extend(r for r in rows if _EVENT_RE.match(str(r.get("title") or "")))
        seen: set[str] = set()
        uniq = []
        for ev in out:
            slug = str(ev.get("slug"))
            if slug in seen:
                continue
            seen.add(slug)
            uniq.append(ev)
        return uniq


def _utc(dt: datetime) -> pd.Timestamp:
    ts = pd.Timestamp(dt)
    return ts.tz_localize("UTC") if ts.tzinfo is None else ts.tz_convert("UTC")
