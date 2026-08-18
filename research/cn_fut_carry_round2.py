"""CN 商品期货 carry 二轮(fornax)—— 票 qs-cj7,三条预注册路径,禁参数扫描。

一轮(research/cn_fut_strats.py,ledger cnfutcarry05/10):三分位 L/S 毛 Sharpe 0.99@5bps,
DSR 0.92<0.95 REJECT(试验数累计惩罚)。本轮只跑票面预注册的三条路径,全部参数沿用一轮
约定(5 日平滑 / 三分位 L/S 美元中性 gross=1 / 21 日月频 / fee 5bps 单边),零新增自由度:

① hist:9999/8888 指数起点从 2016 前推到 2005(换真实样本量)。universe 锁定一轮的
   品种集合(cn_futures_panel() 默认窗口的列),历史用镜像 loader 全量读取(不套用
   loader 里随窗口长度缩放的 30% thresh,否则会把 2020 后上市品种踢出、改变一轮 universe)。
② slope:carry 定义换「OI 加权远月 vs 主力」年化期限结构斜率(逐合约 daily 数据:
   主力 = 当日 OI 最大合约;远月 = 到期晚于主力且 OI>0 的全部合约;斜率 =
   sum(OI_i*[(P_i/P_dom - 1)*12/dM_i])/sum(OI_i),>0=contango)。窗口沿用一轮(2016→),
   隔离"定义变化"这一个变量。
③ tranche:一轮信号月内重叠 tranche 化(research.portfolio_lab.timing_luck.tranche_weights,
   K=4,offsets=(0,5,10,15)),窗口沿用一轮。timing-luck 消解不消耗额外选择自由度。

纪律:
- family 沿用 ledger 既有名 **cn_fut_carry**(试验数累计挂在 family 上;换名=洗试验数)。
  按序跑 ①②③,effective trials 诚实递增(prior=4 → 5/6/7)。
- 闸:run_experiment 完整 gated 路径(purged-CV/DSR/PBO),periods_per_year=243。
- 2x 成本(10bps)是诊断,走 engine 直算不进 ledger(一轮把 10bps 记成一条 ledger 行
  消耗了预算;本轮成本压力不是新的选择事件,不再重复计费)。
- audit_universe 先行,收据进 results JSON;每路径报全 5 fold + 最差 fold。

跑法(fornax):PYTHONPATH=src ~/miniconda3/envs/zc/bin/python research/cn_fut_carry_round2.py
"""

from __future__ import annotations

import glob
import json
import os
import re
import sys
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from quant.backtest.engine import VectorEngine
from quant.data.crossasset import DS, _truncate_at_discontinuity, cn_futures_panel
from quant.data.quality import Severity, audit_universe
from quant.experiment.harness import run_experiment
from quant.experiment.ledger import LedgerRoot
from quant.experiment.splits import purged_embargo_split

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))  # make `research.portfolio_lab` importable when run as a script

from research.portfolio_lab.timing_luck import tranche_weights  # noqa: E402

LEDGER = LedgerRoot.canonical()
OUT_JSON = Path("research/cn_fut_round2_results.json")
VIZ_JSON = Path("research/cn_fut_round2_viz.json")

FEE_BASE = 5.0  # 一轮约定:流动品种佣金+点差保守值(单边 bps)
FEE_2X = 10.0
PPY = 243
N_FOLDS = 5
HOLDING = 21
SMOOTH = 5
TRANCHE_OFFSETS = (0, 5, 10, 15)
HIST_SINCE = "2005-01-04"


# ---------- 一轮的组合构造(逐行沿用 research/cn_fut_strats.py) ----------
def _monthly(w: pd.DataFrame) -> pd.DataFrame:
    out = w.iloc[::21].reindex(w.index).ffill()
    return out.fillna(0.0)


def _ls_thirds(score: pd.DataFrame) -> pd.DataFrame:
    r = score.rank(axis=1, pct=True)
    w = (r >= 2 / 3).astype(float) - (r <= 1 / 3).astype(float)
    gross = w.abs().sum(axis=1)
    return w.div(gross.where(gross > 0), axis=0).fillna(0.0)


def sig_carry(b: dict[str, pd.DataFrame]) -> pd.DataFrame:
    return _monthly(_ls_thirds(-b["carry"].rolling(SMOOTH).mean()))


def sig_slope(b: dict[str, pd.DataFrame]) -> pd.DataFrame:
    return _monthly(_ls_thirds(-b["slope"].rolling(SMOOTH).mean()))


