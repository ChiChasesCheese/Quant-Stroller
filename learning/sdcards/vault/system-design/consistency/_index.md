# 一致性与共识

> 现代补丁区 (primer 未覆盖)。

## consistency-models
outline: `system-design.consistency.consistency-models`

- [ ] 线性一致性 vs 可串行化 vs 快照隔离
- [ ] 单调读/读己之写
- [ ] jepsen 层级图

## consensus
outline: `system-design.consistency.consensus`

- [ ] Raft 的角色与任期
- [ ] 为什么需要多数派
- [ ] 共识与原子提交(2PC)的区别
- [ ] fencing token

## replication
outline: `system-design.consistency.replication`

- [ ] 单主/多主/无主复制的取舍
- [ ] 复制滞后的三类异常
- [ ] quorum 读写 (N/R/W)
