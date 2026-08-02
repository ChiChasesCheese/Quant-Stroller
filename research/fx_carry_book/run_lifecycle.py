"""FX carry book + crash-timing overlay — the whole lifecycle in one runnable file.

Specification, search grid, judging criterion and kill conditions were fixed in ``DESIGN.md``
before this file produced a number. Nothing here may be changed in response to a result; a
change is a new trial and must be charged as one.

Stages, in the order the argument runs:

  1  panel    daily spot on ONE clock + lagged short rates -> month-end panel
  2  K1       the unconditional carry book. Is there a premium to modulate at all?
  3  control  a zero-parameter rule overlay. The thing the model must beat.
  4  model    small cross-sectional attention net, purged walk-forward, 5 seeds
  5  gates    tail_gain_gate (the declared claim) + run_experiment (the ledger)
  6  verdict  lifecycle close

Usage (fornax, zc env)::

    QUANT_LEDGER=$HOME/workspace/zc/.quant/ledger python research/fx_carry_book/run_lifecycle.py
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from quant.data.fx import canonical_pair, tradeable_start, usd_per_unit
from quant.data.macro.sources.fred_csv_src import FredCsvMacroSource
from quant.data.macro.store import MacroStore
from quant.data.quality import min_detectable_sharpe
from quant.data.tick.histdata import default_root
from quant.data.tick.quotes import resample_quote_bars
from quant.experiment.harness import run_experiment
from quant.experiment.ledger import LedgerRoot

# ---- everything below is the pre-registration, transcribed. Do not edit post-hoc. ----
CCYS = ["EUR", "JPY", "GBP", "CHF", "AUD", "NZD", "CAD", "SEK", "NOK",
        "MXN", "ZAR", "PLN", "HUF", "CZK"]  # fmt: skip
PAIRS = {c: canonical_pair(f"{c}USD") for c in CCYS}
CUT_HOUR = 21  # UTC — one clock for every pair
RATE_LAG_MONTHS = 1  # month-end can only know the previous month's published rate
QUANTILES = {"tercile": 1 / 3, "quartile": 1 / 4}  # THE declared grid: n_trials = 2
N_TRIALS_DECLARED = 2  # charged to the tail gate's Bonferroni, exactly as DESIGN.md §9 says
SEEDS = (42, 43, 44, 45, 46)
MIN_TRAIN_MONTHS = 96
REFIT_EVERY = 12
EMBARGO_MONTHS = 1
FEATURES = ["carry", "carry_chg", "mom_252", "rev_21", "vol_63", "dd_252"]


# ------------------------------------------------------------------ stage 1: panel


def daily_spot(root: Path) -> pd.DataFrame:
    """USD-per-unit daily closes, one clock, clipped to each currency's float date."""
    cols: dict[str, pd.Series] = {}
    for ccy, pair in PAIRS.items():
        parts = []
        for sub in ("m1q", "m1"):
            files = sorted((root / pair / sub).glob("*.parquet"))
            if files:
                parts.append(pd.concat([pd.read_parquet(f) for f in files], ignore_index=True))
        if not parts:
            print(f"  {pair}: NO DATA")
            continue
        minute = pd.concat(parts, ignore_index=True)
        minute["ts"] = pd.to_datetime(minute["ts"], utc=True)
        minute = minute.sort_values("ts").drop_duplicates("ts")
        for c in ("spread_bps_mean", "spread_bps_median", "spread_bps_p95", "crossed_share"):
            if c not in minute:
                minute[c] = np.nan
        if "n_quotes" not in minute:
            minute["n_quotes"] = 1
        minute["ts"] = minute["ts"] - pd.Timedelta(hours=CUT_HOUR)
        day = resample_quote_bars(minute, "1D")
        day = day[day["ts"].dt.dayofweek < 6]
        idx = pd.DatetimeIndex((day["ts"] - pd.Timedelta(days=1)).dt.normalize()).tz_localize(None)
        px = pd.Series(day["close"].astype(float).to_numpy(), index=idx)
        px = px[px.index >= tradeable_start(pair).tz_localize(None)]
        cols[ccy] = usd_per_unit(pair, px[px.index.dayofweek < 5])
        print(
            f"  {pair:7s} -> {ccy}: {len(cols[ccy]):5d} days [{px.index[0].date()}..{px.index[-1].date()}]"
        )
    return pd.DataFrame(cols).sort_index()


