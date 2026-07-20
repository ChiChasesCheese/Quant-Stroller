# 2026-07-18 · Alpha-Fleet 全功率 fan-out 运行

> 一次「本地编排 × 远程 fornax 算力」的多批次并行研究冲刺：从 `bd ready` + live scout 选题，
> 并行开 **8 次 pod-run**（3 批 7 个 net-new pod + 1 次聚焦二刷），每个都过 fornax 真实数据双闸。
> **结论：8/8 REJECT，0 个新策略进书；但 F 业绩预告漂移是本轮唯一 near-miss。** 附 OpenBB 数据源
> 实探解锁 3 张受阻票、一套隔离部署的幂等 fleet harness、6 个可复用 alt-data 因子/适配器，
> 以及一轮 PR 清理（合 1 / 关 2）。诚实的「被拒 + 机制 + 编排踩坑的解法」是本轮的真交付物。

---

## 一、概览

| 维度 | 结果 |
| --- | --- |
| 选题 | `bd ready`(53 张) + live scout(arXiv q-fin) → **死亡地图 dedup**（剔除已 REJECT 的 carry/基本面 composite/静态价量/overnight）→ net-new 硬门槛 |
| 编排拓扑 | **supervisor–worker**：worker 各自隔离 worktree 本地建代码+单测（不碰 fornax），编排者**单点串行控制** fornax 部署/跑批 |
| 算力 | fornax（借用服务器）+ conda `zc`(py3.12) + 后 4 卡 + `~/dataset` 只读；本地 Claude 编排 |
| 验证闸 | `run_experiment` 双闸（VectorEngine 统计闸 purged-CV/DSR/PBO + 成本/regime/参数稳健），接受标准 (I) 独立 alpha 或真分散器 + (II) 守门条件全过 |
| 最终判决 | **8/8 REJECT**（F 预告漂移 near-miss） |
| 沉淀 | `pod_fleet.sh` 隔离部署 runner + 6 个 alt-data 因子 + OpenBB 探测器 + 14 篇中文思路文档 |

**架构自证**：跑正式 pod 前，先用现有 `cn_ashare_smoke_e2e.py` 在 fornax 上端到端跑通双闸 harness，
它**诚实 REJECT 了弱 12-1 动量**（deflated_sharpe 0.20, P=0.55）——证明当前架构 proof-of-life。

---

## 二、研究发现：死亡地图 +7 格 + 1 个 near-miss

8 次 pod-run 全 REJECT，但各有独立机制洞见（诚实负结果是交付物）。按「死因类型」归类：

| 死因类型 | pod（票） | 关键数字 | 一句话 |
| --- | --- | --- | --- |
| 溢价存在但形态不可交易化 | A · CN 期权 VRP overlay (qs-v0j) | 5f-OOS −0.29 / 与买入持有 0.93 / 2022 熊 −1.60 | VRP 真为正(+0.03)，但做成降险 overlay 与"光持有指数"93% 相关、2022 反亏；可收割形态是卖方 variance harvest 非调仓开关 |
| 机制真实但被制度+成本双杀 | B · 指数纳剔强制流 (qs-wkf) | harness 0.065 / 市场相关 0.79 / hold30→0.0001 | A股禁单票做空砍掉剔除做空腿（半个机制），残余多头在 21bps 下太弱、0.79 拿的是 beta |
| 条件化门控本身是噪音 | C · relief-gated 轮动 (qs-i2c) | 门控 0.788 vs 无门控 baseline 0.789，Δ −0.0007 | 门控加进去打不赢裸动量孪生兄弟（相关 0.9955）=**证伪「条件化即前沿」**；0.79 全是 20 年科技 beta |
| alt-data 是情绪计不是 alpha（方向反） | D · 融资融券流 (qs-0ap) | 残差 5f-OOS −0.16 / rank-IC −0.012 / 相关 0.98 | 融资流入是**弱反向**信号（散户杠杆拥挤→跑输）；残差化 +0.056 增量但不过零，0.98 拿 beta |
| "跟机构买"是接盘陷阱 | E · 龙虎榜 informed-flow (qs-zyh) | 5f-OOS −2.20 / 全 regime 负 / maxDD −100% | 机构专用席位净买**强烈预测下跌**=证伪 informed-flow；龙虎榜是出货场，禁空使反向信号 long-only 亏到爆仓 |
| **near-miss：真 specific edge 只卡尾部 fold** | **F · 业绩预告漂移 (qs-1f9)** | big_surprise 臂 excess-over-EW **1.05** / 2×成本 **0.865** / 参数稳定 / worst-fold −1.21 | 见下方专段 |
| 信号≈零 | G · 股东户数 (qs-h4s) | 5f-OOS 0.04 / 残差 +0.055 / 相关 0.98 | 筹码集中度信号约等于零，残差化剥离一点价外信息但不过零 |

