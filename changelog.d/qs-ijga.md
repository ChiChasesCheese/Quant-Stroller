## 2026-08-16 · DSR 计价区分「选择」与「合成」(qs-ijga,#TBD)

- **新增**:`quant.experiment.battery` 增加 `charge_synthesis` / `SynthesisSpec` /
  `resolve_charge` / `synthesis_provenance`——Deflated Sharpe 罚的是 `max over N trials`,
  即**比较了多少个结果**,不是**喂进去多少个输入**。此前仓内只能表达前者:154 个因子
  逐个测、报最好的 → `charge_batch(154)`;而「154 个因子作为特征进同一个模型、跑一次、
  报这一个结果」根本没有 `max` 操作,不该按 154 计价,诚实的价码是合成器自己的超参网格。
  后果有账可查:`tabat_cn` 家族 39 行全 REJECT 且全部死在 `gate_deflated_sharpe`,
  `n_trials_effective` 随家族历史从 154 累积到 **2310**——同一个因子仅仅因为跑得晚就更难
  过闸。细节见 `research/synthesis_arm.py` 与 ledger。(#TBD)
- **变更**:无。**不碰** DSR 数学,也**不动** `gates.py` 的 never-loosen guard——即便打开
  相关性折扣,154 次选择依然该付 154。默认路径逐字节不变:不传 `SynthesisSpec` 的调用方
  继续按选择计价(有测试钉住)。(#TBD)
- **新增**:合成臂脚本 `research/synthesis_arm.py`——同一批 ta 指标池改为聚合后过闸,
  刻意做成无可调参数(不做 IC 预筛,否则选择成本只是转移到特征选择;方向取 PIT expanding
  rank-IC 而非全样本搜索;等权;grid=1)。若在 charge=1 下仍不过闸,那就是因子的问题,
  记账怎么改都救不回来。(#TBD)
- **修复**:聚合是最容易作弊的地方,三道栅栏均有测试:价码由网格派生(无 trials 旋钮,
  对齐 qs-ctdi 的反洗单契约);任何产出多于一个结果的活动一律拒绝(比较候选就是选择,
  无论每个候选吃进多少特征);特征集必须预先声明 sha(看过单因子回测再挑因子并没有
  消除那 154 次选择,只是把它搬进了特征选择)。`external_search` 仍然叠加,且只能抬价。(#TBD)
