"""两个镜头看 zz1000 微盘 sleeve —— 横截面 Barra vs 时序 Fama-French(fornax jqdata,真跑).

回答"微盘 sleeve 赚的钱是 skill 还是因子",并演示为什么**归因框架选错会自欺**。同一个 sleeve、
同一段真实数据(cn_panel("zz1000") 幸存者无偏 PIT,2014-11→2026-06,底 10% 市值等权月度调仓):

* **横截面 Barra**(`attribute_pnl`,已有):报 specific ≈ +350%,且加再多横截面因子(decile size /
  行业 / 财务 / 微结构)都吸不掉、始终单调于 size(decile sweep corr≈-0.97)。**这是假象**——OLS
  横截面因子收益用全体名字等权拟合,结构上吸不掉极端 size 尾部,小盘共同溢价漏进最小名字的残差。
* **时序 Fama-French**(`spanning_regression`,本轮新增):把 sleeve 日收益回归在因子*收益*上——
  **R²≈94-96%**,sleeve = MKT(β≈0.86)+ SMB(β≈0.48)+ 深微盘尾部(bottom10-bottom30,β≈0.58,
  t≈26)的杠杆组合。残差 alpha 每加一层更极端 size 切片就缩一块(size all the way down / 自相似),
  剩下的 +5%/yr(net、剔 2015、t≈3)几乎是再下一层尾部 + 样本内噪声(未扣 DSR),**非选股 skill**
  (sleeve 机械等权、根本不选股)。

**方法学教训**:对集中在某特征极端的策略(微盘尾部),横截面 Barra 归因会把 pervasive 因子溢价
系统性误记成"specific"。判"是否被因子解释"必须用**时序 spanning 回归**——大 specific 首先是
"因子集不全 / 镜头选错"的信号,不是 skill 的证据(要证 skill,先过时序 spanning + 成本 + OOS/DSR)。

跑法(须在 fornax 上,jqdata 数据)::

    scripts/fornax 'uv run python research/spanning_zz1000.py'

真跑数字(2026-07-12,本脚本经 spanning_regression 在 fornax 实跑,固化于此;复跑应一致):
    sleeve 累计 +220.8% (2781 名 PIT, 2014-11->2026-06)
    MKT+SMB+HML+MOM      : R2 94.2%  年化alpha +6.9%  t 3.66  (alpha 显著)
    + 深微盘尾部          : R2 95.4%  年化alpha +4.0%  t 2.36  (DEEP β +0.58)
    + 深微盘 net 30bps    : R2 95.4%  年化alpha +3.2%  t 1.93  => SPANNED(净成本后 alpha 不显著)
"""

from __future__ import annotations

import pandas as pd

from quant.data.cn_ashare import cn_daily_available, cn_panel
from quant.risk.spanning import spanning_regression

PPY = 243  # A 股交易日/年


def _ls(
    returns: pd.DataFrame,
    feat: pd.DataFrame,
    *,
    low_is_long: bool,
    lo: float = 0.3,
    hi: float = 0.7,
) -> pd.Series:
    """长短因子日收益:极端组等权收益差,分组用 t-1 可见特征(严格因果)。"""
    r = feat.shift(1).rank(axis=1, pct=True)
    a = returns.where(r <= lo).mean(axis=1)
    b = returns.where(r >= hi).mean(axis=1)
    return (a - b) if low_is_long else (b - a)


def main() -> None:
    if not cn_daily_available():
        raise SystemExit(
            "CN jqdata daily zone 不在本机。须在 fornax 上跑:\n"
            "  scripts/fornax 'uv run python research/spanning_zz1000.py'"
        )
    panel = cn_panel("zz1000")
    close = panel.close
    idx, cols = close.index, close.columns
    ret = close.pct_change(fill_method=None)
    mcap = panel.valuation("market_cap").reindex(index=idx, columns=cols)
    pb = panel.valuation("pb_ratio").reindex(index=idx, columns=cols)

    # Fama-French 因子收益(long-short,严格因果)
    r_ = mcap.shift(1).rank(axis=1, pct=True)
    facs = pd.DataFrame(
        {
            "MKT": ret.mean(axis=1),
            "SMB": _ls(ret, mcap, low_is_long=True),
            "HML": _ls(ret, pb, low_is_long=True),
            "MOM": _ls(ret, close.shift(21) / close.shift(252) - 1.0, low_is_long=False),
            "DEEP": ret.where(r_ <= 0.10).mean(axis=1)
            - ret.where((r_ > 0.10) & (r_ <= 0.30)).mean(axis=1),  # 深微盘尾部
        }
    )

    # 微盘 sleeve:底 10% 市值等权,月度调仓
    w = pd.DataFrame(0.0, index=idx, columns=cols)
    for rt in mcap.resample("ME").last().index:
        asof = mcap.index[mcap.index <= rt]
        if len(asof) == 0:
            continue
        row = mcap.loc[asof[-1]].dropna()
        if len(row) < 10:
            continue
        picks = row[row <= row.quantile(0.1)].index
        w.loc[asof[-1] :, :] = 0.0
        w.loc[asof[-1] :, picks] = 1.0 / len(picks)
    sleeve = (w.shift(1) * ret).sum(axis=1, min_count=1)
    cost = w.diff().abs().sum(axis=1) / 2.0 * 0.0030  # 微盘单边 30bps

    print("=== 时序 Fama-French spanning:zz1000 微盘 sleeve ~ 因子收益 ===")
    print(
        f"    universe {close.shape[1]} 名  {idx[0].date()}→{idx[-1].date()}  sleeve 累计 {sleeve.sum() * 100:+.1f}%"
    )
    for label, sub, net in [
        ("MKT+SMB+HML+MOM", ["MKT", "SMB", "HML", "MOM"], False),
        ("+ 深微盘尾部", ["MKT", "SMB", "HML", "MOM", "DEEP"], False),
        ("+ 深微盘 · net 30bps", ["MKT", "SMB", "HML", "MOM", "DEEP"], True),
    ]:
        res = spanning_regression(
            sleeve, facs[sub], periods_per_year=PPY, cost_per_period=cost if net else None
        )
        betas = "  ".join(f"{k} {v:+.2f}" for k, v in res.betas.items())
        print(
            f"  {label:24s}| R² {res.r2:5.1%} | 年化alpha {res.alpha_annual * 100:+6.1f}% "
            f"t {res.alpha_t:+5.2f} | {'SPANNED' if res.is_spanned else 'alpha 显著'} | β: {betas}"
        )
    print(
        "\n结论:sleeve 时序 R²≈95%,是 MKT+SMB+深微盘的杠杆组合;残差 alpha 每加一层更极端 size 尾部就缩,"
        "剩余为再下层尾部+样本内噪声(未扣 DSR),非选股 skill(sleeve 机械等权)。size all the way down。"
    )


if __name__ == "__main__":
    main()