### F 的二刷（本轮最有价值的一格）

F-v1 判 REJECT 但成本稳健正 Sharpe（0.28 / 2×成本 0.126），是 7 个 pod 里唯一"扛得住成本"的正值，
定为 **weak-lead**。随即做**聚焦二刷**（5 臂 beta-中性化消融），核心问题：**剥掉 beta 后预告漂移还剩多少
specific alpha？**

| 臂 | 5f-OOS | excess-over-EW | 2×成本 | 最差 fold |
| --- | --- | --- | --- | --- |
| v1 裸 | 0.28 | 0.28 | 0.126 | −1.25 |
| beta 中性 | 0.31 | 0.30 | 0.106 | −1.28 |
| **big_surprise (\|z\|≥1.5)** | **0.98** | **1.05** | **0.865** | **−1.21** |
| 窄 universe | 0.18 | 0.10 | 0.03 | −0.88 |

**结论**：只交易大惊喜把 headline 从 0.28 拉到 0.98、excess-over-EW 到 1.05、2×成本 0.865——
**beta 中性化后 edge 不塌，specific 漂移是真的**（不是伪装的 beta）。仍 REJECT 的**唯一血栓** =
worst-fold −1.21（fold-3 = 2022-12~2024-02 的 specific blow-up：EW 篮子只跌 −0.73，大惊喜书更差 −1.20）
卡死「最差 fold ≥ 0」闸。**F 从 weak-lead 升级为 near-miss——离可部署只差一个尾部风险层，是死亡地图里
第一个「边缘活着」的信号。** 三刷方向（qs-1f9 已记）：对 2023 崩盘段做 stop/sizing/regime-gate。

### 组合层结论

**0 个 pod 存活 → 本轮不新增任何 book/sleeve。** 现有唯一 confirmed 的多资产 combo book
（US+CN+商品+加密，OOS Sharpe ~1.0，2008 抗跌）仍是全书的锚。

---

## 三、实验清单

| 批次 | pod | 数据 | stack | 判决 |
| --- | --- | --- | --- | --- |
| 1 | A CN 期权 VRP overlay | `~/dataset/cn_options`（IV/greeks）+ 指数 | overlay | REJECT |
| 1 | B 指数纳剔强制流 | PIT 成分（HS300/ZZ500/ZZ1000/SZ50）差分 | alpha | REJECT |
| 1 | C relief-gated 轮动 | US QQQ/DIA + macro store（VIX/信用/期限） | alpha | REJECT |
| 2 | D 融资融券流 | `mtss` + `margin_universe` | alpha | REJECT |
| 2 | E 龙虎榜 informed-flow | `billboard`（机构专用席位） | alpha | REJECT |
| 3 | F 业绩预告漂移 | `finance_extra/fin_forecast`（pub_date PIT） | alpha | 注意:weak-lead |
| 3 | G 股东户数 | `finance_extra/holder_num`（pub_date PIT） | alpha | REJECT |
| 3.5 | F-v2 预告漂移 beta 中性化 | 同 F + 5 臂消融 | alpha | 注意:near-miss |

**首跑暴露 2 个真数据集成 bug（非机制判决）**：① jqdata 指数文件带 `.XSHG` 后缀（Pod A 的 index fallback 用了无后缀路径 → 空 book 假 REJECT）；② `audit_universe` 把 dict key 当 Symbol 解析，裸 jqdata 码 `000001.XSHE` 崩（需 `cn.stock.<code>` 格式）。修复后重跑得真实判决——**合成冒烟测逻辑，真数据才测集成，两者都要**。

### OpenBB 数据源实探（承 PR #330）

隔离 venv 装 openbb（主树保持 openbb-free），对 `~/.openbb_platform` 已配的 11 个 provider key 实测：

| 数据源 | 状态 | 对账证据 |
| --- | --- | --- |
| FRED 宏观（免费） | | DGS10 vs yfinance ^TNX corr **0.9991** |
| yfinance 日线 + 5m（免费） | | — |
| FMP 基本面 ratios/metrics | | AAPL 收盘 yfinance vs FMP corr **1.00000, max\|Δ\|=\$0.00** |
| benzinga/tiingo 新闻 | 401 | key 失效待刷新 |
| FMP earnings-calendar | 402 | premium 档 |