def measured_spreads(root: Path) -> dict[str, float]:
    """Quote-weighted median spread per currency, from the tick years we hold."""
    out: dict[str, float] = {}
    for ccy, pair in PAIRS.items():
        files = sorted((root / pair / "m1q").glob("*.parquet"))
        if not files:
            out[ccy] = np.nan
            continue
        bars = pd.concat([pd.read_parquet(f) for f in files], ignore_index=True)
        good = bars.dropna(subset=["spread_bps_median"])
        out[ccy] = (
            float(np.average(good["spread_bps_median"], weights=good["n_quotes"]))
            if len(good)
            else np.nan
        )
    return out


def short_rates() -> pd.DataFrame:
    """Monthly short rates in percent, LAGGED — month-end knows last month's print.

    Cache-first out of ``market_data/macro`` (the committed baseline), network only as a
    fallback. Not an optimization: fornax reaches FRED with ``curl`` but every Python HTTP
    client there times out on the read, so a research run that depended on a live fetch
    would be reproducible on one machine and not the other."""
    ids = [f"SR_{c}" for c in ["USD", *CCYS]]
    lo, hi = datetime(1995, 1, 1, tzinfo=UTC), datetime(2030, 1, 1, tzinfo=UTC)
    store = MacroStore()
    raw = store.read(ids, lo, hi)
    if raw.empty:
        raw = FredCsvMacroSource().fetch(ids, lo, hi)
        if not raw.empty:
            store.write(raw)
    wide = raw.pivot_table(index="date", columns="series_id", values="value")
    wide.index = pd.DatetimeIndex(wide.index).tz_localize(None) + pd.offsets.MonthEnd(0)
    wide = wide.sort_index().shift(RATE_LAG_MONTHS)
    wide.columns = [c.replace("SR_", "") for c in wide.columns]
    return wide


def month_end_panel(spot: pd.DataFrame, rates: pd.DataFrame) -> dict[str, pd.DataFrame]:
    """Month-end features + the NEXT month's excess return, per currency.

    The excess return of a long-foreign / short-USD position is the spot move **plus the
    rate differential earned** — not the spot move alone. Costing an FX carry book off spot
    returns only would delete the premium the book exists to harvest (this is the same
    mistake qs-jmcq flags in the financing charge, seen from the other side)."""
    me = spot.resample("ME").last()
    logret = np.log(spot).diff()

    carry = (rates[CCYS] - rates[["USD"]].to_numpy()).reindex(me.index).ffill()
    feats: dict[str, pd.DataFrame] = {}
    feats["carry"] = carry
    feats["carry_chg"] = carry.diff(3)
    feats["mom_252"] = np.log(
        me / spot.reindex(me.index - pd.Timedelta(days=365), method="ffill").to_numpy()
    )
    feats["rev_21"] = -np.log(me / me.shift(1))
    feats["vol_63"] = logret.rolling(63).std().resample("ME").last() * np.sqrt(252)
    feats["dd_252"] = me / me.rolling(12).max() - 1.0

    # next month's EXCESS return: spot change + carry accrual, both known only at t+1
    spot_ret = me.shift(-1) / me - 1.0
    excess = spot_ret + carry / 100.0 / 12.0
    feats["excess_fwd"] = excess
    # global state: how disorderly the whole cross-section is right now
    feats["xs_vol"] = pd.DataFrame(
        {c: feats["vol_63"].median(axis=1) for c in me.columns}, index=me.index
    )
    return feats


