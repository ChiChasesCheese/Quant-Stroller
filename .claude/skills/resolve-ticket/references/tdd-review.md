# TDD 实现 + 评审 —— 详细指引

## TDD 垂直切片(CLAUDE.md 纪律的操作化)

循环体,每个行为一圈:

1. **写一个失败测试,跑它,亲眼看红** —— 红的原因必须是"行为未实现",不是 import 错误。
2. **最小实现让它绿** —— 只写让这个测试过的代码,不预支下一个行为。
3. **跑模块内过滤**(`research/backlog/README.md` 表格的 `pytest -k`,秒级反馈)。
4. 下一个行为,回到 1。

硬规则:
- **禁止先把测试全写完再统一实现**(原文纪律;批量红测试会诱导一把梭实现,失去逐步验证)。
- 测试名就是 spec:`test_波动1比2的不相关pod得到逆波动率权重` 这种粒度;合成数据构造到
  无歧义(已知数学结果对拍)。
- 零网络零真实 API:yfinance/ccxt 用 `unittest.mock` patch;Alpaca 只构造不触网
  (`tests/` 里全是先例,新增 adapter 照抄同类测试文件)。
- 因子/信号类代码必须有 **lookahead 反例测试**(截断不变性:截掉未来数据,历史信号不变)。
- `settings()` 是 lru_cached:测试里 `monkeypatch.setenv` 后必须 `settings.cache_clear()`。

## 提交前全量闸(顺序执行,全绿才进评审)

```bash
uv run pytest                 # 全量 ~3min;模块边界是组织 backlog 用的,不是测试隔离边界
uv run ruff check .
uv run ruff format .          # ruff 是 formatter,长参数列表的自动重排是刻意的,别回退
uv run mypy src               # strict;所有公共函数要注解
```

## 评审:fresh-context,实现者不自评

业界共识(SWE-agent/Copilot 的 reviewer 分离、Anthropic 多 agent 模式):写代码的上下文
里充满"我为什么这么写"的自我辩护,自评发现率低。操作:

1. **首选 `/code-review`**(effort ≥ medium;发现会被对抗性验证后才报告)。
2. 或 fan-out 一个独立 reviewer agent(worktree 隔离),prompt 只给 diff + 票据验收标准,
   不给实现过程 —— 让它以"这个 diff 是否满足验收标准 + 有什么 bug"冷读。
3. 评审沿两条轴,且**约束评审者只报影响正确性/验收标准的发现**(被 prompt 成"必找 gap"
   的评审者永远能找出 gap,逐条追打会导致防御性代码和过度抽象 —— 业界明确的反模式):
   - **正确性轴**:bug、边界、lookahead、数值稳定性;
   - **diff-vs-design 轴**:验收标准每条都实现了吗、有没有票据"非目标"/文件域之外的改动
     (scope creep 在这里抓)、测试测的是不是验收标准本身(reward hacking 在这里抓)。
4. 对发现逐条处置:修复 / 论证不改(写在 PR 里);修完重跑全量闸。**同一发现修 2 次仍
   不过 → 停,重开 fresh context 重新审题**,别在污染的上下文里磨。
5. 策略/数值代码追加一轮**领域评审自查**:多重检验(n_trials 诚实吗)、幸存者偏差
   (universe 是 PIT 的吗)、成本(cost_profile 三档)、市场结构(market= 传了吗)。

## 何时 fan-out 多 agent

单票默认单 agent 顺序做(编排开销 > 收益)。只在以下情况 fan-out:
- L 票的 design 阶段:2-3 个独立方案 + judge(judge panel 模式);
- 评审阶段:如上,fresh-context reviewer;
- **前提永远是文件域不相交**(CLAUDE.md 原文),每个 agent 一个隔离 worktree。
