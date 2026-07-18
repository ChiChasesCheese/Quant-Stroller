# Alpha-Fleet 全功率 fan-out 运行 · 经验总结 · 2026-07-18

> 一次「本地编排 × fornax 算力」的多批次并行 research 运行：3 批共 **7 个 net-new pod**，
> 全部过 fornax 真实数据双闸，**7/7 REJECT**；外加 OpenBB 数据源探索 + 解锁受阻 ticket。
> 本文总结**研究、工程编排、数据、方法论**四层经验，供未来 agent/人类参考。

---

## 一、研究结论层：死亡地图又添 7 格

7 个 pod 全 REJECT，但各有独立机制洞见（诚实负结果是交付物）。按"死因类型"归类：

| 死因类型 | pod | 一句话 |
| --- | --- | --- |
| **溢价存在但形态不可交易化** | A CN-VRP overlay | VRP 真为正(+0.03)，但做成降险 overlay 与买入持有 93% 相关、2022 反亏；可收割形态是卖方 variance harvest 非调仓开关 |
| **机制真实但被制度+成本双杀** | B 指数纳剔流 | A股禁空砍掉剔除做空腿，残余多头 21bps 下太弱、0.79 纯 beta |
| **条件化门控本身是噪音** | C relief-gated 轮动 | 门控 Sharpe 0.788 vs 无门控 0.789（Δ≈0）——证伪"条件化即前沿" |
| **alt-data 是情绪计不是 alpha（且方向反）** | D 融资融券流 | rank-IC −0.012 弱反向（杠杆拥挤→跑输），0.98 纯 beta |
| **"跟机构"是接盘陷阱** | E 龙虎榜 | 机构席位净买强烈预测**下跌**（−2.20），证伪 informed-flow；禁空使反向信号 long-only 亏到 −100% |
| **near-miss：真实 specific edge，只卡尾部 fold** | F 业绩预告漂移(+v2) | 二刷 big_surprise 臂 excess-over-EW **1.05**、**2×成本 0.865**、参数稳定——beta 中性化后 edge 不塌；仍 REJECT 因 worst-fold −1.21（2023 specific blow-up）|
| **信号≈零** | G 股东户数 | 5f-OOS 0.04，残差化 +0.055 增量但不过零 |

**三条可复用的研究教训：**

1. **"转向价格外正交证据源"没绕开成本墙。** 融资融券/龙虎榜/业绩预告/股东户数四条价外 alt-data
   全 REJECT。alt-data 常是**情绪计/拥挤度计**而非 alpha 源（D 是反向、E 是陷阱），或强度不足以
   过 21bps 成本闸（F/G）。价外 ≠ 有 alpha。
2. **残差化确实有用但救不了死因子。** D(+0.056)、G(+0.055) 两个残差臂都比裸臂高 ~0.05——中性化
   剥离了价外增量信息，证明"去 beta/去动量"的方法论对，但底层信号太弱时残差化只是把 −0.22 抬到
   −0.16，不过零。残差化是**验伪工具**（证明不是伪装的动量），不是点石成金。
3. **A股制度约束（禁单票做空）系统性杀事件/流因子。** B、E 都因禁空只能 long-only，把本该多空对冲
   的机制（剔除卖压、龙虎榜反向）砍成半残或放大成爆仓。**做 A 股事件/流研究前先想清楚做空腿可行性。**
4. **F（业绩预告漂移）二刷 payoff——本轮最强信号，near-miss**：beta 中性化消融证明 specific edge 是真的——
   **big_surprise 臂(只交易|z|≥1.5 大惊喜) excess-over-EW Sharpe 1.05、2×成本 0.865、参数稳定**。仍 REJECT
   （唯一血栓=worst-fold −1.21 的 2023 specific blow-up 卡'最差 fold≥0'闸）。离可部署只差一个尾部风险层——
   死亡地图里第一个'边缘活着'的信号。三刷=尾部风险管理(qs-1f9)。

---

## 二、工程编排层：多 agent × 借用服务器的坑与解

这是本轮**最高价值的可复用经验**（研究结论是死亡地图，编排经验是方法论资产）：

1. **fornax `main` 是争用的共享部署目标。** 运行中途别的会话把 fornax main merge 到了 #330 OpenBB，
   与我的分支分叉，`git push fornax HEAD:main` 直接被拒。**教训**：绝不推 fornax main、绝不 force。
   **解**：`pod_fleet.sh` 升级成**隔离部署**——推私有 ref `podfleet/<branch>`，在 fornax 开
   detached worktree `~/workspace/zc/pods-run` 跑（读同一只读 `~/dataset`），幂等 remove+re-add，
   永不碰共享 main。这是项目记忆「fornax deploy-ref + 隔离 worktree 法」的可复用落地。
