"""2026 新 alpha 全市场扫描 — 网络搜集的 50+ 公开新因子, 统一 book、全门禁、幂等。

候选来自专职 scout agent 搜集的 2025-2026 公开发表因子(research/alpha2026_candidates.json,
逐条带来源 URL), 每条是一个日频 OHLCV 面板公式。执行链:

    formula (quant.alpha.formulaic 编译, AST 安全闸 + 负 shift 前视拒绝)
      -> panel_signal 统一月度分位 book (US/FX/CC 美元中性 L/S; CN long-only, 无做空)
      -> run_experiment 标准门禁 (market= 传入: 成本三档、交易日历、cn.stock T+1/涨跌停,
         n_trials = 整场战役计划尝试数 — DSR 为整个搜索付费, 不只为幸存者)
      -> ledger 落账

幂等: exp_id = a26_<alpha>_<market> — 已在 ledger 的组合直接跳过, 重跑只补新增;
数据不足 (lake 尚未归档该市场 / 面板太窄) 的组合记 SKIP 并留待下轮, 不写 ledger。

数据: US/FX/CC 走 fornax EODHD 数据湖 (quant.data.lake, adjusted 基准, US 含退市票 +
sp500 PIT 成员掩码 = 生存者无偏); CN 走 jqdata (cn_ohlcv_panels, pre_close 复权/PIT)。

    # fornax (QUANT_LAKE_ROOT 已指向 ~/workspace/zc/data_lake):
    python research/alpha2026_sweep.py --markets cn,us,fx,crypto
    python research/alpha2026_sweep.py --markets crypto --limit 3   # smoke
"""

from __future__ import annotations

import argparse
import json
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd

from quant.alpha.formulaic import FormulaError, compile_formula
from quant.data.cn_ashare import cn_ohlcv_panels
from quant.data.lake import lake_ohlcv_panels
from quant.data.panel import us_ohlcv_panels
from quant.experiment.harness import run_experiment
from quant.experiment.ledger import load_ledger
from quant.experiment.vault_gate import panel_signal

# US verdict is only trustworthy once the lake holds enough of the PIT universe;
# below this, the sweep waits (SKIP) rather than lock a verdict on a stub universe.
US_MIN_MEMBERS = 400

ROOT = Path(__file__).resolve().parent.parent
CANDIDATES = ROOT / "research" / "alpha2026_candidates.json"
LEDGER = ROOT / "research" / "ledger"

FX_MAJORS = ["EURUSD", "GBPUSD", "USDJPY", "AUDUSD", "USDCAD", "USDCHF", "NZDUSD", "EURGBP"]
CC_TOP = ["BTC-USD", "ETH-USD", "SOL-USD", "BNB-USD", "XRP-USD", "ADA-USD", "DOGE-USD", "LTC-USD"]

# market key -> (run_experiment market=, panel builder, book style)
MARKETS = ("us", "cn", "fx", "crypto")
_APPLIES = {  # candidate "markets" tags -> our market keys
    "equity": {"us", "cn"},
    "fx": {"fx"},
    "crypto": {"crypto"},
    "index": set(),  # no tradable index panel yet
    "any": {"us", "cn", "fx", "crypto"},
}


