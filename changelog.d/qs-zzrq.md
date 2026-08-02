## 2026-08-02 · 面板审计闸下沉进装配器,任何入口都绕不过(qs-zzrq,#629)

- **修复**:新增 `quant.data.panel.gate_assembled_panels`,`us_ohlcv_panels` 与
  `smallcap_ohlcv_panels` 返回前必过;`ohlcv_panels` 分发器只对它自己内联装配的私有路径
  (`_raw_basket_panels`)兜底。两个装配器都新增 `audit: bool = True`,原始诊断仍可显式关闭。
- **修的时候发现缺陷比票上写的更广**:票只点了 smallcap,实际**三个**装配器都是公开可直接
  import 的函数,research/ 里有 **16 处**这么用(us 1 / cn 9 / smallcap 6)。
  一道只装在某一个入口上的硬闸不是硬闸,是那个入口的礼貌。
- **为什么这条最要紧**:`smallcap_ohlcv_panels` 服务的正是小微盘 + 长退市尾巴 ——
  复权 artifact 最密集的宇宙,而它此前完全没有闸。
- **尚未做**:四份装配尾巴(repair/clean 各自应用了不同子集)仍是四份 —— 那是评审里
  「Worth exploring」的重构,与本缺陷(绕过闸)是两件事,不在本次范围。
