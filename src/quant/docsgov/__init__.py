"""docsgov — 文档治理的机器闸,4 层 CI 执行机制.

耦合纪律(tests/docsgov/test_docsgov_module.py 强制):本包只用 stdlib,绝不 import
``quant.*`` 的任何其他模块——可独立开发、独立测试、随时整体摘走.
CLI:``uv run python -m quant.docsgov all``.

4 层:
- ``inventory``  每个页面必须登记 owner + type(类型驱动 freshness 默认窗口)—— 硬闸
- ``refs``       反引号引用(文件路径 / quant 模块路径 / CLI 子命令)必须存在—— 硬闸
- ``ideas``      每个 ledger family 必须有 docs/ideas/ 讲解页(存量 grandfather)—— 硬闸
- ``freshness``  注册表 + inventory 自动发现;per-type 默认窗口(概念60/参考45/深入90/思路365)
                 超窗 WARN / 超 2x FAIL;auto-touch on merge—— 硬闸
- ``impact``     code glob → docs 映射;代码改了但文档没跟 → WARN/FAIL—— 硬闸
- ``changelog``  改 src/quant 代码必须同 PR 更新 changelog(PR link + bullet)—— 硬闸
- ``preamble``   changelog 标题+维护约定前言必须在(防 cherry-pick 吞头)+ docs/** 无冲突
                 标记 + 当前分支提交消息无 skip-ci 指令(防 squash body 泄漏静默压
                 main CI,qs-4dk / qs-cdk7 项 1)—— 硬闸
- ``narrative``  changelog / research-log 叙述性软提醒(advisory)
"""

from __future__ import annotations
