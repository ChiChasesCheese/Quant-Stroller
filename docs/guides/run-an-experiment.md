# 指南:跑一个实验

> 手把手:写一个信号函数 → 穿过强制关卡 `run_experiment` → 读懂判决。这是本框架推荐的、严谨的策略验证方式。

## 心智模型:你只写"信号",框架管其余

```
你写的:   一个函数  signal(价格表) → 权重表
框架管的:  加载干净数据 → 切分(防泄漏) → 套成本 → 算指标
          → 闸门栈 → 判决 PASS/REJECT → 写 canonical ledger
```

**信号函数的约定**:输入一个数据 bundle(`dict`,至少含 `"close"` —— 一张 `(日期 × 股票)` 的收盘价面板),输出同形状的**权重**面板(代表当天每只股票投多少比例的钱;本例 long-only、每行加起来 ≤ 1。L/S 也支持,但在不可做空的市场传 `market=` 后会被 `trade_mode` 闸抓)。**必须严格因果** —— 只能用过去的数据(否则截断闸门会抓你)。

## 一个完整例子:横截面动量

```python
import numpy as np
import pandas as pd
from quant.experiment.harness import run_experiment
from quant.experiment.ledger import LedgerRoot


def xs_momentum(bundle: dict[str, pd.DataFrame], *, lookback: int = 126, top_k: int = 40) -> pd.DataFrame:
    """买过去 6 个月涨最多的 top_k 只,等权。
    signal_fn 收到的是数据 bundle(一个 dict),从里面取 "close" 面板。
    pct_change(lookback) 在 t 时刻只用 close[t-lookback..t] —— 严格因果。"""
    close = bundle["close"]
    r = close.pct_change(lookback, fill_method=None)   # fill_method=None 很重要,见下方"坑"
    rank = r.rank(axis=1, ascending=False)
    sel = (rank <= top_k).astype(float)
    return sel.div(sel.sum(axis=1).replace(0, np.nan), axis=0).fillna(0.0)


result = run_experiment(
    xs_momentum,
    {"close": close},       # 数据 bundle(键控面板);你的价格面板见下方"拿数据"
    family="xs_momentum",   # 家族标签,用于查重/拥挤检测
    lookback=126,           # 回看窗口(框架据此算 embargo)
    holding=21,             # 持有期
    n_trials=10,            # 你一共扫了几组参数 —— Deflated Sharpe 用它做多重检验校正
    ledger_root=LedgerRoot.canonical(),   # $QUANT_LEDGER,默认 ~/.quant/ledger(ADR-0009)
)

print(result.verdict)       # "PASS" 或 "REJECT"
for g in result.gates:
    print(g.severity.value.upper(), g.name, "—", g.message)
```

## 拿数据(去偏差的!)

横截面股票策略**必须**用 point-in-time 成分股,否则幸存者偏差让结论作废([为什么](../concepts/why-backtests-lie.md)):

```python
from quant.data.universe import sp500_close_panel
from datetime import datetime, UTC

close, membership, missing = sp500_close_panel(
    datetime(2004, 1, 1, tzinfo=UTC), datetime(2026, 6, 1, tzinfo=UTC)
)
# close 已按每天实际成分掩码;missing = 价格已被清空的破产/并购票(诚实披露的缺口)
```

## 读懂判决:四道核心闸门

| 闸门 | 它在查什么 | FAIL 意味着 |
|---|---|---|
| `data_quality` | 有没有残留的单日 \|收益\| >100% 的腐坏 tick | 数据没洗干净,结论不可信 |
| `truncation_invariance` | 你的信号有没有偷看未来 | 有前瞻偏差,实盘会崩 |
| `deflated_sharpe` | Sharpe 经不经得起 N 次试验的稀释(N 含该 family 在 ledger 里的**累计**试验,`use_ledger_trials=True` 默认) | 可能只是参数挖掘的运气 |
| `crowding`(只 warn) | 这个家族之前试过多少次 | 提醒你额外打折,不强拦 |

按参数还会挂上其它闸(见 `harness.py`):传 `market=` → `trade_mode`(不可做空市场做空即 FAIL);
传 `benchmark=`(overlay)→ `overlay_net_gain` / `tail_gain` **取代** `deflated_sharpe`;
传 `target_events=` → `scoring_coverage`(目标事件不在 OOS 评分窗即 FAIL);另有 WARN 级的
`realized_beta`、`report_beta_dominated`、`financing_disclosure`、`decay`。