def zscore(df: pd.DataFrame) -> pd.DataFrame:
    m, s = df.mean(axis=1), df.std(axis=1)
    return df.sub(m, axis=0).div(s.replace(0, np.nan), axis=0)


# ------------------------------------------------------------------ stage 2: the book


def carry_weights(carry: pd.DataFrame, q: float, valid: pd.DataFrame) -> pd.DataFrame:
    """Long the top-q carry, short the bottom-q, dollar-neutral, gross 1.0."""
    c = carry.where(valid)
    r = c.rank(axis=1, pct=True)
    long = (r > 1 - q).astype(float).where(c.notna(), 0.0)
    short = (r <= q).astype(float).where(c.notna(), 0.0)
    w = long.div(long.sum(axis=1).replace(0, np.nan), axis=0) - short.div(
        short.sum(axis=1).replace(0, np.nan), axis=0
    )
    return w.fillna(0.0) * 0.5


def book_returns(w: pd.DataFrame, excess: pd.DataFrame, cost_bps: pd.Series) -> pd.DataFrame:
    """Monthly gross / net / turnover of a weight plan."""
    gross = (w * excess).sum(axis=1)
    turn = (w - w.shift(1)).abs()
    cost = (turn * cost_bps.reindex(w.columns).to_numpy() / 1e4).sum(axis=1)
    return pd.DataFrame({"gross": gross, "net": gross - cost, "turnover": turn.sum(axis=1)})


def daily_book(
    w: pd.DataFrame, spot: pd.DataFrame, carry: pd.DataFrame, cost_bps: pd.Series
) -> pd.Series:
    """Daily net return path of a monthly weight plan.

    Maximum drawdown on MONTHLY returns is not the drawdown anyone experiences — a book can
    lose and recover inside a month and the monthly series will never show it. Since the
    declared claim is about the tail, the equity curve it is judged on has to be the daily
    one. (The repo's tail gate also refuses fewer than 250 observations, which a 78-month
    out-of-sample window cannot supply; that floor is what surfaced this.)"""
    daily_ret = spot.pct_change(fill_method=None)
    accrual = carry.reindex(daily_ret.index, method="ffill") / 100.0 / 252.0
    excess_d = daily_ret + accrual
    held = w.reindex(daily_ret.index, method="ffill")
    gross = (held.shift(1) * excess_d).sum(axis=1)
    # Rebalance cost lands on the day the new weights take effect, not smeared across the month.
    turn = (w - w.shift(1)).abs()
    cost_m = (turn * cost_bps.reindex(w.columns).to_numpy() / 1e4).sum(axis=1)
    cost_d = pd.Series(0.0, index=daily_ret.index)
    for ts, c in cost_m.dropna().items():
        loc = daily_ret.index.searchsorted(ts)
        if loc < len(cost_d):
            cost_d.iloc[loc] += c
    return (gross - cost_d).dropna()


def perf(r: pd.Series, ppy: int = 12) -> dict[str, float]:
    r = r.dropna()
    if len(r) < 12 or r.std() == 0:
        return {"sharpe": 0.0, "ann_ret": 0.0, "ann_vol": 0.0, "maxdd": 0.0, "n": len(r)}
    eq = (1 + r).cumprod()
    return {
        "sharpe": float(r.mean() / r.std() * np.sqrt(ppy)),
        "sortino": float(r.mean() / r[r < 0].std() * np.sqrt(ppy)) if (r < 0).any() else 0.0,
        "ann_ret": float(r.mean() * ppy * 100),
        "ann_vol": float(r.std() * np.sqrt(ppy) * 100),
        "maxdd": float((eq / eq.cummax() - 1).min() * 100),
        "skew": float(r.skew()),
        "n": len(r),
    }


# ------------------------------------------------------------------ stage 4: the model