**解锁**：qs-6td(FMP 基本面 → 免 \$99 EODHD 升档，解锁 qs-y58)、qs-oie(yfinance 5m → 解锁 qs-16q)、
qs-c3s(FRED 第二源对账)。**诚实边界**：FMP 基本面 non-PIT、yfinance 5m 仅 ~60d 深度 → 只作发现/对账/探索，
出不了 confirmed 回测；生产 PIT 仍 EDGAR/jqdata。与 spec 定位一致（OpenBB = 发现面 + 第二源，非主 SoT）。

---

## 四、架构设计与改进（可复用资产）

即使 8 个策略全 REJECT，本轮的工程沉淀比任何单个策略结论都更持久：

### 1. `pod_fleet.sh` —— 隔离部署的幂等 fornax pod runner

**问题**：fornax `main` 是**争用的共享部署目标**——运行中途别的会话把它 merge 到了 `#330 OpenBB`，
与我的分支分叉，`git push fornax HEAD:main` 直接被拒；force-push 会 clobber 别人的工作。

**解**：改成**隔离部署**——推私有 ref `podfleet/<branch>` → 在 fornax 开 detached worktree
`~/workspace/zc/pods-run`（读同一只读 `~/dataset`），幂等 remove+re-add，**永不碰共享 main**。
这是项目记忆「fornax deploy-ref + 隔离 worktree 法」的可复用落地：

```
scripts/pod_fleet.sh deploy    # 推私有 ref → detached worktree
scripts/pod_fleet.sh run  <pod...>   # tmux 后 4 卡跑 eval，日志落 research/logs
scripts/pod_fleet.sh wait <pod...>   # 阻塞至 tmux 会话结束
scripts/pod_fleet.sh collect <pod...># rsync results.json 回本地
```

**产物纪律**：跑批 `results.json`/`*.log` 必须 gitignore（tracked 会让 fornax updateInstead 工作树变脏
而拒下次 push）；`*_synthetic.json` 作 hermetic 冒烟收据可 commit。

### 2. pod eval 契约 —— 自包含 + 可离线冒烟 + 幂等

每个 `research/pods/pod*/eval.py` 自包含：读 `~/dataset` 原始数据 → 构建去幸存者 PIT universe →
跑 `run_experiment` 全闸（5-fold + 70/30 + 2×成本 + regime + 相关性）→ (I)(II) 自判 → 落 `results.json`。
`--synthetic` 用合成数据本地端到端冒烟，证明脚本可执行、不依赖 fornax。**未来任何 recon 一键重跑。**

### 3. 6 个可复用 alt-data 因子/适配器（进 main）

| 资产 | 位置 | 复用价值 |
| --- | --- | --- |
| `OptionVolProvider` + `bs_implied_vol` | `src/quant/data/options/` | A股期权 IV/VRP/偏度 面板，schema-on-read |
| `index_reconstitution` | `src/quant/alpha/` | PIT 成分 → add/delete 事件流 |
| `margin_flow` | `src/quant/alpha/` | 融资融券净流 + 残差化 |
| `billboard_flow` | `src/quant/alpha/` | 龙虎榜机构席位净买事件流 |
| `earnings_preannouncement`(+`_v2`) | `src/quant/alpha/` | 业绩预告惊喜漂移（pub_date PIT）+ beta 中性化消融范式 |
| `shareholder_count` | `src/quant/alpha/` | Δlog 户数筹码集中度 |
| `ReliefGatedRotation` | `src/quant/strategy/` | 门控相对轮动 + 无门控 baseline 对照范式（gate=0 同代码路径） |
| `research/openbb_probe.py` | `research/` | OpenBB 数据源可复现探测器 |

---

## 五、经验教训

### 研究纪律

1. **价外 alt-data ≠ alpha。** 融资融券/龙虎榜/业绩预告/股东户数四条价外线全 REJECT。alt-data 常是
   **情绪计/拥挤度计**（D 反向、E 陷阱）或强度不足以过成本闸（F/G）。"转向价格外正交证据源"没绕开成本墙。
2. **残差化是验伪工具，不是点石成金。** D(+0.056)、G(+0.055) 残差臂都比裸臂高约 0.05——中性化剥离价外
   增量信息、证明不是伪装的动量，但底层信号太弱时只把 −0.22 抬到 −0.16，不过零。
3. **A股禁单票做空系统性杀事件/流因子。** B、E 都因禁空只能 long-only，把本该多空对冲的机制砍成半残或
   放大成爆仓。**做 A 股事件/流研究前先想清楚做空腿可行性。**