def sig_tranche(b: dict[str, pd.DataFrame]) -> pd.DataFrame:
    return tranche_weights(_ls_thirds(-b["carry"].rolling(SMOOTH).mean()), offsets=TRANCHE_OFFSETS)


# ---------- 路径① 数据:锁定一轮 universe、历史前推到 2005 ----------
def _exchange_map() -> dict[str, str]:
    """prod -> 交易所后缀(从 continuous 文件名恢复,如 RB8888.XSGE.parquet -> XSGE)。"""
    out = {}
    for f in sorted(glob.glob(f"{DS}/cn_futures/continuous/*8888*.parquet")):
        base = os.path.basename(f)
        prod = base.split("8888")[0]
        out[prod] = base.split(".")[1]
    return out


def _ohlc_bad_rows(d: pd.DataFrame) -> pd.Series:
    """镜像 quality._check_ohlc 的行级违例掩码(vendor 坏 tick,置 NaN 处置而非整品种踢除)。"""
    o, h, low, c = d["open"], d["high"], d["low"], d["close"]
    nonpos = (d[["open", "high", "low", "close"]] <= 0).any(axis=1)
    return nonpos | (h < low) | (h < o) | (h < c) | (low > o) | (low > c)


def full_history_bundle(
    universe: list[str],
) -> tuple[dict[str, pd.DataFrame], dict[str, pd.DataFrame], dict[str, int]]:
    """镜像 cn_futures_panel 的读取,但列固定为一轮 universe、起点 2005。

    OHLC 行级违例(jqdata 连续合约的零星坏 tick,如 close 越出 [low,high])按坏行掩码
    处置:该行五列置 NaN、不进面板也不进 audit 帧;违例计数返回作收据。第一次执行曾把
    audit 跑在原始帧上、按品种级 FAIL 整批踢除 25/55 个品种——那改变了预注册宇宙,已修复。
    """
    fronts, vols, ois, idxs, ohlcv = {}, {}, {}, {}, {}
    masked: dict[str, int] = {}
    exch = _exchange_map()
    for prod in universe:
        f8 = f"{DS}/cn_futures/continuous/{prod}8888.{exch[prod]}.parquet"
        d = pd.read_parquet(f8)
        d["date"] = pd.to_datetime(d["date"], utc=True)
        d = d.set_index("date").sort_index()
        bad = _ohlc_bad_rows(d)
        if int(bad.sum()):
            masked[prod] = int(bad.sum())
            d = d[~bad]
        fronts[prod], vols[prod], ois[prod] = d["close"], d["volume"], d["open_interest"]
        ohlcv[prod] = d.reset_index().rename(columns={"date": "ts"})[
            ["ts", "open", "high", "low", "close", "volume"]
        ]
        f9 = f"{DS}/cn_futures/continuous/{prod}9999.{exch[prod]}.parquet"
        d9 = pd.read_parquet(f9, columns=["date", "close"])
        d9["date"] = pd.to_datetime(d9["date"], utc=True)
        idxs[prod] = d9.set_index("date")["close"].sort_index()
    close = pd.DataFrame(fronts).sort_index()
    close = close.loc[close.index >= HIST_SINCE]
    close = _truncate_at_discontinuity(close)

    def g(src: dict[str, pd.Series]) -> pd.DataFrame:
        return pd.DataFrame(src).reindex(index=close.index, columns=close.columns)

    valid = close.notna()
    bundle = {
        "close": close,
        "volume": g(vols).where(valid),
        "open_interest": g(ois).where(valid),
        "carry": ((g(idxs) - close) / close).where(valid),
    }
    return bundle, ohlcv, masked


