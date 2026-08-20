"""qs-co3z step 2: build the US monthly factor panel and its price-volume counterpart.

Universe rules mirror the A-share side so the comparison is about the market:
  * drop the smallest 30% by market cap and names listed under 12 months
  * exclude non-operating filers (funds/BDCs/trusts) — the FSDS archive carries thousands,
    and their balance sheets make every ratio here meaningless
  * monthly signals, forward return measured the same way (month-end to month-end)
"""

import pathlib
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, "src")
from quant.alpha.fundamental_us import build_us_panels, share_count
from quant.alpha.fundamental_us_specs import all_specs, compute_all

OUT = pathlib.Path.home() / "workspace" / "zc" / "quant" / "research" / "fundamental_us"
EOD = pathlib.Path.home() / "workspace" / "zc" / "data_lake" / "raw" / "eodhd" / "eod" / "US"
START, END = "2011-01", "2026-02"

rec = pd.read_parquet(OUT / "edgar_records.parquet")
print(f"edgar records {len(rec)}, tickers {rec['ticker'].nunique()}", flush=True)

# tickers with real accounting: require the core statement concepts to have ever appeared
core = {"Assets", "Revenues", "NetIncome", "StockholdersEquity"}
have = rec[rec["concept"].isin(core)].groupby("ticker")["concept"].nunique()
cand = set(have[have >= 3].index)
# a plain ticker only: FSDS CIKs without a mapping fall back to the numeric CIK string
cand = {t for t in cand if t.isalpha() and 1 <= len(t) <= 5}
print(f"candidate tickers with core statements: {len(cand)}", flush=True)

months = pd.period_range(START, END, freq="M").astype(str).tolist()
mon_idx = pd.Index(months, name="month")

# ---- price panel from the EODHD archive
px_rows, kept = {}, []
for i, t in enumerate(sorted(cand), 1):
    f = EOD / f"{t}.parquet"
    if not f.exists():
        continue
    try:
        d = pd.read_parquet(f, columns=["date", "adjusted_close", "volume"])
    except Exception:
        continue
    if len(d) < 400:
        continue
    d["date"] = pd.to_datetime(d["date"])
    d = d[(d.date >= "2009-06-01") & (d.date <= "2026-03-01")]
    if d.empty:
        continue
    d["month"] = d.date.dt.to_period("M").astype(str)
    px_rows[t] = d
    kept.append(t)
    if i % 1000 == 0:
        print(f"  price scan {i}/{len(cand)}, kept {len(kept)}", flush=True)
print(f"tickers with usable prices: {len(kept)}", flush=True)

close = pd.DataFrame(index=mon_idx, columns=kept, dtype=float)
dollar_vol = pd.DataFrame(index=mon_idx, columns=kept, dtype=float)
vol21 = pd.DataFrame(index=mon_idx, columns=kept, dtype=float)
for t, d in px_rows.items():
    g = d.groupby("month")
    close[t] = g["adjusted_close"].last().reindex(mon_idx)
    dollar_vol[t] = (g.apply(lambda x: (x["adjusted_close"] * x["volume"]).mean())).reindex(mon_idx)
    r = d.set_index("date")["adjusted_close"].pct_change()
    vol21[t] = (
        r.groupby(d.set_index("date").index.to_period("M").astype(str)).std().reindex(mon_idx)
    )

fwd = close.shift(-1) / close - 1.0
mret = close / close.shift(1) - 1.0
print(f"price panels built: close {close.shape}", flush=True)

# shares outstanding -> market cap. Coalesced across share concepts: no single tag covers
# the market, and market cap is the denominator of the entire Value cluster.
rec_us = rec[rec["ticker"].isin(kept)].copy()
for col in ("period_end", "filed_date"):
    rec_us[col] = pd.to_datetime(rec_us[col], utc=True)
rec_us = rec_us[rec_us["filed_date"] >= rec_us["period_end"]]
sh_panel = share_count(rec_us, mon_idx, kept)
mcap = close * sh_panel
print(f"market cap coverage: {mcap.notna().mean().mean():.1%}", flush=True)

# ---- universe gate.
#
# The A-share side needed only a size cut, because that market has no penny/OTC tail worth
# speaking of. The US tape does, and it poisons everything downstream: the raw panel carried
# NXTT 2022-06 at +109544x (a reverse split priced as a return), DCTH +450x, CDIX +332x, and
# the equal-weight "market" came out at 51% annualised with a 331% monthly std. Any excess
# measured against that is meaningless, and a book that happens to hold one such name prints
# a fake Sharpe. So the gate here is the standard institutional investability screen, not a
# statistical patch applied after the fact.
price_ok = close >= 5.0  # the usual institutional floor; excludes the penny tape
liq_ok = dollar_vol >= 1e6  # ~$1M average daily traded value
mc_pct = mcap.rank(axis=1, pct=True)
age = close.notna().cumsum()
eligible = (mc_pct > 0.30) & (age >= 12) & price_ok & liq_ok & close.notna() & fwd.notna()
# residual data faults survive even a clean screen (a mis-adjusted split on a liquid name),
# so cap the forward return at the same |return| > 100% line data_quality_gate uses for bars.
fwd = fwd.where(fwd.abs() <= 1.0)
eligible &= fwd.notna()
print(f"eligible stock-months: {int(eligible.to_numpy().sum())}", flush=True)
_ok = fwd.where(eligible).stack()
print(
    f"forward return after screen: mean {_ok.mean():+.4f} std {_ok.std():.4f} "
    f"min {_ok.min():+.2f} max {_ok.max():+.2f}",
    flush=True,
)

print("building PIT accounting panels ...", flush=True)
panels = build_us_panels(rec_us, months, kept, mcap.where(eligible))
values, skipped = compute_all(panels)
print(f"\ncomputed {len(values)}/{len(all_specs())} factors; skipped {len(skipped)}", flush=True)
for k, v in list(skipped.items())[:10]:
    print(f"   SKIP {k}: {v}", flush=True)

alpha = fwd.sub(fwd.mean(axis=1), axis=0)


def _stack(wide: pd.DataFrame, name: str) -> pd.Series:
    """Wide -> long with a guaranteed-unique (month, code) index.

    A duplicated ticker column anywhere upstream (the EDGAR ticker map is not injective —
    several CIKs can share a symbol over time) turns the final join into
    Index._join_level on a non-unique index. Dedupe at the seam rather than hoping."""
    w = wide.loc[:, ~wide.columns.duplicated(keep="first")]
    s = w.where(eligible.reindex(index=w.index, columns=w.columns)).stack(future_stack=True)
    s.index.names = ["month", "code"]
    return s[~s.index.duplicated(keep="first")].rename(name)


rows = [_stack(w, n) for n, w in values.items()]
feat = pd.concat(rows, axis=1)
feat.index.names = ["month", "code"]
pv = pd.concat(
    [
        _stack(mret, "ret_1m"),
        _stack(close / close.shift(12) - 1, "ret_12_1"),
        _stack(close / close.shift(6) - 1, "ret_6_1"),
        _stack(close / close.shift(3) - 1, "ret_3_1"),
        _stack(vol21, "vol_21d"),
        _stack(np.log(dollar_vol.where(dollar_vol > 0)), "log_dollar_vol"),
    ],
    axis=1,
)
df = pd.concat([feat, pv, _stack(alpha, "alpha"), _stack(fwd, "ret")], axis=1)
df = df[df["alpha"].notna() & df["ret"].notna()]
print(f"final panel {df.shape}", flush=True)
df.to_parquet(OUT / "us_panel.parquet")
print(f"saved {OUT / 'us_panel.parquet'}", flush=True)