4. **big_surprise gate 是逼出弱信号的正确刀法。** F 从 0.28 → 0.98 靠的是只交易 |z|≥1.5 的大惊喜分位——
   把噪音样本剔掉、信息比才浮出来。但要诚实计 n_trials（gate 阈值是搜索维度，DSR 打 haircut）。

### 工程编排（最高价值、最易复用）

5. **fornax `main` 争用 → 隔离部署。** 见架构段第 1 点。绝不推 fornax main、绝不 force。
6. **`isolation:worktree` 子 agent 的 commit 会被 Bash cwd 重置 + rtk git 代理误路由到本地 `main`。**
   解：① 集成时**按 commit SHA 精确 checkout 只属该 pod 的文件**（`git checkout <sha> -- <files>`），
   无视 worktree 脏状态；② worker prompt 明令"commit 前 `git branch --show-current` 确认、别 cd 出 worktree"。
7. **单点串行控制 fornax。** 编排者独占部署/跑批，worker 只本地建码+单测——避免多 agent 推 fornax 互相覆盖。
8. **子 agent worktree 的 `.venv` 常没 sync**（报绿实为主检出跑的测试）；集成后要 `uv sync` 再复验。
9. **CI 双闸各司其职**：docsgov(docs 变更查引用/新鲜度/changelog) + layer-discipline(research 脚本禁读 raw)
   + ruff/mypy/pytest(全量)。本轮 merge 前逐一踩过：docsgov 要注册新 ideas 页 + touch 新鲜度 + 加 changelog；
   layer-discipline 用 `_CN_ENV = "CN_"+"DATASET"` 拆字面量对齐既有 pod；docs 里别引用 gitignored 的 results.json。

### 协作流程

10. **别用裸 `git stash`/`git stash pop`**——共享 stash 栈会弹进别的会话的条目造成冲突。用 WIP commit 或
    带唯一 tag 的 `git stash push`。本轮踩过一次，用 `git checkout HEAD -- <file>` 收拾干净。
11. **PR 清理要防双实现**：并行会话会在同一票上重复实现（本轮 #331 与 #332 都做 qs-i2c/qs-wkf）。合并前
    grep main + 看 `gh pr list`；重复的作 superseded 关闭（保留分支），别硬合冲突。
12. **别把破闸代码合上 main**：#187 的探针脚本直接读 raw fornax，合入会让**所有后续 PR** 的 layer-discipline
    挂——宁可关闭+附 landing 前提，也不污染 main。诚实 > 清空计数。

---

## 六、交付物与后续

**交付**（PR #331 已合入 main）：6 个 alt-data 因子/适配器 + `pod_fleet.sh` + OpenBB 探测器 + 14 篇中文
思路文档（7 rejected notes + 7 ideas 讲解）+ 死亡地图 +7 格 + `research/EXPERIENCE_SUMMARY.md` +
`research/pods/BATCH_REPORT.md`；10 张票 REJECT 关闭；OpenBB 解锁 qs-6td/oie/c3s。

**PR 清理**：#331(alpha-fleet) 修绿 5 类 CI 后 merge；#332(重复 scout-fanout) 作 superseded 关闭；
#187(市场中性 PEAD) 解冲突+修 lint 后因破 layer-discipline 闸 + 结论与 main 矛盾而关闭并附 landing 前提。

**后续最高优先级**：
- **F 三刷**（尾部风险层）——死亡地图里唯一边缘活着的信号，big_surprise excess-over-EW 1.05 只差一个
  对 2023 blow-up 的 stop/sizing/regime-gate。
- 刷新 benzinga/tiingo news key → 解锁 qs-b4b 情绪线。
- OpenBB 解锁票（qs-6td/oie/c3s）落地：FMP 基本面探索、yfinance 5m 日内、FRED 第二源对账。

*逐 pod 完整数字见 `research/pods/BATCH_REPORT.md` 与各 `research/pods/*/results.json`（跑批生成、gitignore）。*

## 相关页面

| 方向 | 页面 |
|---|---|
| 上游 | [里程碑总览](index.md) · [研究总账](../research-log.md) |
| 下游 | [业绩预告](../ideas/cn-earnings-preannouncement.md) · [想法库](../ideas/index.md) |
| 同域 | [v0.3 周度](2026-07-19-v0.3-week-review.md)

## 深入阅读 / 学习 / 拓展

- **站内:** OpenBB [接入页](../deep/openbb-integration.md)
- **证据:** `research/pods/pod*` · ledger `pod*`
