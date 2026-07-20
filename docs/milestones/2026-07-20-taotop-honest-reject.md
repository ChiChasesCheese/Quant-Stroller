# 逃顶线全程:从小红书梗到诚实 REJECT — 2026-07-20

> 一天之内:一条小红书帖 → 研究 spec → 3 条 live 验证数据管道 → 评测台 → **四个市场全 REJECT**;
> 顺路收官架构 TODO 六项(#368–#373),并给默认读路径的数据闸补上真崩盘/假台阶判别(#402)。
> **策略侧 ACCEPT 数:0。交付物是证伪,不是叙事。**

---

## 0. 一句话总结

「下次我一定能够成功逃顶!!!!」——这条梗被完整地走了一遍诚实流水线,答案是:**逃不了**。
注意力/资金流类顶部信号(KOL 粉丝、社媒情绪、搜索热度、IPO 吸血、利好钝化)在全成本 +
预声明 naive 基线对照下全军覆没;无聊的 vol-target 反而砍掉 18.1% 回撤。
一个当天能把热帖变成上账 REJECT 的系统,比一个报告高 Sharpe 的系统值钱。

---

## 1. 逃顶研究线(qs-tpx 家族)

### 1.1 从梗到 spec(#364)

小红书 `@bitpanda88`「牛市见顶信号」5 条,落成
`docs/superpowers/specs/2026-07-19-bull-top-detection-overlay-design.md`:

- **诚实框架**:不是「这 5 条印钞吗」,而是「作为 committed book 的 de-risk overlay,能否在
  2000/2008/2020/2022 降回撤、且跑赢 MA200 / DrawdownGuard / vol-target,全成本、不 cherry-pick 单顶」。
- **预声明 GUARD**:发行态必须跑赢「市场近高点」基线(IPO 扎堆本因市场高);聚合情绪态必须跑赢
  advance-decline breadth(单名情绪 qs-byn 已 REJECT)。
- **数据诚实账本**:5 条里只有 #5(新闻)/#4(EDGAR)当天可诚实回测;#3 可修订需 as-of 快照;
  #1/#2 无 PIT 历史只许前向,**绝不回填**。

### 1.2 数据管道(#364,当天 live 验证)

| 信号 | 家族 | live 冒烟 |
| --- | --- | --- |
| #4 IPO 供给 | `quant.data.issuance`(新;`filing_date < t` PIT 死线) | EDGAR `form.idx` → 715 filings 2024Q1 |
| #3 搜索热度 | `quant.data.trends`(新;**as-of 快照库**,`read_as_of ≤ t`) | Google Trends → 182 行 |
| #5 新闻情绪 | `quant.data.sentiment`(既有链路验证) | EODHD `/api/sentiments` → 91 聚合 → PIT 面板 |

阻塞源(百度/微信指数、X/Reddit、小红书/抖音)→ 补数据票 `qs-ds1..3`,仅前向 scout。

### 1.3 判决(#399 会话跑穿,票已关)

| 态 | 市场/样本 | 判决 | 关键数字 |
| --- | --- | --- | --- |
| TopOverlay 评测台(qs-tp0) | oracle 前视 step-state | **台子有效** | ΔSharpe +0.31 / ΔMaxDD +16.0% |
| 新闻弹性聚合(qs-tp1) | US 501 名 | **REJECT** | ΔSharpe −0.12,输给 %>MA200 breadth(+11.4%) |
| EDGAR 发行强度(qs-tp2) | US,103k filings 1994→ | **REJECT** | ΔMaxDD +0.0%;`guard_nearhigh` 更优——预声明混淆坐实 |
| crypto funding 饱和 | 28 perps | **REJECT** | ΔMaxDD +1.4% |
| CN 上市潮 | 4164 上市(fornax) | **REJECT** | ΔMaxDD **−2.6%**(更差) |
| 搜索饱和(qs-tp3) | Trends | **DATA-BLOCKED** | as-of 快照深度 0 天,拒绝回填 → 前向 paper-track |
| 对照 | vol-target 基线 | (同 REJECT) | 但 ΔMaxDD **+18.1%** —— 无聊的基线才降回撤 |

数据诚实两笔上账:Trends 的 look-ahead 诊断只进**隔离 scratch ledger**,永不进 `research/ledger`;
CN jqdata 每码 parquet 带上市前 NaN 填充,「首行=2005-01-04」陷阱已记录(首个非 NaN close 才是上市日)。
qs-tp4(前向 attention)/qs-tp5(composite)在飞;幸存态 <2 时按 spec **不建 composite,该结论即发现**。

---

## 2. 架构 TODO 收官(六项全落地)

退役 `citadel-framework-todo` 勾选页的六项,按完成 spec
(`2026-07-19-architecture-todo-completion-design.md`,严格验收=复现已发表数值+退化回已交付特例)
当天全部实现:

| 票 | 方法 | PR |
| --- | --- | --- |
| qs-lcp | Roll (1984) 有效价差 | #368 |
| qs-2al | 跨 config CPCV→PBO(路径数 `C(N,k)·k/N`) | #370 |
| qs-tnc | Gârleanu-Pedersen 多资产矩阵 aim(scipy DARE Riccati) | #371 |
| qs-s9g | mean-CVaR LP(Rockafellar-Uryasev,纯 scipy) | #369 |
| qs-2xm | 因子暴露预算 cap `\|B'w\| ≤ c`(精确投影 + construct hook) | #372 |
| qs-l5z | 换手约束 MV(QP,买卖腿拆分;`max_turnover=None` 精确退化 POCS) | #373 |

§0.1 求解器决定落为方案 B:**`[opt]` extra(cvxpy≥1.5)懒加载**,无 extra 时 QP 测试 skip
(同 `[nautilus]` 契约),POCS/投影默认路径零新依赖。
过程里的纪律教训也上账:本会话曾并行做出 l5z/2xm 的重复实现,按**防双实现**铁律弃置、main 版本为准
——多 agent 并行下,「开工前查 main」不够,**push 前必须再查**。

---

## 3. 数据闸硬化(#402)

`panel_phantom_move`(默认读路径硬闸)原对一切 |日收益|≥50% 一律 FAIL——生存者无偏面板必然含
真实崩盘,闸区分不了 SIVB(真)与 NBL 未复权拆股(假)。qs-1i0 方向 (2) 落地:

- **成交量交叉验证**:同日量 ≥3×(可配)60 日中位数 → `panel_real_jump` WARN 留在面板;
  量平常/当日 NaN/无 volume 面板 → 维持保守 FAIL。
- **live 定标**:SIVB 2023-03-09 真崩 **47.2×** 中位量 vs AAPL 拆股日 raw 打印 **1.5×**——3× 稳居两类之间。
- **顺手抓真 bug**:整数价 2:1 拆股恰好 −50.000%(NBL 34.50→17.25),严格 `>` 阈值会整个漏放,改 `>=`。

方向 (1)(fornax raw 归档修 8 名)留在 qs-1i0。

---

## 4. 同日其他合入(他会话)

文档面:工程师入职重写 + TODO→beads(#355,0–13 编号入职路径)、研究区 overhaul(#376)、
动态 scoreboard 直读 ledger(#395)。研究面:scout 三候选过新闸门链全 REJECT(qs-jms,#375)、
beta 中性重测更正判决理由(qs-5cu,#401)。

---

## 5. 未竟事项(诚实清单)

- `qs-tp4`(KOL/社媒前向 attention paper-track)、`qs-tp5`(composite)在飞(#399 会话)。
- Trends 前向快照需**定期跑 `scripts/trends_archive.py`**(持久盘主机,如 fornax cron)——快照深度从 0 天起步。
- qs-1i0 方向 (1):8 名复权缺陷的归档侧修复/黑名单(fornax)。
- `[opt]` 相关后续:Michaud 重采样第二路径、`qs-2xm` 预算 box 并入 QP 联合解。