class CrossSectionalTimer:
    """Small shared-encoder + one cross-sectional attention layer -> exposure in [0,1].

    Deliberately small (target < 5k params). It cannot change position signs — it only
    scales the carry book's weights — so the worst it can do is miss returns, never invert
    them. See DESIGN.md §7."""

    def __init__(self, n_feat: int, hidden: int = 16, seed: int = 0):
        import torch
        from torch import nn

        torch.manual_seed(seed)
        self.torch = torch
        self.enc = nn.Sequential(nn.Linear(n_feat, hidden), nn.GELU(), nn.Linear(hidden, hidden))
        self.attn = nn.MultiheadAttention(hidden, 2, batch_first=True)
        self.head = nn.Sequential(
            nn.Linear(hidden + 1, 8), nn.GELU(), nn.Dropout(0.2), nn.Linear(8, 1)
        )
        self.params = (
            list(self.enc.parameters())
            + list(self.attn.parameters())
            + list(self.head.parameters())
        )
        self.n_params = sum(p.numel() for p in self.params)

    def forward(self, x, g, train: bool):
        torch = self.torch
        self.enc.train(train)
        self.attn.train(train)
        self.head.train(train)
        h = self.enc(x)  # (T, N, H)
        a, _ = self.attn(h, h, h)
        pooled = (h + a).mean(dim=1)  # (T, H)
        z = torch.cat([pooled, g.unsqueeze(-1)], dim=-1)
        return torch.sigmoid(self.head(z)).squeeze(-1)  # (T,) in [0,1]

    def fit(self, x, g, r, xv, gv, rv, epochs=300, lr=3e-3, wd=1e-2, patience=40):
        torch = self.torch
        opt = torch.optim.AdamW(self.params, lr=lr, weight_decay=wd)
        best, best_state, bad = -1e9, None, 0
        for _ in range(epochs):
            opt.zero_grad()
            e = self.forward(x, g, True)
            pnl = e * r
            # Sortino: the declared claim is about the tail, so the objective must be too.
            down = pnl[pnl < 0]
            loss = -(pnl.mean() / (down.std() + 1e-6)) if len(down) > 2 else -pnl.mean()
            loss.backward()
            opt.step()
            with torch.no_grad():
                pv = self.forward(xv, gv, False) * rv
                dv = pv[pv < 0]
                score = float(pv.mean() / (dv.std() + 1e-6)) if len(dv) > 2 else float(pv.mean())
            if score > best:
                best, bad = score, 0
                best_state = [p.detach().clone() for p in self.params]
            else:
                bad += 1
                if bad >= patience:
                    break
        if best_state:
            with torch.no_grad():
                for p, b in zip(self.params, best_state, strict=True):
                    p.copy_(b)
        return best


def walk_forward_exposure(feats: dict, book: pd.Series, seed: int) -> pd.Series:
    """Purged walk-forward exposure path. Only ever trained on strictly prior months."""
    import torch

    idx = book.index
    feat = np.stack([zscore(feats[k]).reindex(idx).to_numpy() for k in FEATURES], axis=-1)
    feat = np.nan_to_num(feat, nan=0.0, posinf=0.0, neginf=0.0).astype(np.float32)
    glob = zscore(feats["xs_vol"]).reindex(idx).iloc[:, 0].fillna(0.0).to_numpy().astype(np.float32)
    y = book.to_numpy().astype(np.float32)

    out = pd.Series(np.nan, index=idx)
    start = MIN_TRAIN_MONTHS
    while start < len(idx):
        stop = min(start + REFIT_EVERY, len(idx))
        tr_end = start - EMBARGO_MONTHS
        va_start = max(0, tr_end - 24)
        model = CrossSectionalTimer(len(FEATURES), seed=seed)
        t = lambda a: torch.from_numpy(a)  # noqa: E731
        model.fit(
            t(feat[:va_start]), t(glob[:va_start]), t(y[:va_start]),
            t(feat[va_start:tr_end]), t(glob[va_start:tr_end]), t(y[va_start:tr_end]),
        )  # fmt: skip
        with torch.no_grad():
            e = model.forward(t(feat[start:stop]), t(glob[start:stop]), False).numpy()
        out.iloc[start:stop] = e
        start = stop
    return out