**任何一道 blocking 闸门 FAIL → verdict = REJECT。** 一个诚实的拒绝比自欺的通过有价值。
这里的 PASS 只是**研究闸**;`confirmed` 还要过执行闸(`quant.experiment.promotion.promote` /
`quant.experiment.book_e2e`),见根 `CLAUDE.md`「双闸」。

## 可选:滚动重估 walk-forward(参数漂移)

默认路径把一组固定参数塞进全部 purged OOS 折。若要问「重估流程能否持续产出」(Davey WF),
打开 `reestimate=`:

```python
def make_mom(lookback: int, top: int):
    def signal(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
        r = bundle["close"].pct_change(lookback, fill_method=None)
        sel = (r.rank(axis=1, ascending=False) <= top).astype(float)
        return sel.div(sel.sum(axis=1).replace(0, np.nan), axis=0).fillna(0.0)
    return signal

result = run_experiment(
    None,
    {"close": close},
    family="xs_momentum_wf",
    lookback=126,
    holding=21,
    n_trials=6,                      # 诚实 = 网格大小
    ledger_root=LedgerRoot.canonical(),
    reestimate="rolling",            # 或 "once"(只在第一折训练窗拟合后冻结)
    signal_factory=make_mom,
    param_grid={"lookback": [63, 126, 252], "top": [20, 40]},
)
print(result.detail["param_drift"])  # 逐折所选参数 + IS/OOS Sharpe
```

`rolling` 每折重估;`once` 只在第一折训练窗选参后冻结。两者都在 `detail` 里留下
`param_drift` / `sharpe_decay`,并挂一条 WARN 级 `decay` 闸(不单独否决 PASS)。

## 两个常见的坑

1. **`pct_change` 默认会前向填充 NaN**(`fill_method='pad'`)。在按成分掩码的面板上,这会跨退市缺口用陈旧价造出**假收益**。永远写 `pct_change(..., fill_method=None)`。
2. **`n_trials` 要诚实填**。你扫了 50 组参数挑了最好的,就填 50,别填 1 —— 否则你是在自欺(Deflated Sharpe 就是为防这个)。

## 结果存哪:ledger

每次运行都被写进 canonical ledger 的 `<exp_id>.parquet`(一条一文件;位置 `$QUANT_LEDGER`,默认
`~/.quant/ledger`,**在 git 工作树之外**,本机所有 worktree 共享,ADR-0009)。仓内 `research/ledger/`
已 gitignore(旧路径,传裸路径会被当成 scratch);git 只带派生快照 `research/ledger_snapshot.parquet`,
由 `scripts/refresh_ledger_mirror.py` 刷新。查询:

```python
from quant.experiment.ledger import load_ledger, readable_ledger
df = load_ledger(readable_ledger())   # 本机 canonical,否则回落 git 快照
# 一句 SQL 的等价物:列出所有通过的、Sharpe>0.8 的实验
print(df[(df.verdict == "PASS") & (df.sharpe > 0.8)][["exp_id", "family", "sharpe"]])
```

---

**参考**:完整 API → [实验框架参考](../reference/experiment-framework.md);术语 → [术语表](../reference/glossary.md)。

## 相关页面

| 方向 | 页面 |
|---|---|
| 上游 | [0 · 研究总览](../quant/index.md) · [给 AI Agent](../for-agents.md) |
| 下游 | [实验框架 API](../reference/experiment-framework.md) · [研究总账](../research-log.md) |
| 同域 | [验证方法论](../reference/validation-methodology.md) · [指标](../reference/metrics.md) |
| concepts | [为什么回测会撒谎](../concepts/why-backtests-lie.md) · [多重检验](../concepts/multiple-testing.md) |

## 深入阅读 / 学习 / 拓展

- **站内:** [接票工作流](agent-ticket-workflow.md) · [能力速查](../reference/capabilities.md)
- **源码:** [`experiment/harness.py`](https://github.com/ChiChasesCheese/Quant-Stroller/blob/main/src/quant/experiment/harness.py) · [`experiment/gates.py`](https://github.com/ChiChasesCheese/Quant-Stroller/blob/main/src/quant/experiment/gates.py)
