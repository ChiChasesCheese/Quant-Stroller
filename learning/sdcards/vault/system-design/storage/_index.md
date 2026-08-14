# 存储引擎与数据平面

> 现代补丁区 (primer 未覆盖)。

## storage-engines
outline: `system-design.storage.storage-engines`

- [ ] LSM-tree vs B-tree 的读写放大取舍
- [ ] WAL 的作用
- [ ] 压实策略

## cloud-native-storage
outline: `system-design.storage.cloud-native-storage`

- [ ] 存算分离的动机与代价
- [ ] 对象存储作主存储 (S3 为底座)
- [ ] Aurora/Neon 类架构的日志即数据库

## lakehouse-cdc
outline: `system-design.storage.lakehouse-cdc`

- [ ] CDC 是什么/为什么优于双写
- [ ] Iceberg/湖仓解决的表管理问题
- [ ] Kafka 作为 log of record

## partitioning
outline: `system-design.storage.partitioning`

- [ ] 哈希 vs 范围分区
- [ ] 热点键的缓解手段
- [ ] 二级索引的两种分区方式
- [ ] rebalance 策略