def rule_exposure(feats: dict, idx: pd.DatetimeIndex) -> pd.Series:
    """Zero-parameter control: step out when cross-sectional vol is in its top quintile.

    'High dispersion is when carry crashes' is the one state variable the literature agrees
    on. The quintile threshold is EXPANDING-WINDOW (only past months), so this arm has no
    look-ahead and no fitted parameter."""
    v = feats["xs_vol"].reindex(idx).iloc[:, 0]
    thresh = v.expanding(min_periods=36).quantile(0.8)
    return (v <= thresh).astype(float).reindex(idx).fillna(1.0)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default="")
    ap.add_argument("--out", default="research/logs/fx_carry_lifecycle.json")
    args = ap.parse_args()
    root = Path(args.root) if args.root else default_root()
    report: dict = {"design": "research/fx_carry_book/DESIGN.md", "ticket": "qs-dny3"}

    print("=" * 96, "\nSTAGE 1 — panel\n", "=" * 96, sep="")
    spot = daily_spot(root)
    spreads = pd.Series(measured_spreads(root))
    rates = short_rates()
    panel = month_end_panel(spot, rates)
    valid = panel["carry"].notna() & panel["excess_fwd"].notna() & (panel["vol_63"].notna())
    keep = valid.sum(axis=1) >= 8
    months = valid.index[keep]
    print(f"\nmeasured spread (bps): {spreads.round(2).to_dict()}")
    print(f"month-end panel: {len(months)} months [{months[0].date()} .. {months[-1].date()}], "
          f"{valid.loc[months].sum(axis=1).min()}-{valid.loc[months].sum(axis=1).max()} currencies/month")  # fmt: skip
    span_years = (months[-1] - months[0]).days / 365.25
    floor = min_detectable_sharpe(span_years)
    report["panel"] = {
        "months": len(months), "span_years": span_years,
        "first": str(months[0].date()), "last": str(months[-1].date()),
        "min_detectable_sharpe": floor, "spread_bps": spreads.round(3).to_dict(),
    }  # fmt: skip

    print("\n" + "=" * 96, "\nSTAGE 2 — K1: is there a premium to modulate?\n", "=" * 96, sep="")
    books: dict[str, pd.DataFrame] = {}
    for name, q in QUANTILES.items():
        w = carry_weights(panel["carry"].loc[months], q, valid.loc[months])
        books[name] = book_returns(w, panel["excess_fwd"].loc[months], spreads)
        p = perf(books[name]["net"])
        report.setdefault("K1", {})[name] = {
            **p,
            "ann_turnover": float(books[name]["turnover"].mean() * 12),
        }
        print(f"  {name:9s} net Sharpe {p['sharpe']:+.3f}  ann {p['ann_ret']:+6.2f}%  "
              f"vol {p['ann_vol']:5.2f}%  maxDD {p['maxdd']:7.2f}%  skew {p['skew']:+.2f}  "
              f"turnover {books[name]['turnover'].mean() * 12:.1f}x")  # fmt: skip
    best_name = max(books, key=lambda k: perf(books[k]["net"])["sharpe"])
    base = books[best_name]["net"]
    k1 = perf(base)["sharpe"]
    print(f"\n  min detectable Sharpe at {span_years:.1f}y = {floor:.3f}")
    print(
        f"  K1: best unconditional carry book = {best_name}, net Sharpe {k1:+.3f} -> "
        f"{'PASS' if k1 > floor else 'FAIL'}"
    )
    report["K1_verdict"] = {
        "best": best_name,
        "sharpe": k1,
        "floor": floor,
        "pass": bool(k1 > floor),
    }
    if k1 <= floor:
        print(
            "\n  K1 FAILED — there is no premium to modulate. Stopping before any model, "
            "as pre-registered."
        )
        report["verdict"] = "REJECT — K1: no premium"
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text(json.dumps(report, indent=1, default=float))
        return 0

    # Daily equity path for the winning book — the curve the tail claim is judged on.
    w_best = carry_weights(panel["carry"].loc[months], QUANTILES[best_name], valid.loc[months])
    base_d = daily_book(w_best, spot, panel["carry"], spreads)
    pb_d = perf(base_d, ppy=252)
    print(f"  daily equity path: n={pb_d['n']}  Sharpe {pb_d['sharpe']:+.3f}  "
          f"maxDD {pb_d['maxdd']:.2f}%  (monthly returns showed {perf(base)['maxdd']:.2f}% "
          f"— they hide intra-month drawdown)")  # fmt: skip
    report["K1_daily"] = pb_d

    print(
        "\n" + "=" * 96,
        "\nSTAGE 3 — control arm: a rule with zero fitted parameters\n",
        "=" * 96,
        sep="",
    )
    e_rule = rule_exposure(panel, months)
    e_rule_d = e_rule.shift(1).reindex(base_d.index, method="ffill").fillna(1.0)
    r_rule_d = base_d * e_rule_d
    p_rule = perf(r_rule_d, ppy=252)
    report["control_rule"] = {**p_rule, "d_sharpe": p_rule["sharpe"] - pb_d["sharpe"],
                              "d_maxdd": p_rule["maxdd"] - pb_d["maxdd"],
                              "avg_exposure": float(e_rule_d.mean())}  # fmt: skip
    print(f"  rule overlay (daily): Sharpe {p_rule['sharpe']:+.3f} "
          f"(d {p_rule['sharpe'] - pb_d['sharpe']:+.3f})  maxDD {p_rule['maxdd']:7.2f}% "
          f"(d {p_rule['maxdd'] - pb_d['maxdd']:+.2f}pt)  avg exposure {e_rule_d.mean():.3f}")  # fmt: skip

    print(
        "\n" + "=" * 96,
        "\nSTAGE 4 — model overlay, purged walk-forward, 5 seeds\n",
        "=" * 96,
        sep="",
    )
    model_rows, exposures = {}, {}
    for seed in SEEDS:
        e = walk_forward_exposure(panel, base, seed)
        e_d = e.shift(1).reindex(base_d.index, method="ffill").dropna()
        b_d = base_d.reindex(e_d.index).dropna()
        e_d = e_d.reindex(b_d.index)
        r_d = b_d * e_d
        exposures[seed] = (r_d, b_d, e_d)
        pm, bb = perf(r_d, ppy=252), perf(b_d, ppy=252)
        model_rows[seed] = {**pm, "d_sharpe": pm["sharpe"] - bb["sharpe"],
                            "d_maxdd": pm["maxdd"] - bb["maxdd"],
                            "avg_exposure": float(e_d.mean()),
                            "exposure_sd": float(e_d.std()),
                            "exposure_p05": float(e_d.quantile(0.05)),
                            "exposure_p95": float(e_d.quantile(0.95))}  # fmt: skip
        print(f"  seed {seed}: OOS n={pm['n']:4d}d  Sharpe {pm['sharpe']:+.3f} "
              f"(d {pm['sharpe'] - bb['sharpe']:+.3f})  maxDD {pm['maxdd']:7.2f}% "
              f"(d {pm['maxdd'] - bb['maxdd']:+.2f}pt)  exposure {e_d.mean():.3f}"
              f" +-{e_d.std():.3f} [{e_d.quantile(0.05):.2f},{e_d.quantile(0.95):.2f}]")  # fmt: skip
    report["model"] = model_rows
    d_sh = [v["d_sharpe"] for v in model_rows.values()]
    d_dd = [v["d_maxdd"] for v in model_rows.values()]
    print(f"\n  seed spread: dSharpe [{min(d_sh):+.3f}, {max(d_sh):+.3f}]  "
          f"dMaxDD [{min(d_dd):+.2f}, {max(d_dd):+.2f}]pt")  # fmt: skip

    print("\n" + "=" * 96, "\nSTAGE 5 — the declared gate: tail, not Sharpe\n", "=" * 96, sep="")
    print("  null = a circular shift of THIS overlay's own realized exposure path: same mean")
    print("  exposure, same turnover, same persistence, timing destroyed. So 'held less on")
    print("  average' scores as zero and only alignment counts.\n")
    from quant.experiment.gates import tail_gain_gate

    gate_rows = {}
    for seed, (r_d, b_d, e_d) in exposures.items():
        g = tail_gain_gate(r_d, b_d, e_d, n_trials=N_TRIALS_DECLARED, seed=seed)
        gate_rows[seed] = {"severity": g.severity.value, **dict(g.detail)}
        print(f"  seed {seed}: {g.severity.value.upper():4s}  {g.message}")
    report["tail_gate"] = gate_rows

    med_model_dd = float(np.median([v["d_maxdd"] for v in model_rows.values()]))
    rule_dd = report["control_rule"]["d_maxdd"]
    k3 = bool(med_model_dd > rule_dd)
    print(f"\n  K3 (must beat the zero-parameter rule): model median dMaxDD {med_model_dd:+.2f}pt "
          f"vs rule {rule_dd:+.2f}pt -> {'PASS' if k3 else 'FAIL'}")  # fmt: skip
    n_pass = sum(1 for v in gate_rows.values() if v["severity"] == "ok")
    k2 = bool(n_pass >= 3)
    print(f"  K2 (tail gate): {n_pass}/{len(gate_rows)} seeds pass -> {'PASS' if k2 else 'FAIL'}")
    outcome = "CONFIRMED-research" if (k2 and k3) else "REJECT"
    report["verdict"] = {"K1": True, "K2": k2, "K3": k3, "outcome": outcome,
                         "n_seeds_gate_pass": n_pass}  # fmt: skip
    print(f"\n  VERDICT: {outcome}")

    print(
        "\n" + "=" * 96,
        "\nSTAGE 6 — ledger: the verdict has to be findable later\n",
        "=" * 96,
        sep="",
    )
    # run_experiment derives P&L from close-to-close price changes and has no seam for a
    # holding-period accrual, so it cannot price a carry-bearing position directly (the same
    # gap qs-jmcq flags on the financing side). The fix is not to fudge the number: build a
    # per-currency TOTAL-RETURN index whose price change IS the excess return, and hand the
    # harness that. Then "close-to-close" and "spot + carry" are the same object by construction.
    daily_ret = spot.pct_change(fill_method=None)
    accrual = panel["carry"].reindex(daily_ret.index, method="ffill") / 100.0 / 252.0
    tr = (1.0 + (daily_ret + accrual).fillna(0.0)).cumprod()
    tr = tr.loc[base_d.index[0] :]
    w_daily = w_best.reindex(tr.index, method="ffill").fillna(0.0)

    def carry_signal(_b: dict[str, pd.DataFrame]) -> pd.DataFrame:
        return w_daily.reindex(_b["close"].index).fillna(0.0)

    res = run_experiment(
        carry_signal,
        {"close": tr},
        family="fx_carry",  # inherits this family's accumulated trial count, by design
        stack="alpha",
        market="fx.spot",
        lookback=21,
        holding=21,
        n_trials=N_TRIALS_DECLARED,
        fee_bps=float(spreads.mean()),
        ledger_root=LedgerRoot.canonical(),
        exp_id=f"fxcarry_{best_name}_tr",
    )
    report["ledger"] = {"verdict": res.verdict, "sharpe": float(res.sharpe),
                        "gates": {g.name: g.severity.value for g in res.gates}}  # fmt: skip
    print(f"  run_experiment on the total-return index: {res.verdict} sharpe {res.sharpe:+.3f}")
    print("  " + json.dumps(report["ledger"]["gates"]))

    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(report, indent=1, default=float))
    print(f"\nwrote {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
