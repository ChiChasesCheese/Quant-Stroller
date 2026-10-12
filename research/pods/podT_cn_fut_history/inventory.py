"""podT — CN commodity-futures contract-level history inventory (qs-2ytu.6). ZERO-TRIAL data probe.

Question: does per-contract daily data (every listed delivery month, open interest, settlement)
for the DCE / SHFE / ZCE commodity complex (INE / GFEX for completeness) exist on fornax before
2016, deep enough that ``>= 15y across >= 20 品种`` is reachable for a term-structure carry
re-test? No backtest, no ``run_experiment``, no trials are charged.

Reads the jqdata futures archive read-only through :func:`quant.data.cn_ashare.cn_archive_root`
(never a hand-built dataset path) and writes ``inventory_cn_futures.json`` next to this file:

* per 品种 (exchange x variety, plus a renamed-contract lineage key): first / last traded date,
  delivery months listed pre-2016, contracts listed in meta vs contracts with data, calendar gap
  sessions, share of pre-2016 sessions with >= 2 live contracts (the curve a carry signal needs),
  OI and settlement coverage, median daily turnover;
* yearly cross-section width (how many lineages are term-structure-ready and liquid each year);
* ``audit_universe`` / ``audit_bars`` over a deterministic sample of pre-2016 contracts;
* ``breakeven_sharpe`` at the inherited ``k=14`` for the reachable history lengths.

Settlement: the archive has no ``settle`` column, but jqdata's futures ``pre_close`` is the
**previous settlement price** (the daily price-limit band is centred on it, and it differs from
the previous close on most days). ``settle(t) = pre_close(t+1)`` is therefore recoverable for
every session but a contract's last one. The script measures both facts instead of asserting them.

Run on fornax (data host):  ``PYTHONPATH=src python research/pods/podT_cn_fut_history/inventory.py``
Off-host it exits with a message (there is no synthetic mode: the question IS the archive).
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

import pandas as pd

from quant.data.cn_ashare import cn_archive_root
from quant.data.quality import Severity, audit_bars, audit_universe
from quant.experiment.stats import breakeven_sharpe

HERE = Path(__file__).resolve().parent
FUT = cn_archive_root() / "cn_futures"
FUT_DAILY = FUT / "daily"
FUT_META = FUT / "meta" / "securities.parquet"

ARCHIVE_END = pd.Timestamp("2026-07-31")  # cn_futures freeze (POD_BRIEF data traps)
PRE_CUTOFF = pd.Timestamp(
    "2016-01-01"
)  # the window the ticket asks about is everything before this
FIFTEEN_Y_START = ARCHIVE_END - pd.DateOffset(years=15)  # 2011-07-31
FINANCIAL_EXCHANGES = {"CCFX"}  # index / bond futures: different carry mechanism, out of scope
SYNTHETIC_DIGITS = {"8888", "9999", "0000"}  # jqdata main-continuous / index series, not contracts
K_INHERITED = 14  # qs-2ytu.2 admission: cn_fut_carry k~12 + 2 arms
PPY = 252

# Exchange re-specifications of the SAME underlying (old variety -> successor). A carry book
# would chain them; the table reports both the raw variety and the lineage it belongs to.
LINEAGE = {
    "ME": "MA",  # ZCE methanol, re-coded 2014/15
    "TC": "ZC",  # ZCE thermal coal, re-coded 2015/16
    "WS": "WH",  # ZCE strong wheat, re-coded 2012/13
    "WT": "PM",  # ZCE hard wheat -> common wheat, 2012
    "ER": "RI",  # ZCE early indica rice, re-coded 2012/13
    "RO": "OI",  # ZCE rapeseed oil, re-coded 2012/13
}

LIQ_RELAXED = 1e8  # CNY median daily variety turnover — "tradable at <$0.5M" floor
LIQ_PODK = 1e9  # CNY — podK's PIT liquidity screen
LIQ_WINDOW = 250

_CODE_RE = re.compile(r"^([A-Za-z]+)(\d{3,4})\.([A-Z]+)$")


def _parse(code: str) -> tuple[str, str, str] | None:
    m = _CODE_RE.match(code)
    if m is None or m.group(2) in SYNTHETIC_DIGITS:
        return None
    return m.group(1).upper(), m.group(2), m.group(3)


def _load_contract(code: str) -> pd.DataFrame:
    """One contract's TRADED rows. The archive pads every file to the full 2005-01-04..2026-07-31
    calendar with NaN rows; those are storage policy, not sessions, and must be dropped first."""
    fp = FUT_DAILY / f"{code}.parquet"
    if not fp.exists():
        return pd.DataFrame()
    d = pd.read_parquet(fp)
    if d.empty or "close" not in d.columns:
        return pd.DataFrame()
    d = d[d["close"].notna()].copy()
    d["date"] = pd.to_datetime(d["date"])
    return d.sort_values("date").reset_index(drop=True)


def _settlement_evidence(d: pd.DataFrame) -> dict[str, float]:
    """Is ``pre_close`` the previous SETTLE (not the previous close)? Two measurable tells:
    it differs from the previous close, and the limit band is symmetric around it."""
    if len(d) < 3 or "pre_close" not in d.columns:
        return {"n": 0.0}
    prev_close = d["close"].shift(1)
    both = d["pre_close"].notna() & prev_close.notna()
    differs = float((d.loc[both, "pre_close"] - prev_close[both]).abs().gt(1e-9).mean())
    band = d[["high_limit", "low_limit", "pre_close"]].dropna()
    mid = (band["high_limit"] + band["low_limit"]) / 2.0
    centred = float(((mid - band["pre_close"]).abs() / band["pre_close"]).lt(0.002).mean())
    return {"n": float(both.sum()), "pre_close_ne_prev_close": differs, "band_centred": centred}


def _variety_stats(
    var: str, exch: str, codes: list[str], meta_end: pd.Series, calendar: pd.DatetimeIndex
) -> tuple[dict[str, Any], pd.DataFrame]:
    frames = []
    n_listed_pre = 0
    n_empty_pre = 0
    for c in codes:
        d = _load_contract(c)
        expiry = meta_end.get(c, pd.NaT)
        if pd.notna(expiry) and pd.Timestamp("2005-01-04") <= expiry < PRE_CUTOFF:
            n_listed_pre += 1
            if d.empty:
                n_empty_pre += 1
        if d.empty:
            continue
        d["code"] = c
        d["month"] = int(_parse(c)[1][-2:])  # type: ignore[index]
        frames.append(d)
    if not frames:
        return {"variety": var, "exch": exch, "n_contracts_meta": len(codes), "first": None}, (
            pd.DataFrame()
        )
    long = pd.concat(frames, ignore_index=True)
    first, last = long["date"].min(), long["date"].max()
    pre = long[long["date"] < PRE_CUTOFF]

    live = long[(long["volume"].fillna(0) > 0) & (long["open_interest"].fillna(0) > 0)]
    n_live = live.groupby("date")["code"].nunique()
    sess = calendar[(calendar >= first) & (calendar <= last)]
    present = pd.Index(long["date"].unique())
    missing = sess.difference(present)
    sess_pre = sess[sess < PRE_CUTOFF]
    curve_pre = (
        float(n_live.reindex(sess_pre).fillna(0).ge(2).mean()) if len(sess_pre) else float("nan")
    )
    first_curve = n_live[n_live >= 2].index.min() if (n_live >= 2).any() else pd.NaT

    money = long.groupby("date")["money"].sum().reindex(sess).fillna(0.0)
    med_turn = money.rolling(LIQ_WINDOW, min_periods=LIQ_WINDOW // 2).median()
    liq_relaxed_from = med_turn[med_turn >= LIQ_RELAXED].index.min()
    liq_podk_from = med_turn[med_turn >= LIQ_PODK].index.min()

    months_pre = sorted(pre["month"].unique().tolist()) if not pre.empty else []
    per_year_months = (
        pre.assign(y=pre["date"].dt.year).groupby("y")["month"].nunique()
        if not pre.empty
        else pd.Series(dtype=int)
    )
    sample_code = pre["code"].iloc[len(pre) // 2] if not pre.empty else long["code"].iloc[0]
    row = {
        "variety": var,
        "exch": exch,
        "lineage": LINEAGE.get(var, var),
        "n_contracts_meta": len(codes),
        "first": str(first.date()),
        "last": str(last.date()),
        "years": round((last - first).days / 365.25, 2),
        "first_curve": str(first_curve.date()) if pd.notna(first_curve) else None,
        "n_contracts_pre2016": int(pre["code"].nunique()),
        "n_listed_pre2016_meta": n_listed_pre,
        "n_listed_pre2016_no_data": n_empty_pre,
        "months_pre2016": months_pre,
        "min_months_per_year_pre2016": int(per_year_months.min()) if len(per_year_months) else 0,
        "gap_sessions": len(missing),
        "gap_share": round(len(missing) / max(len(sess), 1), 4),
        "curve_share_pre2016": round(curve_pre, 3) if curve_pre == curve_pre else None,
        "oi_present_pre2016": round(float(pre["open_interest"].notna().mean()), 4)
        if not pre.empty
        else None,
        "oi_positive_pre2016": round(float(pre["open_interest"].fillna(0).gt(0).mean()), 4)
        if not pre.empty
        else None,
        "settle_recoverable_pre2016": round(float(pre["pre_close"].notna().mean()), 4)
        if not pre.empty
        else None,
        "zero_volume_rows_pre2016": round(float(pre["volume"].fillna(0).eq(0).mean()), 4)
        if not pre.empty
        else None,
        "median_turnover_cny_m_2005_2015": round(
            float(money[money.index < PRE_CUTOFF].median()) / 1e6, 1
        )
        if (money.index < PRE_CUTOFF).any()
        else None,
        "liquid_1e8_from": str(liq_relaxed_from.date()) if pd.notna(liq_relaxed_from) else None,
        "liquid_1e9_from": str(liq_podk_from.date()) if pd.notna(liq_podk_from) else None,
        "settlement_evidence": _settlement_evidence(
            long[long["code"] == sample_code].reset_index(drop=True)
        ),
    }
    daily = pd.DataFrame(
        {
            "curve": n_live.reindex(sess).fillna(0).ge(2),
            "liq_1e8": med_turn.ge(LIQ_RELAXED),
            "liq_1e9": med_turn.ge(LIQ_PODK),
        }
    )
    return row, daily


def _lineage_rollup(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for r in rows:
        if r.get("first") is None:
            continue
        key = f"{r['lineage']}.{r['exch']}"
        cur = out.setdefault(
            key,
            {
                "lineage": key,
                "members": [],
                "first": r["first"],
                "last": r["last"],
                "first_curve": r["first_curve"],
                "liquid_1e8_from": r["liquid_1e8_from"],
                "liquid_1e9_from": r["liquid_1e9_from"],
            },
        )
        cur["members"].append(r["variety"])
        cur["first"] = min(cur["first"], r["first"])
        cur["last"] = max(cur["last"], r["last"])
        for k in ("first_curve", "liquid_1e8_from", "liquid_1e9_from"):
            vals = [v for v in (cur[k], r[k]) if v is not None]
            cur[k] = min(vals) if vals else None
    for cur in out.values():
        last = pd.Timestamp(cur["last"])
        alive = (ARCHIVE_END - last).days < 60
        cur["alive_at_archive_end"] = alive
        for k in ("first", "first_curve", "liquid_1e8_from", "liquid_1e9_from"):
            v = cur[k]
            cur[f"years_from_{k}"] = (
                round((last - pd.Timestamp(v)).days / 365.25, 2) if v is not None else 0.0
            )
    return sorted(out.values(), key=lambda r: r["first"])


def _audit_sample(meta: pd.DataFrame, n: int, seed: int) -> dict[str, Any]:
    """audit_universe / audit_bars on a deterministic sample of pre-2016 commodity contracts.

    Keys are ``cn.futures.<CODE>.<EXCH>``: ``Symbol.parse`` splits on the first two dots only, so
    the exchange suffix stays inside ``code`` (the ``.XSHG/.XSHE``-style trap: a key built as
    ``cn.futures.<CODE>`` with the suffix stripped would collide across exchanges, e.g. a ZCE and
    a DCE variety sharing letters). There is no ``config/markets/cn_futures.yaml``, so the
    calendar-gap check is skipped by construction — the gap census in the table replaces it.
    """
    pool = meta[(meta["end_date"] < PRE_CUTOFF) & (meta["end_date"] >= pd.Timestamp("2005-03-01"))]
    pool = pool.sample(n=min(n, len(pool)), random_state=seed)
    frames: dict[str, pd.DataFrame] = {}
    for code in pool["code"]:
        d = _load_contract(code)
        if len(d) < 30:
            continue
        frames[f"cn.futures.{code}"] = pd.DataFrame(
            {
                "ts": pd.to_datetime(d["date"]).dt.tz_localize("UTC"),
                "open": d["open"].to_numpy(),
                "high": d["high"].to_numpy(),
                "low": d["low"].to_numpy(),
                "close": d["close"].to_numpy(),
                "volume": d["volume"].fillna(0.0).to_numpy(),
            }
        )
    reports, basket = audit_universe(frames)
    # Zero-volume rows are NOT trades: jqdata stamps open=high=low=pre_close (the previous
    # settle) and close = the exchange-set settle of an untraded month. That is where every
    # ohlc_sanity violation lives; measure it, then re-audit on traded rows only.
    zero_vol_viol = total_viol = 0
    for df in frames.values():
        hi = df[["open", "close", "low"]].max(axis=1)
        lo = df[["open", "close", "high"]].min(axis=1)
        viol = (df["high"] < hi - 1e-9) | (df["low"] > lo + 1e-9)
        total_viol += int(viol.sum())
        zero_vol_viol += int((viol & df["volume"].eq(0)).sum())
    traded = {s: df[df["volume"] > 0].reset_index(drop=True) for s, df in frames.items()}
    traded = {s: df for s, df in traded.items() if len(df) >= 30}

    def _tally(reps: list[Any]) -> dict[str, Any]:
        worst = [r.worst for r in reps]
        by_check: dict[str, dict[str, int]] = {}
        for r in reps:
            for c in r.checks:
                if c.severity is not Severity.OK:
                    by_check.setdefault(c.name, {}).setdefault(c.severity.value, 0)
                    by_check[c.name][c.severity.value] += 1
        return {
            "n": len(reps),
            "pass_ok": sum(w is Severity.OK for w in worst),
            "warn": sum(w is Severity.WARN for w in worst),
            "fail": sum(w is Severity.FAIL for w in worst),
            "non_ok_by_check": by_check,
        }

    # Single contracts live ~1y by construction, so the equity-default sample_size check
    # (FAIL < 2y) fails every one of them. Re-audit with a contract-lifetime floor so the
    # remaining checks (ohlc sanity, staleness, outliers, basis) are what the rate measures.
    tuned = [
        audit_bars(df, timeframe="1d", min_years_warn=0.5, min_years_fail=0.1)
        for df in frames.values()
    ]
    tuned_traded = [
        audit_bars(df, timeframe="1d", min_years_warn=0.5, min_years_fail=0.1)
        for df in traded.values()
    ]
    fails_traded = [
        {"symbol": s, "checks": [c.message for c in r.checks if c.severity is Severity.FAIL]}
        for s, r in zip(traded, tuned_traded, strict=True)
        if r.worst is Severity.FAIL
    ]
    return {
        "seed": seed,
        "n_drawn": len(pool),
        "n_audited": len(frames),
        "default_thresholds": _tally(reports),
        "contract_lifetime_thresholds": _tally(tuned),
        "ohlc_violations_total": total_viol,
        "ohlc_violations_on_zero_volume_rows": zero_vol_viol,
        "traded_rows_contract_lifetime_thresholds": _tally(tuned_traded),
        "traded_rows_fail_detail": fails_traded[:25],
        "basket": [
            {"name": c.name, "severity": c.severity.value, "message": c.message} for c in basket
        ],
    }


def render_markdown(inv: dict[str, Any]) -> str:
    """The README tables, rendered from the committed JSON (works off-host)."""

    def months(ms: list[int]) -> str:
        return "all 12" if len(ms) == 12 else ",".join(str(m) for m in ms)

    def pct(x: float | None) -> str:
        return "—" if x is None else f"{100 * x:.0f}%"

    shares = {r["lineage"]: r for r in inv["lineages"]}
    lines = [
        "| 品种 | exch | lineage | first traded "
        "| contracts traded pre-2016 / expired 2005-15 in meta / of those, no data "
        "| delivery months pre-2016 | gap sessions | ≥2 live contracts (pre-2016) "
        "| OI present | settle recoverable | median turnover 2005-15 (¥m) "
        "| lineage 15y share: curve ∧ ≥¥1亿 / ≥¥10亿 |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    rows = [r for r in inv["varieties"] if r.get("first") and r["first"] < str(PRE_CUTOFF.date())]
    for r in sorted(rows, key=lambda r: (r["first"], r["exch"], r["variety"])):
        lin = shares.get(f"{r['lineage']}.{r['exch']}", {})
        turnover = r["median_turnover_cny_m_2005_2015"]
        lines.append(
            f"| {r['variety']} | {r['exch']} | {r['lineage']} | {r['first']} "
            f"| {r['n_contracts_pre2016']} / {r['n_listed_pre2016_meta']} "
            f"/ {r['n_listed_pre2016_no_data']} "
            f"| {months(r['months_pre2016'])} | {r['gap_sessions']} "
            f"| {pct(r['curve_share_pre2016'])} | {pct(r['oi_present_pre2016'])} "
            f"| {pct(r['settle_recoverable_pre2016'])} "
            f"| {'—' if turnover is None else f'{turnover:,.0f}'} "
            f"| {pct(lin.get('share15y_liq_1e8'))} / {pct(lin.get('share15y_liq_1e9'))} |"
        )
    lines += [
        "",
        "| lineage | members | first traded | alive 2026-07 | 15y share curve "
        "| curve ∧ ≥¥1亿 | curve ∧ ≥¥10亿 |",
        "|---|---|---|---|---|---|---|",
    ]
    for r in inv["lineages"]:
        if r["first"] > str(FIFTEEN_Y_START.date()):
            continue
        lines.append(
            f"| {r['lineage']} | {'+'.join(r['members'])} | {r['first']} "
            f"| {'yes' if r['alive_at_archive_end'] else 'no'} | {pct(r['share15y_curve'])} "
            f"| {pct(r['share15y_liq_1e8'])} | {pct(r['share15y_liq_1e9'])} |"
        )
    width = inv["yearly_cross_section_width_median"]
    years = sorted(width["curve"])
    lines += [
        "",
        "| year | " + " | ".join(years) + " |",
        "|---|" + "---|" * len(years),
    ]
    for crit, label in (
        ("curve", "curve"),
        ("liq_1e8", "curve ∧ ≥¥1亿"),
        ("liq_1e9", "curve ∧ ≥¥10亿"),
    ):
        lines.append(f"| {label} | " + " | ".join(str(width[crit][y]) for y in years) + " |")
    return "\n".join(lines) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--audit-n", type=int, default=300)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--out", type=Path, default=HERE / "inventory_cn_futures.json")
    ap.add_argument(
        "--render",
        action="store_true",
        help="print the README markdown tables from the committed --out JSON (off-host OK)",
    )
    args = ap.parse_args()
    if args.render:
        print(render_markdown(json.loads(args.out.read_text())), end="")
        return 0
    if not FUT_META.exists() or not FUT_DAILY.is_dir():
        print(f"no cn_futures archive under {FUT} — run on fornax (data host).", file=sys.stderr)
        return 2

    meta = pd.read_parquet(FUT_META)
    meta["end_date"] = pd.to_datetime(meta["end_date"])
    parsed = meta["code"].map(_parse)
    meta = meta[parsed.notna() & ~meta["exch"].isin(FINANCIAL_EXCHANGES)].copy()
    meta["variety"] = meta["code"].map(lambda c: _parse(c)[0])  # type: ignore[index]
    meta_end = pd.Series(meta["end_date"].to_numpy(), index=meta["code"].to_numpy())

    # Session calendar proxy: union of dates on which ANY commodity contract traded.
    by_var: dict[tuple[str, str], list[str]] = {}
    for code, var, exch in zip(meta["code"], meta["variety"], meta["exch"], strict=True):
        by_var.setdefault((var, exch), []).append(code)
    dates: set[pd.Timestamp] = set()
    for codes in by_var.values():
        for c in codes[:: max(1, len(codes) // 12)]:  # a spread of contracts per variety suffices
            d = _load_contract(c)
            dates.update(d["date"].tolist())
    calendar = pd.DatetimeIndex(sorted(dates))

    rows: list[dict[str, Any]] = []
    daily: dict[str, pd.DataFrame] = {}
    for (var, exch), codes in sorted(by_var.items(), key=lambda kv: (kv[0][1], kv[0][0])):
        row, dd = _variety_stats(var, exch, sorted(codes), meta_end, calendar)
        rows.append(row)
        if not dd.empty:
            key = f"{LINEAGE.get(var, var)}.{exch}"
            dd = dd.reindex(calendar, fill_value=False).astype(bool)
            daily[key] = dd if key not in daily else (daily[key] | dd)
        print(f"{exch} {var}: first={row.get('first')}", file=sys.stderr, flush=True)

    lineages = _lineage_rollup(rows)
    # Sustained, not "first ever": share of the last-15y sessions on which the lineage has a
    # live curve (>= 2 traded contracts with OI) AND clears each turnover floor. A variety that
    # was liquid in 2005 and then dead for a decade (FU, WH, WR...) must not count.
    window = calendar[calendar >= FIFTEEN_Y_START]
    for r in lineages:
        dd = daily.get(r["lineage"])
        for crit in ("curve", "liq_1e8", "liq_1e9"):
            share = (
                float((dd["curve"] & dd[crit]).reindex(window).fillna(False).mean())
                if dd is not None
                else 0.0
            )
            r[f"share15y_{crit}"] = round(share, 3)
    width = {}
    for crit in ("curve", "liq_1e8", "liq_1e9"):
        # a lineage counts on a session when its curve exists AND (for liq_*) it clears the floor
        mask = pd.DataFrame({k: v["curve"] & v[crit] for k, v in daily.items()})
        width[crit] = mask.sum(axis=1).groupby(mask.index.year).median().astype(int).to_dict()

    def _count(field: str, start: pd.Timestamp) -> int:
        return sum(
            1
            for r in lineages
            if r["alive_at_archive_end"]
            and r[field] is not None
            and pd.Timestamp(r[field]) <= start
        )

    decision_counts = {
        f"{label}_by_{FIFTEEN_Y_START.date()}": _count(field, FIFTEEN_Y_START)
        for label, field in (
            ("traded", "first"),
            ("curve_ge2_live_contracts", "first_curve"),
            ("liquid_1e8", "liquid_1e8_from"),
            ("liquid_1e9", "liquid_1e9_from"),
        )
    }
    for crit in ("curve", "liq_1e8", "liq_1e9"):
        # only lineages that actually HAVE 15y (traded by the window start) can be "sustained";
        # a 2012 listing can clear 90% of the window's sessions and still be 14y long
        decision_counts[f"sustained90_{crit}_since_{FIFTEEN_Y_START.date()}"] = sum(
            1
            for r in lineages
            if r["alive_at_archive_end"]
            and pd.Timestamp(r["first"]) <= FIFTEEN_Y_START
            and r[f"share15y_{crit}"] >= 0.9
        )
    # Effective history for a cross-sectional book = from the first year whose median width
    # (curve AND liquid) reaches N, to the archive end.
    eff_start = {
        f"{crit}_width>={n}": next((int(y) for y, w in sorted(width[crit].items()) if w >= n), None)
        for crit in ("liq_1e8", "liq_1e9")
        for n in (10, 15, 20)
    }
    eff_years = {
        k: round((ARCHIVE_END - pd.Timestamp(year=y, month=1, day=1)).days / 365.25, 2)
        for k, y in eff_start.items()
        if y is not None
    }
    horizons = sorted({10.5, 10.8, 15.0, 20.0, 21.0, 21.5, *eff_years.values()})
    breakeven = {f"T={y}y": round(breakeven_sharpe(K_INHERITED, int(y * PPY)), 3) for y in horizons}
    out = {
        "ticket": "qs-2ytu.6",
        "archive": "jqdata cn_futures (fornax), read via quant.data.cn_ashare.cn_archive_root()",
        "archive_end": str(ARCHIVE_END.date()),
        "fifteen_year_start": str(FIFTEEN_Y_START.date()),
        "n_varieties_commodity": len(rows),
        "decision_counts_alive_lineages": decision_counts,
        "yearly_cross_section_width_median": {
            k: {str(y): n for y, n in v.items()} for k, v in width.items()
        },
        "effective_start_year": eff_start,
        "effective_years": eff_years,
        "breakeven_sharpe_k14": breakeven,
        "lineages": lineages,
        "varieties": rows,
        "audit": _audit_sample(meta, args.audit_n, args.seed),
    }
    args.out.write_text(json.dumps(out, indent=1, ensure_ascii=False, default=str) + "\n")
    print(
        json.dumps(
            {
                k: out[k]
                for k in (
                    "decision_counts_alive_lineages",
                    "effective_years",
                    "breakeven_sharpe_k14",
                )
            },
            indent=1,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
