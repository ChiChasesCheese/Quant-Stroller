# 验证:回测闸门 + 新旧管线 e2e 对比 —— 详细指引

验证是本流水线与通用 auto-resolver 最大的分野:通用票"测试绿 = 完成",量化票还要过
**统计闸 + 执行闸 + (改管线时)新旧对账**。业界 agent 的头号失败模式是"标记完成但没
验证/验证是假的"——对策是**闸门硬度阶梯**(业界共识):prompt 内自查 < 每轮重估的目标
条件 < 确定性 hook/CI < 独立 fresh-context 验证者。本仓的实现:每道闸都留**机器可读收据**,
且警惕 reward hacking —— 测试绿不等于测对了东西(压掉报错、mock 掉被测逻辑、在坏数据上
跑出"漂亮"数字,都是绿色的假验证;`audit_bars` 先于回测正是为此)。

## A. 策略票(strategy-research.md 出来的)

完整纪律在 `routine.md`(收紧版验收标准 (I)+(II)),此处只列流水线挂载点:

1. **数据先过审**:每个标的 `audit_bars(df, symbol=...).raise_if_failed()`,basket 加
   `audit_universe`。FAIL = 数据不可用,换源或剔除;WARN 逐条在 research note 说明处置。
   **PR 正文贴 `audit_bars(...).to_dict()` JSON 收据**(硬性交付物)。
2. **research 闸**:`run_experiment(...)` —— 传 `market=` (自动年化 + trade_mode 闸 +
   MarketStructure 约束)、`use_ledger_trials` 默认开(累计 DSR,ledger 记着历史 n_trials,
   别绕过)。purged-CV / DSR / PBO 是本仓差异化能力,不许用裸 Sharpe 替代。
3. **执行闸**:单策略 NautilusEngine;整书权重面板走 `book_e2e_check`(共享账户、手数取整、
   涨跌停单压制)。两闸共享同一成本基础(`commission_bps` 对齐)。
4. **`promote([Candidate(...)])`**:confirmed = research AND execution,判决写 ledger。
5. 横截面票必须 PIT universe(`sp500_close_panel` / `cn_panel`);黑名单标的与
   "单标的精选 headline"禁令见 routine.md。

## B. 工程票 —— 改到管线/引擎/数据层时的 past/new 对比(强制)

**判据**:改动落在 `backtest/`、`experiment/`、`data/`(source/store/panel)、或任何会
影响已有 ledger 数字复现的路径 → 本节强制;纯新增能力(不碰旧路径)可豁免,但要在 PR
里明说"旧路径零改动,`git diff --stat` 佐证"。

操作(先例:`research/book_e2e_framework_compare.py` + 冻结的 `.json`):

1. **冻结输入**:固定 symbol 集 + 时间窗 + 参数,写成可复跑脚本
   `research/<name>_compare.py`(幂等,ledger 按 exp_id 去重)。
2. **老路径 vs 新路径各跑一遍**,输出对齐到同一张表:核心数字(CAGR/Sharpe/MaxDD/成交数)
   逐项 diff。
3. **判定**:
   - 数字逐位一致 → 直接通过(两份独立实现数字一致可当交叉验证,2026-07-04 撞车的意外收获);
   - 有 diff → **解释到根因**(记账约定?成本模型?数据版本?),写进对比脚本 docstring。
     不可解释的 diff = 验证不通过,回到实现。教训:旧 `sampled_e2e` 把记账约定差误报成
     −711bps 执行 gap,真实 −32bps —— 对比框架自己也可能是错的,diff 大先怀疑对比方法。
4. **冻结收据**:对比结果 JSON 落 `research/<name>_compare.json`(committed),PR 贴摘要表
   **+ 对比图**(老 vs 新叠画 / diff 归因,硬性,见 `docs-viz-changelog.md`)——
   总差一个数不够,图要能定位差异发生在哪段。

## C. 数据票 —— 跨源对账

改/加数据源时:与独立第二源对账(先例:`scripts/reconcile_eodhd_yahoo.py`,corr + 分拆日
归位检查),收据进 PR。注意源间约定差(EODHD close 是 as-traded 原始价,对账要先做拆股
基准折算)——**对账框架先自证,再谈数据对不对**。

## 验证不过怎么办

诚实判 fail 是合法出口(比硬凑 PASS 更有价值,routine.md 原文):
- 策略票 → `research/rejected/<名>.md` + backlog 移 REJECTED + docs/ideas 讲解页照写;
- 工程票 → PR 转 draft 说明卡点,或缩小范围到能验证的子集重新分级。