2. **`isolation:worktree` 的子 agent 会互相污染 + `rtk`/cwd 把 commit 误路由到本地 main。** 前两批
   多个 worker 的 commit 落到了本地 `main`（f7271ea/16c7cad）而非各自 worktree（因为 Bash 工具每次
   调用 cwd 重置到主检出 + rtk git 代理）。**解**：① 集成时**按 commit SHA 精确 checkout 只属于该
   pod 的文件**（`git checkout <sha> -- <files>`），无视 worktree 脏状态；② 给 worker 明确指令
   "commit 前 `git branch --show-current` 确认在 worktree 分支、别 cd 出 worktree"——批次 3 起生效，
   commit 不再误路由。
3. **单点串行控制 fornax。** 编排者独占 fornax 部署/跑批，worker 只本地建代码+单测（不碰 fornax），
   避免多 agent 推 fornax 互相覆盖。这是 supervisor-worker 拓扑在借用机器上的正确形态。
4. **跑批产物必须 gitignore。** `results.json`/`*.log` 若 tracked 会让 fornax updateInstead 工作树变脏
   而拒下次 push。`*_synthetic.json` 作为 hermetic 冒烟收据可 commit；真跑批 `results.json` gitignore。
5. **子 agent worktree 环境未 sync。** worker 在自己 worktree 报告本地测试绿，但那些 worktree 的
   `.venv` 常没 sync（`ModuleNotFoundError: quant`）——它们实际在主检出跑的测试。集成到编排 worktree
   后要 `uv sync --extra dev --extra backtest` 再复验。

**`scripts/pod_fleet.sh` = 本轮沉淀的核心可复用工具**：`deploy`(隔离)/`run`/`status`/`wait`/`collect`，
未来任何 fornax recon 一键重跑、幂等、不污染共享 main。

---

## 三、数据层：OpenBB 解锁了什么

承 PR #330（OpenBB × warehouse 设计），本轮**真装 openbb + 实测**（详见
`research/openbb_datasource_probe_2026-07-18.md`）：

- **可用**（key 已配在 `~/.openbb_platform`）：FRED 宏观(免费)、yfinance 日线+5m 日内(免费)、
  FMP 基本面比率。equity 收盘 yfinance vs FMP **corr 1.0 逐字一致**、macro DGS10 corr 0.9991。
- **解锁受阻 ticket**：qs-6td(FMP 基本面→解锁 qs-y58，免 $99 EODHD)、qs-oie(yfinance 5m→解锁
  qs-16q)、qs-c3s(FRED 第二源对账)。
- **仍卡**：qs-b4b 情绪——benzinga/tiingo news key 失效，需用户刷新。
- **诚实边界**：FMP 基本面 non-PIT、yfinance 5m 仅 ~60d 深度 → 只作发现/对账/探索，出不了 confirmed
  回测。与 spec 定位一致（OpenBB=发现面+第二源，非生产 SoT）。

---

## 四、方法论层：什么起了作用

1. **fan-out + 双闸 + 诚实 REJECT 的流水线跑通了。** 7 个 pod 从选题(scout+死亡地图 dedup)→worker
   隔离建码→编排单点跑 fornax→过 (I)(II) 闸→中文文档→关票→PR，全自动化且可复现。**REJECT 是交付物**
   这条纪律让 7 个负结果都变成死亡地图的信息增量 + 可复用 adapter/eval 骨架。
2. **死亡地图 dedup 省算力。** 选题时先剔除已 REJECT 的 family（carry 全家/基本面 composite/静态价量/
   overnight），避免重证已知死亡。net-new 是硬门槛。
3. **合成数据冒烟 + hermetic 测试挡住了 eval bug 前移。** 但首跑仍暴露 2 个真数据集成 bug（指数 .XSHG
   后缀、audit_universe symbol key）——**合成冒烟测逻辑，真数据才测集成**，两者都要。批次 3 起把踩过的
   坑写进 worker prompt，集成 bug 归零。
4. **可复现幂等脚本是"未来 recon"的真资产。** `pod_fleet.sh` + 各 `eval.py`(--synthetic) +
   `openbb_probe.py`，比任何单个策略结论都更持久。

---

## 结论

**0 个新策略进书**——现有唯一 confirmed 的多资产 combo book(~1.0 Sharpe, 2008 抗跌)仍是全书的锚。
但本轮的真交付物是：**死亡地图 +7 格 + 1 个 near-miss（F 业绩预告漂移 big_surprise 臂 excess-over-EW
1.05、成本稳健，只被单 fold 尾部风险卡住——离可部署差一个尾部风险层）、一套隔离部署的幂等 fleet
harness、OpenBB 数据源解锁 3 张 ticket、6 个可复用 alt-data adapter/因子**。诚实的「8 次 pod-run 全 REJECT
但把最强信号逼到边缘 + 每格的机制 + 编排踩坑的解法」比一个含糊的「有潜力」更有价值——这正是 propshop
研究诚实的样子。**下一步最高优先级 = F 三刷（尾部风险层），是死亡地图里唯一边缘活着的信号。**

*全部代码/文档/收据见 PR #331；逐 pod 数字见 `research/pods/BATCH_REPORT.md` + `research/pods/*/results.json`。*
