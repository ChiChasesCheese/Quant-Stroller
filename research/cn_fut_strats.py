"""新策略过闸(fornax):中国商品期货 carry 横截面 / 12-1 横截面动量 / carryxmom 融合。

三个 family 都是 ledger 里从未有过的新方向(bond_carry/fx_carry 存在,商品期货 carry 不存在;
multiasset_tsmom 是时序动量,横截面动量不存在)。数据 = #209 新接的 cn_futures_panel
(55 品种 x 2549 天,2016→2026,含新造的 carry 字段)。

carry 符号约定:crossasset.cn_futures_panel 的 carry = (指数9999 - 主力8888)/主力,
>0 ≈ contango(远端更贵)。经典 carry 溢价 = 做多 backwardation、做空 contango,
故信号 = -carry(5 日平滑去噪)。

闸门:run_experiment 完整 gated 路径(purged-CV/DSR/PBO/成本),periods_per_year=243
(中国期货日历≈A股),费用 base 5bps 单边(流动品种佣金+点差保守值)+ carry 加 10bps 压力档。
月频再平衡(权重每 21 个交易日更新)。
"""

import json
from pathlib import Path

import pandas as pd

from quant.data.crossasset import cn_futures_panel
from quant.experiment.harness import run_experiment
from quant.experiment.ledger import LedgerRoot

LEDGER = LedgerRoot.canonical()
OUT_JSON = Path("research/cn_fut_strats_results.json")


def _monthly(w: pd.DataFrame) -> pd.DataFrame:
    """月频持仓:每 21 个交易日刷新一次权重,中间 ffill。"""
    out = w.iloc[::21].reindex(w.index).ffill()
    return out.fillna(0.0)


def _ls_thirds(score: pd.DataFrame) -> pd.DataFrame:
    """横截面三分位 L/S:多 top1/3、空 bottom1/3,美元中性,gross=1。"""
    r = score.rank(axis=1, pct=True)
    w = (r >= 2 / 3).astype(float) - (r <= 1 / 3).astype(float)
    gross = w.abs().sum(axis=1)
    return w.div(gross.where(gross > 0), axis=0).fillna(0.0)


def _z(df: pd.DataFrame) -> pd.DataFrame:
    mu = df.mean(axis=1)
    sd = df.std(axis=1)
    return df.sub(mu, axis=0).div(sd.where(sd > 0), axis=0)


def carry_signal(b: dict) -> pd.DataFrame:
    smooth = b["carry"].rolling(5).mean()
    return _monthly(_ls_thirds(-smooth))


def mom_signal(b: dict) -> pd.DataFrame:
    c = b["close"]
    m = c.pct_change(252, fill_method=None) - c.pct_change(21, fill_method=None)
    return _monthly(_ls_thirds(m))


def blend_signal(b: dict) -> pd.DataFrame:
    c = b["close"]
    m = c.pct_change(252, fill_method=None) - c.pct_change(21, fill_method=None)
    carry = -b["carry"].rolling(5).mean()
    score = _z(m) + _z(carry)
    return _monthly(_ls_thirds(score))


def main() -> None:
    bundle = cn_futures_panel(
        since="2016-01-01"
    )  # the window this round ran on (pinned, qs-2ytu.2)
    print(f"universe: {bundle['close'].shape[1]} 品种 x {len(bundle['close'])} 天")

    runs = [
        ("cn_fut_carry", carry_signal, 5, 5.0, "cnfutcarry05"),
        ("cn_fut_carry", carry_signal, 5, 10.0, "cnfutcarry10"),
        ("cn_fut_xsmom", mom_signal, 252, 5.0, "cnfutxsmom05"),
        ("cn_fut_carrymom", blend_signal, 252, 5.0, "cnfutblend05"),
    ]
    out = {}
    for family, fn, lookback, fee, eid in runs:
        res = run_experiment(
            fn,
            bundle,
            family=family,
            lookback=lookback,
            holding=21,
            n_trials=1,
            ledger_root=LEDGER,
            periods_per_year=243,
            fee_bps=fee,
            exp_id=eid,
            stack="alpha",
        )
        detail = {k: v for k, v in res.detail.items() if isinstance(v, (int, float, str, bool))}
        out[eid] = {"family": family, "fee_bps": fee, "verdict": res.verdict, **detail}
        print(f"== {eid} [{family}] fee={fee} -> {res.verdict}")
        print("   ", json.dumps(detail, default=str)[:400])
    OUT_JSON.write_text(json.dumps(out, indent=1, default=str))
    print("written", OUT_JSON)


if __name__ == "__main__":
    main()
