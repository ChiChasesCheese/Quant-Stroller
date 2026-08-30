## 2026-08-02 · survivorship 判据看「最后一根成交过的 bar」+ 退役读盘清零(qs-g8ml / qs-q3dn,#629)

- **修复(qs-g8ml)**:`audit_universe` 的 survivorship 判据由「最后一行的日期」改为
  `_last_traded_ts`——**最后一根真正成交过的 bar**(volume 缺失回落 close;两列都无则该票
  不携带信息,排除而非以最后一行日期混入)。fornax 的 cn_stock 档案把每个价格文件填充到完整
  日历(退市后纯 NaN),旧判据因此**恒为 WARN**:量的是填充策略,不是宇宙构成。
  一个恒亮的检查既不能证明有偏也不能证伪,长期存在只会训练读者忽略它。这是已撤回的
  qs-ge8a 留下的残渣 —— 那条主张之所以被撤回,正因为 `max(date)` 在填充档案上永远答不对。
- **修复(qs-q3dn)**:34 处指向退役 `market_data` 根的活读盘全部改为
  `resolve_baseline_root()` / `baseline_close_panel()`;新增 `baseline_ohlcv_panels()`
  覆盖九个需要 open/high/low/volume 的脚本(否则它们只能再手抄一遍循环)。
- **等价性是先验证再替换的**:退役目录里的 90 个名字与 `config/baseline_universe.yaml`
  **逐字一致**(diff 为空),所以 27 个 `iterdir` 脚本的替换是等价的;而 7 个硬编码 15/20 名
  宇宙的脚本**保留自己的子集**(`_baseline_subset`,缺名 `RuntimeError` 大声失败)——
  把它们换成整个 90 名基线会**静默改变这些实验测的是什么**,那正是本轮一直在消灭的错误类型。
- **探针判据收紧过一次**:原判据查「文件里出现该路径字符串」,于是**解释迁移的注释本身**
  会让它永远红。改为查可执行读盘模式,并补了一条对照证明收紧后仍抓得到真读盘、放得过纯注释。
  **判据量的必须是行为,不是措辞。**
