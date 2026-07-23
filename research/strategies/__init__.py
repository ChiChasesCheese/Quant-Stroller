"""策略定义注册表(producer):声明式策略清单,与执行(consumer=research/run_manifest.py)分离。

producer/consumer 分工(qs-kuuy):
- **producer(本地,人/agent 增量编辑)**:在 factor_zoo.REGISTRY 里声明策略(FactorDef),每条自带
  稳定 id(→ exp_id)、market、family、compute(panels→宽因子)、闸配置。持续 append 新策略。
- **consumer(fornax,异步 tmux)**:run_manifest.py 读 REGISTRY → 按 market 分组 → screen_pool
  过闸 → ledger。ledger 幂等 = 增量:加新策略后重跑只做新的。
- **结果**:ledger 即 SoT + scoreboard;本地只读+更新,不重跑已跑。
"""

from research.strategies.factor_zoo import REGISTRY, FactorDef

__all__ = ["REGISTRY", "FactorDef"]