# ---------- 路径② 数据:逐合约 OI 加权远月斜率 ----------
def slope_panel(universe: list[str], index: pd.DatetimeIndex) -> pd.DataFrame:
    exch = _exchange_map()
    cols = {}
    skipped = 0
    for prod in universe:
        files = sorted(
            glob.glob(f"{DS}/cn_futures/daily/{prod}[0-9][0-9][0-9][0-9].{exch[prod]}.parquet")
        )
        closes, oi_map, expiry = {}, {}, {}
        for f in files:
            base = os.path.basename(f)
            m = re.match(rf"{prod}(\d{{4}})\.", base)
            if not m:
                skipped += 1
                continue
            yy, mm = int(m.group(1)[:2]), int(m.group(1)[2:])
            if not 1 <= mm <= 12:
                skipped += 1
                continue
            d = pd.read_parquet(f, columns=["date", "close", "open_interest"])
            d["date"] = pd.to_datetime(d["date"], utc=True)
            d = d.set_index("date").sort_index()
            code = m.group(0)
            closes[code] = d["close"]
            oi_map[code] = d["open_interest"]
            expiry[code] = (2000 + yy) * 12 + (mm - 1)  # 月序号
        if not closes:
            continue
        px = pd.DataFrame(closes).reindex(index)
        oi = pd.DataFrame(oi_map).reindex(index).fillna(0.0)
        exp_m = np.array([expiry[c] for c in px.columns], dtype=float)
        pv, ov = px.to_numpy(dtype=float), oi.to_numpy(dtype=float)
        n_days = len(index)
        has_oi = ov.max(axis=1) > 0
        dom = ov.argmax(axis=1)
        p_dom = pv[np.arange(n_days), dom]
        e_dom = exp_m[dom]
        with np.errstate(invalid="ignore", divide="ignore"):
            dt = exp_m[None, :] - e_dom[:, None]  # 月差
            ok = (
                (dt > 0)
                & (ov > 0)
                & np.isfinite(pv)
                & (pv > 0)
                & np.isfinite(p_dom)[:, None]
                & (p_dom > 0)[:, None]
                & has_oi[:, None]
            )
            ann = (pv / p_dom[:, None] - 1.0) * (12.0 / dt)
            w = np.where(ok, ov, 0.0)
            wsum = w.sum(axis=1)
            s = np.where(
                wsum > 0,
                (w * np.where(ok, ann, 0.0)).sum(axis=1) / np.where(wsum > 0, wsum, 1.0),
                np.nan,
            )
        cols[prod] = pd.Series(s, index=index)
    print(f"slope_panel: {len(cols)} products, {skipped} files skipped")
    return pd.DataFrame(cols)


# ---------- fold 报告 + 2x 成本诊断 ----------
def _sharpe(r: pd.Series) -> float:
    r = r.dropna()
    sd = float(r.std())
    if not len(r) or sd == 0 or np.isnan(sd):
        return 0.0
    return float(r.mean() / sd * np.sqrt(PPY))


def fold_sharpes(oos: pd.Series, close: pd.DataFrame, embargo: int) -> list[dict[str, Any]]:
    out = []
    for i, (_tr, te) in enumerate(
        purged_embargo_split(close.index, n_folds=N_FOLDS, embargo=embargo)
    ):
        r = oos.loc[oos.index.intersection(te)]
        out.append(
            {
                "fold": i,
                "start": str(te.min().date()),
                "end": str(te.max().date()),
                "sharpe": _sharpe(r),
            }
        )
    return out


def run_path(
    name: str,
    exp_id: str,
    sig,
    bundle: dict[str, pd.DataFrame],
    lookback: int,
) -> dict[str, Any]:
    res = run_experiment(
        sig,
        bundle,
        family="cn_fut_carry",
        lookback=lookback,
        holding=HOLDING,
        n_trials=1,
        ledger_root=LEDGER,
        periods_per_year=PPY,
        fee_bps=FEE_BASE,
        exp_id=exp_id,
        stack="alpha",
    )
    oos5 = res.detail["oos_returns"]
    embargo = max(lookback, HOLDING)
    folds5 = fold_sharpes(oos5, bundle["close"], embargo)
    # 2x 成本诊断(不进 ledger)
    oos10, _, _ = VectorEngine().oos_returns(
        sig, bundle, n_folds=N_FOLDS, embargo=embargo, fee=FEE_2X / 1e4
    )
    folds10 = fold_sharpes(oos10, bundle["close"], embargo)
    row = {
        "path": name,
        "exp_id": exp_id,
        "verdict": res.verdict,
        "sharpe_net_5bps": res.sharpe,
        "sharpe_net_10bps": _sharpe(oos10),
        "dsr_prob": float("nan"),
        "max_dd": res.detail["max_dd"],
        "folds_5bps": folds5,
        "folds_10bps": folds10,
        "worst_fold_5bps": min(f["sharpe"] for f in folds5),
        "worst_fold_10bps": min(f["sharpe"] for f in folds10),
        "gates": {g.name: g.severity.value for g in res.gates},
        "n_days": len(bundle["close"]),
        "n_products": int(bundle["close"].shape[1]),
    }
    # dsr_prob 在 detail 里没有,从 gates 里补
    for g in res.gates:
        if g.name == "deflated_sharpe":
            row["dsr_prob"] = float(g.detail.get("prob", float("nan")))
            row["n_trials_effective"] = int(g.detail.get("n_trials", 0))
    viz = {
        "equity_5bps": {str(k.date()): float(v) for k, v in (1 + oos5).cumprod().items()},
        "equity_10bps": {str(k.date()): float(v) for k, v in (1 + oos10).cumprod().items()},
        "folds_5bps": folds5,
        "folds_10bps": folds10,
    }
    print(
        f"== {name} [{exp_id}] -> {res.verdict}  sharpe5={res.sharpe:.3f} "
        f"sharpe10={row['sharpe_net_10bps']:.3f} dsr={row['dsr_prob']:.3f} "
        f"worst_fold={row['worst_fold_5bps']:.3f} eff_trials={row.get('n_trials_effective')}"
    )
    return row, viz


