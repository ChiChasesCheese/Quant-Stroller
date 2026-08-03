"""Algorithmically-derived crisis (bear-market) episodes across the world index panel.

What is the deliverable and what is only a check
------------------------------------------------
The **deliverable is the derivation**: every ``CrisisEvent`` below is produced by running a
peak/trough dating rule over the price data fetched by ``fetch_indices.py``. Nothing about
an episode is hand-typed — peak date, trough date and depth all come from the series.

``FAMOUS_CRISES`` at the bottom is *only a cross-check*: a hand-written list of episodes
every finance textbook names, used to ask two questions of the machine output:

* which famous crisis did the algorithm **miss**?  (usually: it was shallower than the
  threshold in that market — informative about the threshold, not a bug)
* which derived episode can we **not name**?  (usually: a genuine local crisis that the
  US-centric canon ignores — informative about the panel's breadth)

Neither list is allowed to edit the other. The famous list never becomes data.

The dating rule
---------------
Naive "underwater from the running maximum" segmentation fails badly on markets that stay
below an old high for decades: the Nikkei's 1989 peak would swallow 1990, 1997, 2000, 2008
and 2020 into a single 30-year "episode". So we use the standard bull/bear dating rule of
Lunde & Timmermann (2004), "Duration Dependence in Stock Prices", JBES 22(3) — the same
alternating-turning-point filter used by Pagan & Sossounov (2003):

* in a **bull** state, track the running max since the last trough; when price closes
  ``threshold`` below that max, stamp a **peak** at the running-max date and flip to bear;
* in a **bear** state, track the running min since the last peak; when price closes
  ``threshold`` above that min, stamp a **trough** at the running-min date and flip to bull.

Turning points therefore alternate, and each (peak -> next trough) pair is one crisis
episode with drawdown ``close[trough]/close[peak] - 1 <= -threshold`` by construction.
The rule uses only the confirming filter, but the stamped dates are *revised backwards* to
the true extreme — these labels are for studying crisis anatomy, not a tradable signal.
Anything downstream that trades on them must re-derive with the confirmation lag.

The final leg is unconfirmed (no opposite ``threshold`` move yet) and is emitted with
``provisional=True`` — an ongoing bear, or a bear whose bottom is not yet ratified.

Usage
-----
    uv run python research/crisis/crisis_events.py
    uv run python research/crisis/crisis_events.py --threshold 0.15 --panel-only

    from research.crisis.crisis_events import derive_all_events
    events = derive_all_events()          # list[CrisisEvent]
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from dataclasses import asdict, dataclass
from pathlib import Path

import numpy as np
import pandas as pd

# fetch_indices is a sibling script, not an installed package: make the import work both
# as `uv run python research/crisis/crisis_events.py` and as a module import from the repo root.
sys.path.insert(0, str(Path(__file__).resolve().parent))
from fetch_indices import MARKETS, indices_dir

DEFAULT_THRESHOLD = 0.20


# --------------------------------------------------------------------------------------
# Event record
# --------------------------------------------------------------------------------------


@dataclass(frozen=True)
class CrisisEvent:
    """One peak-to-trough bear episode. Every field is computed from the price series."""

    market_key: str
    name: str
    peak_date: str
    trough_date: str
    peak_to_trough_drawdown: float
    peak_close: float
    trough_close: float
    decline_trading_days: int
    decline_calendar_days: int
    recovery_date: str | None
    recovery_trading_days: int | None
    provisional: bool
    matched_famous: str | None
    region: str
    threshold: float
    source: str


# --------------------------------------------------------------------------------------
# Dating rule
# --------------------------------------------------------------------------------------


def date_turning_points(
    close: pd.Series, threshold: float = DEFAULT_THRESHOLD
) -> list[tuple[str, int]]:
    """Lunde-Timmermann alternating peak/trough dating.

    Args:
        close: positive close prices indexed by date, ascending, no NaN.
        threshold: fractional move that confirms a state change (0.20 = 20%).

    Returns:
        ``[("peak", i), ("trough", j), ...]`` positional turning points, strictly
        alternating and strictly increasing in index.
    """
    values = close.to_numpy(dtype=float)
    n = len(values)
    if n < 3:
        return []

    turns: list[tuple[str, int]] = []
    state = 0  # 0 = undetermined, +1 = bull, -1 = bear
    run_max_i = 0
    run_min_i = 0
    last_turn_i = 0

    for i in range(1, n):
        price = values[i]
        if price > values[run_max_i]:
            run_max_i = i
        if price < values[run_min_i]:
            run_min_i = i

        # A drop of `threshold` from the running max confirms the max was a peak.
        if (
            state >= 0
            and run_max_i >= last_turn_i
            and price <= values[run_max_i] * (1.0 - threshold)
        ):
            turns.append(("peak", run_max_i))
            state = -1
            last_turn_i = run_max_i
            # restart the min search from the freshly-stamped peak
            window = values[run_max_i : i + 1]
            run_min_i = run_max_i + int(window.argmin())
        # A rise of `threshold` from the running min confirms the min was a trough.
        elif (
            state <= 0
            and run_min_i >= last_turn_i
            and price >= values[run_min_i] * (1.0 + threshold)
        ):
            turns.append(("trough", run_min_i))
            state = 1
            last_turn_i = run_min_i
            window = values[run_min_i : i + 1]
            run_max_i = run_min_i + int(window.argmax())

    # Tail: an unconfirmed extreme after the last stamped turning point.
    if state == -1:
        tail = values[last_turn_i:]
        turns.append(("trough", last_turn_i + int(tail.argmin())))
    elif state == 1:
        tail = values[last_turn_i:]
        turns.append(("peak", last_turn_i + int(tail.argmax())))

    return turns


def derive_events(
    market_key: str,
    frame: pd.DataFrame,
    *,
    region: str,
    source: str,
    threshold: float = DEFAULT_THRESHOLD,
) -> list[CrisisEvent]:
    """Peak->trough episodes for one market, deepest-drawdown fields computed from data."""
    series = (
        frame.dropna(subset=["close"])
        .drop_duplicates(subset="date", keep="last")
        .sort_values("date")
        .set_index("date")["close"]
        .astype(float)
    )
    series = series[series > 0]
    turns = date_turning_points(series, threshold)
    dates = series.index
    values = series.to_numpy(dtype=float)

    events: list[CrisisEvent] = []
    for k, (kind, idx) in enumerate(turns):
        if kind != "peak" or k + 1 >= len(turns):
            continue
        next_kind, trough_i = turns[k + 1]
        if next_kind != "trough":
            continue
        peak_i = idx
        drawdown = values[trough_i] / values[peak_i] - 1.0
        # the tail turning point is the only one not confirmed by an opposite move
        provisional = (k + 1) == len(turns) - 1 and _tail_unconfirmed(values, trough_i, threshold)

        after = values[trough_i + 1 :]
        recovered = (after >= values[peak_i]).nonzero()[0]
        if len(recovered):
            rec_i = trough_i + 1 + int(recovered[0])
            recovery_date: str | None = str(dates[rec_i].date())
            recovery_td: int | None = rec_i - trough_i
        else:
            recovery_date, recovery_td = None, None

        peak_d, trough_d = dates[peak_i], dates[trough_i]
        label = (
            f"{peak_d.year} bear"
            if peak_d.year == trough_d.year
            else f"{peak_d.year}-{trough_d.year} bear"
        )
        events.append(
            CrisisEvent(
                market_key=market_key,
                name=f"{market_key} {label}",
                peak_date=str(peak_d.date()),
                trough_date=str(trough_d.date()),
                peak_to_trough_drawdown=round(float(drawdown), 6),
                peak_close=round(float(values[peak_i]), 4),
                trough_close=round(float(values[trough_i]), 4),
                decline_trading_days=int(trough_i - peak_i),
                decline_calendar_days=int((trough_d - peak_d).days),
                recovery_date=recovery_date,
                recovery_trading_days=recovery_td,
                provisional=bool(provisional),
                matched_famous=None,  # filled by cross_check()
                region=region,
                threshold=threshold,
                source=source,
            )
        )
    return events


def _tail_unconfirmed(values: np.ndarray, trough_i: int, threshold: float) -> bool:
    """True when no ``threshold`` rally has yet ratified this trough (still provisional)."""
    return bool(values[trough_i:].max() < values[trough_i] * (1.0 + threshold))


# --------------------------------------------------------------------------------------
# Loading the panel
# --------------------------------------------------------------------------------------


def load_panel(*, panel_only: bool = True) -> dict[str, tuple[pd.DataFrame, str, str]]:
    """``{market_key: (frame, region, source)}`` from the gitignored parquet lake."""
    out_dir = indices_dir()
    loaded: dict[str, tuple[pd.DataFrame, str, str]] = {}
    for spec in MARKETS:
        if panel_only and spec.role != "panel":
            continue
        path = out_dir / f"{spec.key}.parquet"
        if not path.exists():
            continue
        meta_path = out_dir / f"{spec.key}.source.json"
        source = "unknown"
        if meta_path.exists():
            source = json.loads(meta_path.read_text()).get("source_used", "unknown")
        loaded[spec.key] = (pd.read_parquet(path), spec.region, source)
    return loaded


def derive_all_events(
    *, threshold: float = DEFAULT_THRESHOLD, panel_only: bool = True
) -> list[CrisisEvent]:
    """Every >= ``threshold`` drawdown episode in the panel, cross-checked and named."""
    events: list[CrisisEvent] = []
    for key, (frame, region, source) in load_panel(panel_only=panel_only).items():
        events.extend(derive_events(key, frame, region=region, source=source, threshold=threshold))
    return cross_check(events)


# --------------------------------------------------------------------------------------
# Cross-check against the canon  (NOT data — a test of the derivation)
# --------------------------------------------------------------------------------------


@dataclass(frozen=True)
class FamousCrisis:
    """A textbook episode we expect the dating rule to rediscover.

    ``trough_window`` is deliberately generous: we are testing "did the algorithm find an
    episode bottoming around here", not grading it on a specific day.
    """

    name: str
    trough_window: tuple[str, str]
    markets: tuple[str, ...]
    provenance: str


# Provenance for every entry: standard financial-history chronology (NBER recession dating,
# Reinhart & Rogoff "This Time Is Different" ch. 10 crisis chronology, and the episode list
# the task brief specified). Windows are the conventional bottom dates, widened to a quarter.
FAMOUS_CRISES: tuple[FamousCrisis, ...] = (
    FamousCrisis(
        "1929 Wall Street Crash / Great Depression",
        ("1932-04-01", "1933-06-30"),
        ("us_spx",),
        "S&P composite bottom 1932-06-01 (-86%); only us_spx has data this deep.",
    ),
    FamousCrisis(
        "1937-38 recession",
        ("1938-01-01", "1938-06-30"),
        ("us_spx",),
        "Second-leg depression bear, bottom 1938-03-31; classic 'double dip' test case.",
    ),
    FamousCrisis(
        "1973-74 oil shock / Bretton Woods breakdown",
        ("1974-08-01", "1975-01-31"),
        ("us_spx", "us_nya", "jp_nkx"),
        "OPEC embargo + stagflation; SPX bottom 1974-10-03. Only 3 panel series start early enough.",
    ),
    FamousCrisis(
        "1987 Black Monday",
        ("1987-10-01", "1988-02-29"),
        (
            "us_spx",
            "us_ndx",
            "us_rut",
            "us_nya",
            "ca_tsx",
            "uk_ftse",
            "jp_nkx",
            "hk_hsi",
            "sg_sti",
            "au_aord",
        ),
        "1987-10-19 global crash; the panel's first genuinely multi-market event.",
    ),
    FamousCrisis(
        "1990 Japanese bubble burst",
        ("1990-09-01", "1992-12-31"),
        ("jp_nkx",),
        "Nikkei peak 1989-12-29 at 38915; the canonical slow-motion crisis.",
    ),
    FamousCrisis(
        "1997-98 Asian financial crisis",
        ("1997-09-01", "1998-12-31"),
        ("hk_hsi", "kr_kospi", "th_set", "id_jkse", "my_klci", "sg_sti", "tw_twii"),
        "Thai baht float 1997-07-02 -> regional contagion; also LTCM/Russia autumn 1998.",
    ),
    FamousCrisis(
        "2000-02 dot-com bust",
        ("2001-09-01", "2003-06-30"),
        (
            "us_spx",
            "us_ndx",
            "us_rut",
            "us_nya",
            "ca_tsx",
            "uk_ftse",
            "de_dax",
            "fr_cac",
            "ch_smi",
            "nl_aex",
            "es_ibex",
            "jp_nkx",
            "hk_hsi",
            "sg_sti",
        ),
        "Nasdaq peak 2000-03-10; most developed markets bottom Oct-2002 / Mar-2003.",
    ),
    FamousCrisis(
        "2007-09 global financial crisis",
        ("2008-09-01", "2009-06-30"),
        (
            "us_spx",
            "us_ndx",
            "us_rut",
            "us_nya",
            "ca_tsx",
            "mx_mxx",
            "br_bvsp",
            "uk_ftse",
            "de_dax",
            "fr_cac",
            "eu_sx5e",
            "es_ibex",
            "ch_smi",
            "nl_aex",
            "be_bel20",
            "at_atx",
            "il_ta125",
            "jp_nkx",
            "hk_hsi",
            "cn_shc",
            "cn_szc",
            "kr_kospi",
            "tw_twii",
            "in_sensex",
            "sg_sti",
            "id_jkse",
            "th_set",
            "my_klci",
            "au_aord",
        ),
        "The one event essentially every panel market shares; bottoms cluster 2008-10..2009-03.",
    ),
    FamousCrisis(
        "2011 euro sovereign-debt crisis",
        ("2011-08-01", "2012-07-31"),
        ("us_spx", "de_dax", "fr_cac", "eu_sx5e", "es_ibex", "at_atx", "be_bel20"),
        "Aug-2011 US downgrade + periphery spreads; US drawdown only ~-19%, a threshold test.",
    ),
    FamousCrisis(
        "2015-16 China crash / RMB devaluation",
        ("2015-08-01", "2016-03-31"),
        ("cn_shc", "cn_szc", "hk_hsi"),
        "SSE peak 2015-06-12 at 5178; Aug-2015 devaluation, Jan-2016 circuit breakers.",
    ),
    FamousCrisis(
        "2018 Q4 selloff / crypto winter",
        ("2018-10-01", "2019-01-31"),
        ("us_spx", "us_ndx", "us_rut", "crypto_btc", "crypto_eth"),
        "Fed QT + trade war; SPX close-to-close only ~-19.8%, another threshold test.",
    ),
    FamousCrisis(
        "2020 COVID-19 crash",
        ("2020-03-01", "2020-05-31"),
        (
            "us_spx",
            "us_ndx",
            "us_rut",
            "us_nya",
            "ca_tsx",
            "mx_mxx",
            "br_bvsp",
            "ar_merv",
            "uk_ftse",
            "de_dax",
            "fr_cac",
            "eu_sx5e",
            "es_ibex",
            "ch_smi",
            "nl_aex",
            "be_bel20",
            "at_atx",
            "il_ta125",
            "jp_nkx",
            "hk_hsi",
            "cn_shc",
            "cn_szc",
            "kr_kospi",
            "tw_twii",
            "in_sensex",
            "sg_sti",
            "id_jkse",
            "th_set",
            "my_klci",
            "au_aord",
            "crypto_btc",
            "crypto_eth",
        ),
        "Fastest -30%+ in history; near-universal, the panel's cleanest synchronised event.",
    ),
    FamousCrisis(
        "2022 inflation / rate-shock bear",
        ("2022-06-01", "2023-03-31"),
        (
            "us_spx",
            "us_ndx",
            "us_rut",
            "eu_sx5e",
            "de_dax",
            "kr_kospi",
            "tw_twii",
            "crypto_btc",
            "crypto_eth",
        ),
        "CPI shock + fastest hiking cycle since 1980; SPX bottom 2022-10-12 (-25%).",
    ),
)


def cross_check(events: list[CrisisEvent]) -> list[CrisisEvent]:
    """Stamp ``matched_famous`` on derived episodes. Purely annotation — nothing is dropped."""
    by_market: dict[str, list[CrisisEvent]] = {}
    for ev in events:
        by_market.setdefault(ev.market_key, []).append(ev)

    labelled: dict[int, str] = {}
    for famous in FAMOUS_CRISES:
        lo, hi = pd.Timestamp(famous.trough_window[0]), pd.Timestamp(famous.trough_window[1])
        for market in famous.markets:
            for ev in by_market.get(market, []):
                if lo <= pd.Timestamp(ev.trough_date) <= hi:
                    labelled[id(ev)] = famous.name

    return [CrisisEvent(**{**asdict(ev), "matched_famous": labelled.get(id(ev))}) for ev in events]


def coverage_report(events: list[CrisisEvent], panel_keys: set[str]) -> dict[str, object]:
    """Which famous crises were found, which were missed, and which episodes are unnamed."""
    by_market: dict[str, list[CrisisEvent]] = {}
    for ev in events:
        by_market.setdefault(ev.market_key, []).append(ev)

    found: list[dict[str, object]] = []
    missed: list[dict[str, object]] = []
    for famous in FAMOUS_CRISES:
        lo, hi = pd.Timestamp(famous.trough_window[0]), pd.Timestamp(famous.trough_window[1])
        hits, gaps, no_data = [], [], []
        for market in famous.markets:
            if market not in panel_keys:
                no_data.append(market)
                continue
            evs = by_market.get(market, [])
            if not evs:
                no_data.append(market)
                continue
            # was this market even trading (and in the panel) during the window?
            matched = [e for e in evs if lo <= pd.Timestamp(e.trough_date) <= hi]
            if matched:
                hits.append(market)
            else:
                gaps.append(market)
        entry = {
            "crisis": famous.name,
            "expected_markets": len(famous.markets),
            "found_in": sorted(hits),
            "missed_in": sorted(gaps),
            "no_data": sorted(no_data),
        }
        (found if hits else missed).append(entry)

    unnamed = [
        {
            "market_key": e.market_key,
            "peak": e.peak_date,
            "trough": e.trough_date,
            "drawdown": e.peak_to_trough_drawdown,
        }
        for e in events
        if e.matched_famous is None
    ]
    return {"found": found, "fully_missed": missed, "unnamed_episodes": unnamed}


# --------------------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------------------


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--threshold", type=float, default=DEFAULT_THRESHOLD)
    parser.add_argument("--all-series", action="store_true", help="include crosscheck-role series")
    parser.add_argument("--out", default="", help="write events JSON here (default: data dir)")
    args = parser.parse_args()

    panel = load_panel(panel_only=not args.all_series)
    if not panel:
        raise SystemExit(f"no parquet found under {indices_dir()} — run fetch_indices.py first")

    events = derive_all_events(threshold=args.threshold, panel_only=not args.all_series)

    print(f"panel: {len(panel)} markets, threshold {args.threshold:.0%}\n")
    print(f"{'market':14s} {'n':>3s}  {'deepest':>8s}  episodes")
    print("-" * 100)
    per_market = Counter(e.market_key for e in events)
    for key in sorted(panel):
        evs = [e for e in events if e.market_key == key]
        deepest = min((e.peak_to_trough_drawdown for e in evs), default=0.0)
        spans = " ".join(f"{e.trough_date[:4]}({e.peak_to_trough_drawdown:+.0%})" for e in evs)
        print(f"{key:14s} {per_market[key]:3d}  {deepest:+8.1%}  {spans}")

    print(f"\nTOTAL EPISODES (>= {args.threshold:.0%} drawdown): {len(events)}")
    print(f"named by the canon: {sum(1 for e in events if e.matched_famous)}")
    print(f"provisional (unconfirmed bottom): {sum(1 for e in events if e.provisional)}")

    report = coverage_report(events, set(panel))
    print("\n--- famous-crisis cross-check ---")
    for entry in report["found"]:  # type: ignore[union-attr]
        print(
            f"FOUND   {entry['crisis']:48s} {len(entry['found_in']):2d}/"
            f"{entry['expected_markets']:2d} markets"
            + (f"  MISSED IN: {entry['missed_in']}" if entry["missed_in"] else "")
        )
    for entry in report["fully_missed"]:  # type: ignore[union-attr]
        print(f"MISSED  {entry['crisis']:48s} not found in ANY expected market")

    print(f"\nunnamed derived episodes: {len(report['unnamed_episodes'])}")  # type: ignore[arg-type]

    out_path = Path(args.out) if args.out else indices_dir() / "crisis_events.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(
        json.dumps(
            {
                "threshold": args.threshold,
                "dating_rule": "Lunde-Timmermann (2004) alternating peak/trough filter",
                "n_markets": len(panel),
                "n_events": len(events),
                "events": [asdict(e) for e in events],
                "cross_check": report,
            },
            indent=2,
        )
        + "\n"
    )
    print(f"events -> {out_path}")


if __name__ == "__main__":
    main()
