"""docsgov — 文档治理的机器闸,一个高内聚、零耦合的独立模块.

把 for-agents.md 里"靠自觉"的文档纪律变成机制(这个仓库自己的哲学:闸门是机制,
不靠自觉)。四个检查器,全部**确定性脚本**,LLM 语义对账留给独立的审计 routine:

- ``refs``       docs 反引号引用(文件路径 / quant 模块路径 / CLI 子命令)必须存在 —— 硬闸
- ``ideas``      每个 ledger family 必须有 docs/ideas/ 讲解页(存量 grandfather)—— 硬闸
- ``freshness``  「现状页」注册表 + last_reviewed 时限(历史页豁免)—— 超窗 WARN / 超 2x FAIL
- ``narrative``  changelog / research-log 叙述性软提醒(无法机械判断,保持 advisory)

耦合纪律(tests/test_docsgov_module.py 强制):本包只用 stdlib,绝不 import
``quant.*`` 的任何其他模块 —— 可独立开发、独立测试、随时整体摘走。
CLI:``uv run python -m quant.docsgov all``(CI quality job 的硬闸入口)。
"""

from __future__ import annotations