def main() -> None:
    universe = list(cn_futures_panel()["close"].columns)  # 一轮 universe(默认 since=2016)
    print(f"round-1 universe: {len(universe)} products")

    # ---------- audit 先行(坏 tick 行级掩码后的全历史 OHLCV,覆盖三条路径的窗口) ----------
    b05, ohlcv, masked = full_history_bundle(universe)
    print(
        f"path-1 panel: {b05['close'].shape[1]} products x {len(b05['close'])} days "
        f"({b05['close'].index.min().date()} -> {b05['close'].index.max().date()})"
    )
    print(f"OHLC bad-tick rows masked: {sum(masked.values())} rows / {len(masked)} products")
    reports, basket = audit_universe(ohlcv)
    prods = list(ohlcv.keys())  # audit_universe 保序;prod 名无 market 前缀故 r.symbol=None
    n_fail = sum(1 for r in reports if r.worst is Severity.FAIL)
    audit_summary = {
        "n_symbols": len(reports),
        "n_fail": n_fail,
        "n_warn": sum(1 for r in reports if r.worst is Severity.WARN),
        "ohlc_bad_rows_masked": masked,
        "basket_flags": [
            {"name": c.name, "severity": c.severity.value, "msg": c.message} for c in basket
        ],
        "fails": [
            {
                "symbol": prods[i],
                "checks": [c.message for c in r.checks if c.severity is Severity.FAIL],
            }
            for i, r in enumerate(reports)
            if r.worst is Severity.FAIL
        ],
    }
    print(
        f"audit: {audit_summary['n_symbols']} symbols, FAIL={n_fail}, WARN={audit_summary['n_warn']}"
    )
    if n_fail:
        # 掩码后仍 FAIL = 真·品种级坏数据,从三条路径的面板里剔除并留收据
        bad = {f["symbol"] for f in audit_summary["fails"]}
        print("audit FAIL products dropped:", sorted(bad))
        universe = [p for p in universe if p not in bad]
        b05 = {k: v[[c for c in v.columns if c not in bad]] for k, v in b05.items()}

    # 路径②③的窗口 = 一轮窗口(2016→),数据取同一份清洗后面板的切片,三路径口径一致
    p16 = {k: v.loc["2016-01-01":] for k, v in b05.items()}
    print(f"round-1-window panel: {p16['close'].shape[1]} products x {len(p16['close'])} days")

    results: dict[str, Any] = {"audit": audit_summary}
    viz_all: dict[str, Any] = {}

    # ---------- ① 历史前推 ----------
    row, viz = run_path("hist2005", "cnfut2hist05", sig_carry, b05, lookback=SMOOTH)
    results["hist2005"] = row
    viz_all["hist2005"] = viz

    # ---------- ② OI 加权远月斜率 ----------
    sl = slope_panel(universe, p16["close"].index)
    b_slope = {**p16, "slope": sl.reindex(columns=p16["close"].columns).where(p16["close"].notna())}
    cov = b_slope["slope"].notna().mean().mean()
    print(f"slope coverage: {cov:.1%}")
    row, viz = run_path("oi_slope", "cnfut2slope05", sig_slope, b_slope, lookback=SMOOTH)
    results["oi_slope"] = row
    viz_all["oi_slope"] = viz

    # ---------- ③ tranche 化 ----------
    row, viz = run_path("tranche4", "cnfut2tranche05", sig_tranche, p16, lookback=SMOOTH)
    results["tranche4"] = row
    viz_all["tranche4"] = viz

    OUT_JSON.write_text(json.dumps(results, indent=1, default=str))
    VIZ_JSON.write_text(json.dumps(viz_all, default=str))
    print("written", OUT_JSON, VIZ_JSON)


if __name__ == "__main__":
    main()
