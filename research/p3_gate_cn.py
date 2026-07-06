"""P3 回灌门禁: 千名面板挖矿幸存者 -> 标准门禁 (market="cn.stock")。

qlab pipeline (configs/cn_hs300zz500_ohlcv.yaml, 1840 票, n=2054 OOS 天) 的存活因子
(vol20/60/120 + klen, 全部负 IC = 低值占优) 逐个过 gate_vault_factor:
long-only 低分位腿 (A 股无单票做空, L/S 会被 trade_mode 闸 FAIL), ascending=True,
n_trials 自动取挖矿 meta 的 n_candidates=14 (DSR 为整个搜索付费)。

验收 (spec P3): OOS Sharpe >= 0.5 net 且 P(real) >= 0.95。

fornax (lab venv, quant editable):
    cd qlib_lab && MLFLOW_ALLOW_FILE_STORE=true uv run python ../research/p3_gate_cn.py
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

from quant.data.cn_ashare import cn_ohlcv_panels
from quant.experiment.vault_gate import gate_vault_factor

ROOT = Path(__file__).resolve().parent.parent
SURVIVORS = {  # factor_id -> characteristic window (lookback)
    "cnohlcv__vol20": 20,
    "cnohlcv__vol60": 60,
    "cnohlcv__vol120": 120,
    "cnohlcv__klen": 20,
}


def main() -> None:
    panels = cn_ohlcv_panels("hs300+zz500", start=datetime(2010, 1, 4, tzinfo=UTC))
    bundle = {"close": panels["close"]}
    print(f"CN panel: {bundle['close'].shape}")
    for factor_id, lookback in SURVIVORS.items():
        res = gate_vault_factor(
            factor_id,
            bundle,
            ledger_root=ROOT / "research" / "ledger",
            lookback=lookback,
            holding=21,
            long_short=False,  # A 股无单票做空
            ascending=True,  # 负 IC: 低值(低波/窄振幅)在前 -> long 低分位
            market="cn.stock",
            exp_id=f"p3_{factor_id}",
        )
        dsr = next((g for g in res.gates if g.name == "deflated_sharpe"), None)
        print(
            f"{res.verdict:6s} {factor_id:20s} sharpe={res.sharpe:+.3f} "
            f"dsr={dsr.severity.value if dsr else '?'} {dsr.detail if dsr else ''}",
            flush=True,
        )


if __name__ == "__main__":
    main()
