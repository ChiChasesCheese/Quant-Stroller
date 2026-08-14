## 2026-08-14 · 记分板不再让「按自融资算的比率」当成未加限定的成绩(qs-e1nu.38,#676)

- **修复**:`Tearsheet.financing_undisclosed` 与 `beta_dominated` 是同一形状的两个字段 —— 闸看见了、
  行自己记下了,但 `unreviewable_passes` 的理由表里没有它,结论到不了记分板。现在增加第五条理由
  `financing undisclosed`,读行**自己记的** `ts_financing_undisclosed`(Tearsheet 知道这本 book 是否
  demonstrably 有杠杆,而在投影层裸看 `financing_source is None` 分不出「没申报」和「真不需要融资」)。
  `gate_financing_disclosure` 仍然只 warn —— 一本真·自融资的 book 合法;但没定价的那本,它的 Sharpe
  是算在别人替它付的那条腿上的。**动投影不动日志**(ADR-0004)。
- **实测口径变化**(主账 478 行,只读投影):承 #674(qs-e1nu.34/.35)之后,榜上仅剩的两条 PASS
  现在**全部带限定** —— `multiasset_tsmom`(0.606,全榜唯一 residual alpha 为正 +0.638)因
  `financing undisclosed (no source declared)`,`risk_parity`(0.688)因
  `beta dominated (residual alpha −1.428)`。**整张榜零条未加限定的 PASS**,14 个 PASS 行全部带理由。
  这是结论不是故障:记账口径把最后一层遮挡去掉之后,主账上没有一条经得起不加限定地陈述的成绩。
- 探针:`tests/probes/test_qs_e1nu_38.py`(ADR-0012),`xfail` 已摘除,连同三个阳性对照
  (申报了来源的行不标 / 逐条钉住现有四条理由都不成立 / 抹掉 span 后检测器立刻开火)转为常驻契约。
