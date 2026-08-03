"""Does the crisis state generalise? Same frozen rule, 30+ markets, pooled events.

    uv run python research/crisis/crisis_e2e.py

The US deep-dive (``us_century_e2e.py``) answers "does it work here". This
answers the harder question the whole design was built around: **does the same
rule, with no per-market tuning of any kind, hold in markets it was never looked
at in?**

Nothing is fitted. Every constant lives in ``quant.alpha.crisis`` and was fixed
before any market was scored, so each market is a clean out-of-sample test rather
than a fold of a split — which matters because a time-split on a single market
would put at most two crises in the test half, and the previous campaign's
post-mortem showed that is exactly how 2008 ended up never being scored.

Only the **price-path axes** are used here. The exogenous axes (survey consensus,
margin debt, IPO counts, CAPE) exist for the US alone, and a composite whose
membership silently changes by market is not one factor being tested thirty
times — it is thirty different factors being tested once each.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))

from axes import lake_root, warm_start

from quant.alpha.crisis import (
    CrisisComponents,
    acceleration_state,
    complacency_state,
    crisis_state,
    drawdown_maturity_state,
    fragility_state,
    latched_state,
    oversold_state,
)
from quant.alpha.crisis.composite import cash_ratio
from quant.alpha.crisis.exposure import ma200_exposure, per_event_drawdown, vol_target_exposure
from quant.alpha.crisis.forensics import find_events, lead_times, pain_lift

OUT_DIR = Path(__file__).resolve().parent
MIN_OBS = 2500  # ~10 years: below this the expanding warmup leaves nothing to score


def price_axes(close: pd.Series) -> CrisisComponents:
    return CrisisComponents(
        top={
            "complacency": complacency_state(close),
            "acceleration": acceleration_state(close),
            "fragility": fragility_state(close),
        },
        bottom={
            "oversold": oversold_state(close),
            "dd_maturity": drawdown_maturity_state(close),
        },
    )


def load_markets(directory: Path) -> dict[str, pd.Series]:
    markets: dict[str, pd.Series] = {}
    for path in sorted(directory.glob("*.parquet")):
        if path.name.startswith("_"):
            continue
        frame = pd.read_parquet(path)
        if not {"date", "close"} <= set(frame.columns):
            continue
        series = (
            frame.assign(date=pd.to_datetime(frame["date"]))
            .set_index("date")["close"]
            .astype("float64")
            .dropna()
            .sort_index()
        )
        series = series[~series.index.duplicated(keep="last")]
        if len(series) >= MIN_OBS:
            markets[path.stem] = series
    return markets


def evaluate(name: str, close: pd.Series) -> tuple[dict[str, object], pd.DataFrame]:
    components = price_axes(close)
    start = warm_start(components, close.index)
    scored = close.loc[start:]
    if len(scored) < 1000:
        raise ValueError("scoring window too short")
    returns = scored.pct_change(fill_method=None)
    events = find_events(scored, name, min_depth=0.20)
    latched = latched_state(components, scored.index)
    memoryless = crisis_state(components, scored.index)

    policies = {
        "ma200": ma200_exposure(scored),
        "vol_target": vol_target_exposure(scored),
        "latched": 1.0 - cash_ratio(latched, cap=0.6),
        "ma200_x_latched": ma200_exposure(scored) * (1.0 - cash_ratio(latched, cap=0.6)),
    }
    per_event = per_event_drawdown(scored, policies, events)
    per_event.insert(0, "market", name)

    _, lift_loss = pain_lift(latched, returns, basis="loss")
    leads = lead_times(latched, events)
    summary = {
        "market": name,
        "window": [str(scored.index[0].date()), str(scored.index[-1].date())],
        "n_obs": len(scored),
        "n_events": len(events),
        "lift_loss_latched": lift_loss,
        "median_lead_days": float(leads["lead_days"].median()) if len(leads) else None,
        "pct_before_peak": float(leads["fired_before_peak"].mean()) if len(leads) else None,
        "on_rate_latched": float((latched.dropna() > 0).mean()),
        "on_rate_memoryless": float((memoryless.dropna() > 0).mean()),
    }
    return summary, per_event


def main() -> None:
    root = lake_root()
    markets = load_markets(root / "indices")
    if not markets:
        raise SystemExit(f"no index panels under {root / 'indices'}")

    summaries, frames, skipped = [], [], []
    for name, close in markets.items():
        try:
            summary, per_event = evaluate(name, close)
        except Exception as exc:
            skipped.append((name, str(exc)))
            continue
        summaries.append(summary)
        frames.append(per_event)

    pooled = pd.concat(frames, ignore_index=True)
    summary_frame = pd.DataFrame(summaries)

    print(f"markets scored: {len(summaries)}   skipped: {len(skipped)}")
    for name, why in skipped:
        print(f"  skipped {name}: {why}")
    print(f"pooled >=20% drawdown events: {len(pooled)}\n")

    print("--- per market ---")
    print(
        summary_frame[
            [
                "market",
                "n_events",
                "lift_loss_latched",
                "median_lead_days",
                "pct_before_peak",
                "on_rate_latched",
            ]
        ].to_string(index=False, float_format=lambda v: f"{v:.2f}")
    )

    print("\n--- pooled per-event drawdown (mean over every crisis in every market) ---")
    cols = ["depth", "ma200", "vol_target", "latched", "ma200_x_latched"]
    print(pooled[cols].mean().to_string(float_format=lambda v: f"{v:.2%}"))

    print("\n--- the decisive comparison: does the state add anything to ma200? ---")
    delta = pooled["ma200_x_latched"] - pooled["ma200"]
    better, worse = int((delta > 1e-9).sum()), int((delta < -1e-9).sum())
    print(f"  mean incremental drawdown reduction: {delta.mean():+.2%}")
    print(f"  better in {better}/{len(delta)} events, worse in {worse}")
    if delta.std() > 0:
        from scipy import stats

        t_p = float(stats.ttest_1samp(delta, 0.0).pvalue)
        w_p = float(stats.wilcoxon(delta).pvalue)
        print(f"  paired t p={t_p:.4f}   wilcoxon p={w_p:.4f}")
    else:
        t_p = w_p = float("nan")

    print("\n--- sign consistency across markets (the generality question) ---")
    by_market = pooled.groupby("market").apply(
        lambda g: (g["ma200_x_latched"] - g["ma200"]).mean(), include_groups=False
    )
    helped = int((by_market > 1e-9).sum())
    hurt = int((by_market < -1e-9).sum())
    print(
        f"  helped in {helped} markets, hurt in {hurt}, neutral in {len(by_market) - helped - hurt}"
    )
    standalone = pooled.groupby("market").apply(
        lambda g: (g["latched"] - g["ma200"]).mean(), include_groups=False
    )
    print(f"  standalone latched beat ma200 in {int((standalone > 0).sum())} markets")

    payload = {
        "n_markets": len(summaries),
        "n_events": len(pooled),
        "skipped": skipped,
        "markets": summaries,
        "pooled_means": {c: float(pooled[c].mean()) for c in cols},
        "incremental": {
            "mean": float(delta.mean()),
            "better": better,
            "worse": worse,
            "t_p": t_p,
            "wilcoxon_p": w_p,
        },
        "by_market_incremental": {k: float(v) for k, v in by_market.items()},
        "per_event": pooled.replace({np.nan: None}).to_dict(orient="records"),
    }
    out = OUT_DIR / "crisis_crossmarket_results.json"
    out.write_text(json.dumps(payload, indent=1, default=str))
    print(f"\nwrote {out}")


if __name__ == "__main__":
    main()
