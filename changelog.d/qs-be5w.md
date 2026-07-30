## 2026-07-30 · 部署门槛算出来了,两条轴当场退役 (qs-be5w,#608)

- **修复**:`research/vrp_multihorizon_realvol_e2e.py` 与 `research/risk_parity_sleeve_e2e.py`
  接上 qs-9fp2 的 arm/benchmark 纪律(前者的 `buy_hold` 注释里一直写着「是基准不是 trial」却以
  策略臂注册、两个 VRP 臂被 DSR-vs-零 打分;后者还卡在退役的 `market_data` 基线路径上,属
  qs-q3dn 的 25 个死脚本之一)。重判结果:VRP 双臂 **REJECT** ——
  `vrp_mh_ewma` 的 ΔSharpe **+0.180**、ΔMaxDD **+14.3pt**、COVID **+9.5%**(buy-hold −9.2%)
  都是真的,但超额流的 DSR 只有 **0.072**。

- **新增**:playbook §6c「门槛到底是多少」——把「什么样的策略才配得上部署」从口号变成一个数。
  22.6 年 US 样本 × 1 次预注册的门槛是 **Sharpe 0.46**(10 年是 0.68);而要把一个 **ΔSharpe 0.18**
  建立成显著需要 **145 年(1 trial)/ 320 年(10 trials)**。据此**两条轴退役**:
  ① **overlay-on-22年** —— 项目里每个 overlay 实测 ΔSharpe 都在 [−0.09, +0.18],比样本能分辨的
  低一个量级,**不是无效而是测不出来**,再迭代不会变;② **带杠杆的 beta book** ——
  `risk_parity` 记着 PASS(0.944)却是 `beta 0.939` / `alpha_ann −0.19%` / **IR −0.407**,
  净敞口 +1.00 意味着 4%/yr 未计融资 = **0.437 Sharpe**(9.21% 波动上),扣完 0.507 < 它自己
  10.2 年样本的门槛 0.678,**本该 REJECT**。

- **变更**:成因记为 qs-be5w —— `financing_gate` 被设计成 WARN-only,而**一条能吞掉 0.44 Sharpe
  的检查不该是 WARN**;它与成本模型同类,而成本早已是硬闸。同形态也出现在 `multiasset_tsmom`
  (净敞口 +0.32 → 0.185 Sharpe)与 `overnight_etf`。修的方向是**收紧**,与「绝不放宽」一致。
