"""F1-F5 risk-layer report collector — full-market universes, one JSON per run.

The web artifact "F1→F5 风险层解剖" was first built on the committed 90-name US
baseline (the only universe reachable offline from a cloud sandbox). This script is
the full-market version: run it WHERE THE DATA LIVES (fornax for CN jqdata), and it
emits one JSON with every number the report needs — factor correlations, daily
cross-sectional R² under progressively richer exposure sets, raw-vs-neutralized PnL
attribution, deployability, the F5 transient probe, and the P7 predicted-vs-realized
calibration. The JSON lands in ``research/f1f5_report/`` (research data zone — 可直推
main), and the artifact is regenerated from it.

    uv run python research/f1f5_full_market_report.py --market us.stock            # offline smoke
    uv run python research/f1f5_full_market_report.py --market cn.stock --universe hs300+zz500
    uv run python research/f1f5_full_market_report.py --market cn.stock --universe zz1000 --skip-calibration

CN adds what the US baseline cannot: a REAL size exposure (ln market_cap from jqdata
valuation, PIT-masked) and a liquidity analog (turnover_ratio), so the R² ladder
quantifies exactly what each missing factor buys on thousands of names:
5-style → +market intercept → +size.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from quant.alpha.features import cs_zscore
from quant.experiment.capacity import decay_gate, deployability_metrics
from quant.model.ensemble import signal_returns
from quant.risk import (
    FactorModel,
    attribute_pnl,
    factor_neutralize,
    propose_transient_factor,
    style_exposures,
)
from quant.risk.calibration import calibration_summary, predicted_vs_realized

# Calendar-true style windows (mirrors the config/markets risk: block direction:
# CN trades ~243 days/yr so "12-1" is 243/20; US 252/21).
_WINDOWS: dict[str, dict[str, int]] = {
    "us.stock": {
        "mom_lookback": 252,
        "mom_gap": 21,
        "reversal_window": 21,
        "vol_window": 60,
        "beta_window": 252,
        "liquidity_window": 60,
    },
    "cn.stock": {
        "mom_lookback": 243,
        "mom_gap": 20,
        "reversal_window": 20,
        "vol_window": 60,
        "beta_window": 243,
        "liquidity_window": 60,
    },
}


def _panels(
    market: str, universe: str
) -> tuple[pd.DataFrame, pd.DataFrame | None, dict[str, pd.DataFrame]]:
    """(close, volume, extra_exposures) for the market/universe. Extra = size/liquidity analogs."""
    if market == "us.stock":
        from quant.data.baseline import load_us_stock_panels

        p = load_us_stock_panels()
        return p["close"], p.get("volume"), {}
    if market == "cn.stock":
        from quant.data.cn_ashare import cn_panel

        panel = cn_panel(universe)
        extra: dict[str, pd.DataFrame] = {}
        mcap = panel.valuation("market_cap")
        if mcap.notna().to_numpy().any():
            extra["size"] = cs_zscore(np.log(mcap.where(mcap > 0)))
        turnover = panel.valuation("turnover_ratio")
        if turnover.notna().to_numpy().any():
            extra["liquidity"] = cs_zscore(np.log(turnover.where(turnover > 0)).rolling(60).mean())
        return panel.close, None, extra
    raise SystemExit(f"unsupported market {market!r} (us.stock / cn.stock)")


def _momentum_book(close: pd.DataFrame, market: str, w: dict[str, int]) -> pd.DataFrame:
    """12-1 momentum book: US dollar-neutral L/S; CN long-only (no single-stock short)."""
    mom = close.shift(w["mom_gap"]) / close.shift(w["mom_lookback"]) - 1.0
    k = (mom.notna().sum(axis=1) * 0.2).round().clip(lower=1)
    hi = mom.rank(axis=1, ascending=False).le(k, axis=0).astype(float)
    if market == "cn.stock":
        book = hi
    else:
        lo = mom.rank(axis=1, ascending=True).le(k, axis=0).astype(float)
        book = (hi - lo) / 2.0
    return book.div(book.abs().sum(axis=1).replace(0, np.nan), axis=0).fillna(0.0)


def _daily_r2(returns: pd.DataFrame, exposures: dict[str, pd.DataFrame]) -> pd.Series:
    fnames = list(exposures)
    aligned = [exposures[f].reindex(index=returns.index, columns=returns.columns) for f in fnames]
    cube = np.stack([a.to_numpy(dtype=float) for a in aligned], axis=-1)
    r = returns.to_numpy(dtype=float)
    out: list[float] = []
    for t in range(len(returns.index)):
        rt, bt = r[t], cube[t]
        valid = np.isfinite(rt) & np.isfinite(bt).all(axis=1)
        if int(valid.sum()) < len(fnames) + 2:
            out.append(np.nan)
            continue
        bv, rv = bt[valid], rt[valid]
        f, *_ = np.linalg.lstsq(bv, rv, rcond=None)
        resid = rv - bv @ f
        ss_tot = float(((rv - rv.mean()) ** 2).sum())
        out.append(1 - float((resid**2).sum()) / ss_tot if ss_tot > 0 else np.nan)
    return pd.Series(out, index=returns.index)


def _ds(s: pd.Series, n: int = 400) -> dict[str, list[Any]]:
    s = s.dropna()
    step = max(1, len(s) // n)
    s = s.iloc[::step]
    return {
        "dates": [d.strftime("%Y-%m-%d") for d in s.index],
        "values": [round(float(v), 6) for v in s.values],
    }


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--market", required=True, choices=list(_WINDOWS))
    ap.add_argument("--universe", default=None, help="cn: hs300+zz500 / zz1000; us: baseline")
    ap.add_argument(
        "--skip-calibration", action="store_true", help="P7 is the slow part (~min on wide panels)"
    )
    ap.add_argument("--out", default="research/f1f5_report")
    args = ap.parse_args()
    universe = args.universe or ("baseline" if args.market == "us.stock" else "hs300+zz500")
    w = _WINDOWS[args.market]

    close, volume, extra = _panels(args.market, universe)
    returns = close.pct_change(fill_method=None)
    print(
        f"{args.market} / {universe}: {close.shape[1]} names x {close.shape[0]} days "
        f"({close.index[0].date()} -> {close.index[-1].date()}), extra exposures: {list(extra)}"
    )

    style = style_exposures(
        close,
        volume=volume,
        mom_lookback=w["mom_lookback"],
        mom_gap=w["mom_gap"],
        reversal_window=w["reversal_window"],
        vol_window=w["vol_window"],
        beta_window=w["beta_window"],
        liquidity_window=w["liquidity_window"],
    )
    if "liquidity" in extra and "liquidity" not in style:
        style["liquidity"] = extra.pop("liquidity")
    intercept = pd.DataFrame(1.0, index=close.index, columns=close.columns)

    # --- R² ladder: style -> +intercept -> +size (quantify each addition)
    ladder: dict[str, dict[str, pd.DataFrame]] = {"style": dict(style)}
    ladder["style+intercept"] = {**style, "market": intercept}
    if "size" in extra:
        ladder["style+intercept+size"] = {**ladder["style+intercept"], "size": extra["size"]}
    r2: dict[str, pd.Series] = {name: _daily_r2(returns, exp) for name, exp in ladder.items()}
    mkt_move = returns.mean(axis=1).abs()
    broad = mkt_move >= mkt_move.quantile(0.9)

    # --- full exposure set for the model itself
    full = ladder[list(ladder)[-1]]
    fm = FactorModel.fit(returns, full)
    corr_cov = fm.factor_cov
    d = np.sqrt(np.diag(corr_cov.to_numpy()))
    corr = pd.DataFrame(
        corr_cov.to_numpy() / np.outer(d, d), index=corr_cov.index, columns=corr_cov.columns
    )

    # --- F3 attribution: raw vs neutralized momentum book
    book = _momentum_book(close, args.market, w)
    neutral = factor_neutralize(full)(book, {"close": close})
    attr_raw = attribute_pnl(book, returns, fm)
    attr_neu = attribute_pnl(neutral, returns, fm)

    # --- F4 / F5
    bundle: dict[str, pd.DataFrame] = {"close": close}
    if volume is not None:
        bundle["volume"] = volume
    dep = deployability_metrics(neutral, bundle)
    book_ret = signal_returns({"b": neutral}, returns)["b"]
    tf = propose_transient_factor(returns, fm, name="regime")

    data: dict[str, Any] = {
        "meta": {
            "market": args.market,
            "universe": universe,
            "book": "long-only top-quintile momentum"
            if args.market == "cn.stock"
            else "dollar-neutral 12-1 momentum L/S",
            "n_names": int(close.shape[1]),
            "start": str(close.index[0].date()),
            "end": str(close.index[-1].date()),
            "factors": list(full),
            "windows": w,
        },
        "factor_corr": {
            "labels": list(corr.columns),
            "matrix": [[round(float(v), 3) for v in row] for row in corr.to_numpy()],
        },
        "r2": {
            **{f"median_{k}": round(float(v.median()) * 100, 2) for k, v in r2.items()},
            **{f"broad_{k}": round(float(v[broad].median()) * 100, 2) for k, v in r2.items()},
            **{f"series_{k}": _ds(v.rolling(63).median()) for k, v in r2.items()},
        },
        "attr_raw": {
            k: _ds(getattr(attr_raw, k).cumsum()) for k in ("total", "factor", "specific")
        },
        "attr_neutral": {
            k: _ds(getattr(attr_neu, k).cumsum()) for k in ("total", "factor", "specific")
        },
        "summary_raw": {
            k: round(float(v), 4) for k, v in attr_raw.summary().items() if k != "by_factor"
        },
        "summary_neutral": {
            k: round(float(v), 4) for k, v in attr_neu.summary().items() if k != "by_factor"
        },
        "by_factor_raw": {
            k: round(float(v), 4) for k, v in attr_raw.summary()["by_factor"].items()
        },
        "deployability": {
            k: (round(float(v), 4) if isinstance(v, (int, float, np.floating)) else str(v))
            for k, v in dep.items()
        },
        "decay_gate": decay_gate(book_ret).severity.value,
        "transient": None
        if tf is None
        else {
            "name": tf.name,
            "oos_explained": round(float(tf.oos_explained), 4),
            "baseline": round(float(tf.baseline), 4),
        },
    }

    if not args.skip_calibration:
        cal = predicted_vs_realized(returns, full, neutral, window=21)
        data["calibration"] = {
            "summary": {
                k: (round(float(v), 4) if isinstance(v, (int, float, np.floating)) else v)
                for k, v in calibration_summary(cal).items()
            },
            "predicted": _ds(cal["predicted_vol"] * np.sqrt(252) * 100),
            "realized": _ds(cal["realized_vol"] * np.sqrt(252) * 100),
            "ratio": _ds(cal["ratio"]),
        }

    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / f"{args.market.replace('.', '_')}_{universe.replace('+', '_')}.json"
    out.write_text(json.dumps(data))
    print(f"wrote {out} ({out.stat().st_size:,} bytes)")
    print("r2 medians:", {k: v for k, v in data["r2"].items() if k.startswith("median")})
    print(
        "attribution factor_share raw:",
        data["summary_raw"].get("factor_share"),
        "| neutral:",
        data["summary_neutral"].get("factor_share"),
    )
    if "calibration" in data:
        print("calibration:", data["calibration"]["summary"])
    print("transient:", data["transient"], "| decay:", data["decay_gate"])


if __name__ == "__main__":
    main()