def ts_signal_fn(factor: pd.DataFrame, *, long_only: bool):
    """time_series 类候选的 book: 月度采样原始信号、gross 归一(横截面分位对
    broadcast/逐资产信号会退化成平局)。long_only=True(CN)裁掉负权重。"""

    def signal(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
        import numpy as np

        close = bundle["close"]
        s = factor.reindex(index=close.index, columns=close.columns).where(close.notna())
        if long_only:
            s = s.clip(lower=0)
        idx = s.index
        assert isinstance(idx, pd.DatetimeIndex)
        month_start = pd.Series(~idx.to_period("M").duplicated(), index=idx)
        w = s.where(month_start, np.nan).ffill()
        gross = w.abs().sum(axis=1)
        return w.div(gross.where(gross > 0), axis=0).fillna(0.0)

    return signal


def _rename(panels: dict[str, pd.DataFrame]) -> dict[str, pd.DataFrame]:
    out = dict(panels)
    if "open" in out:
        out["open_"] = out.pop("open")
    return out


def build_panels(market: str, start: str) -> dict[str, pd.DataFrame]:
    since = datetime.fromisoformat(start).replace(tzinfo=UTC)
    if market == "cn":
        return _rename(cn_ohlcv_panels("hs300+zz500", start=since))
    if market == "us":
        # L2: lake (L1 adjusted) + SP500 PIT mask + clean, one shared universe.
        # Guard on member coverage so a half-archived lake can't lock a stub verdict.
        panels = us_ohlcv_panels(since, datetime.now(tz=UTC))
        if panels["close"].shape[1] < US_MIN_MEMBERS:
            return {"close": pd.DataFrame()}  # 成员未落齐 -> SKIP,下轮补
        return _rename(panels)
    if market == "fx":  # fixed baskets: no membership/survivorship, lake L1 direct
        return _rename(lake_ohlcv_panels("FOREX", FX_MAJORS, start=since))
    if market == "crypto":
        return _rename(lake_ohlcv_panels("CC", CC_TOP, start=since))
    raise SystemExit(f"unknown market {market}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--candidates", type=Path, default=CANDIDATES)
    ap.add_argument("--markets", default="cn,us,fx,crypto")
    ap.add_argument("--ledger-root", type=Path, default=LEDGER)
    ap.add_argument("--start", default="2010-01-01")
    ap.add_argument("--limit", type=int, default=None, help="cap candidates (smoke)")
    args = ap.parse_args()

    cands = json.loads(args.candidates.read_text())[: args.limit]
    markets = [m.strip() for m in args.markets.split(",")]
    plan = [
        (c, m)
        for c in cands
        for m in markets
        if m in set().union(*(_APPLIES.get(t, set()) for t in c.get("markets", ["any"])))
    ]
    n_trials = len(plan)  # DSR 为整场计划中的每次尝试付费
    try:
        done = set(load_ledger(args.ledger_root).get("exp_id", []))
    except Exception:
        done = set()
    print(f"campaign: {len(cands)} candidates x {markets} -> {n_trials} trials; {len(done)} 已入账")

    panels_cache: dict[str, dict[str, pd.DataFrame]] = {}
    for cand, market in plan:
        exp_id = f"a26_{cand['id']}_{market}"
        if exp_id in done:
            continue
        if market not in panels_cache:
            print(f"== building {market} panels ==", flush=True)
            try:
                panels_cache[market] = build_panels(market, args.start)
            except Exception as exc:
                print(f"MARKET {market} unavailable: {type(exc).__name__}: {exc}")
                panels_cache[market] = None
        panels = panels_cache[market]
        if panels is None:
            continue
        close = panels["close"]
        if close.dropna(how="all").shape[0] < 500 or close.shape[1] < 5:
            print(f"SKIP {exp_id}: insufficient data ({close.shape}) — 数据未归档全,下轮再补")
            continue
        try:
            factor = compile_formula(cand["formula_py"])(panels)
        except FormulaError as exc:
            print(f"SKIP {exp_id}: formula refused — {exc}")
            continue
        except Exception as exc:
            print(f"SKIP {exp_id}: formula error — {type(exc).__name__}: {exc}")
            continue
        long_short = market != "cn"  # A 股无单票做空
        if cand.get("kind") == "time_series":
            signal_fn = ts_signal_fn(factor, long_only=not long_short)
        else:
            signal_fn = panel_signal(factor, frac=0.2, long_short=long_short)
        run_market = {"us": "us.stock", "cn": "cn.stock", "fx": "fx.spot", "crypto": "crypto.spot"}[
            market
        ]
        try:
            res = run_experiment(
                signal_fn,
                {"close": close},
                family=f"a26_{cand['id']}",
                lookback=int(cand.get("horizon_days", 21)),
                holding=int(cand.get("horizon_days", 21)),
                n_trials=n_trials,
                ledger_root=args.ledger_root,
                market=run_market,
                exp_id=exp_id,
                use_ledger_trials=False,
            )
        except Exception as exc:
            print(f"FAIL {exp_id}: {type(exc).__name__}: {exc}")
            continue
        print(f"{res.verdict:6s} {exp_id:44s} sharpe={res.sharpe:+.2f}", flush=True)
        done.add(exp_id)
    print("sweep pass complete —— 重跑即补漏(幂等)")


if __name__ == "__main__":
    main()
