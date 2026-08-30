## 2026-08-30 · ADR-0012 的反方向闸:票已关闭而探针仍 XFAIL 现在会红(qs-1kwa)

- **新增**:`quant.probes` 的**反方向**判据 —— `closed_bug_tickets()` +
  `ProbeShape.undeclared_claims` + gap kind `closed-still-red`。此前 ADR-0012 只守开票方向
  (open 的 bug 票必须有探针),**没有任何东西检查「票已关闭,而它的探针仍在 XFAIL」**。
  `xfail(strict=True)` 在缺陷仍在时是**通过**的,所以这个矛盾在 CI 上就是一行安静的绿:
  `qs-zadr` 凭一个躺在未合并分支上的 commit 被关掉,躺了 7 天没人发现。判据是**静态**的
  ——标记的存在本身就是证据:缺陷若已修好,XPASS 早就逼着把标记摘了。
- **新增**:具名豁免 `STANDING_RED_MARKER`(`"STANDING-RED"`)—— 写在 xfail 的 `reason` 里
  并跟上追踪票号,于是「故意留着的红」(如设计上的强制函数)变成一句 `rg` 得到、可审计的
  声明,而不再与「关了但没修」长得一模一样。写在注释里不算数,判据只读 `reason` 实参。
- **新增**:存量名册 `LEGACY_CLOSED_STILL_RED` —— 清点当日 **9 张** closed 缺陷票的探针仍在
  XFAIL(13 条主张):`qs-3dwd`(2)、`qs-g8ml`、`qs-pg3r`、`qs-pj1g`、`qs-q3dn`、`qs-sa5e`、
  `qs-shaj`(3)、`qs-t435`(2)、`qs-zzrq`。每条**带一句逐张读关票理由之后写下的分类**,
  这正是 qs-1kwa 要求的第一步:「有几张是真的假关票」现在说得出口。其中 `qs-t435` 的两条是
  **安全主张**(生产网关的价带 / 六个控制),`qs-g8ml`/`qs-pj1g`/`qs-t435` 的关票理由自称
  「探针 XPASS 转回归守卫」而探针仍 XFAIL —— 两者不可能同时为真。与 `LEGACY_UNPROBED_BUGS`
  同一条棘轮:**只能变短**,一条已不再红的条目会被闸自己报成 `stale-standing-red`。
  **不允许**把假关票改标 STANDING-RED 来消红。
- **诚实限制**:两条腿都可以只靠已提交镜像 `research/backlog/tickets.jsonl` 工作(云端 CI
  装不了 `bd`),但镜像陈旧在两个方向上的形状不同:`closed` 方向刚关的票晚一拍才响(**只漏
  不误**),而**刚重开**的票会给出一次假红——代价是跑一次 `scripts/refresh_ticket_mirror.sh`。
  两条腿读**同一次取数**,所以一张票不可能同时落进 open 与 closed 集(有用例钉住)。
- **追加(复审实测逼出来的)**:失败信息现在**说出这批票是谁答的**
  (`ticket_source()`:`bd(live…)` 或 `mirror(mtime …)`),并把「bd 与已提交镜像不一致」
  作为一个**独立可报的状态**打出来(`ticket_source_disagreement()`)。起因:`bd` 是**优先**源,
  而一台开发机的 bd 库可能停在会话开始那一刻 —— PR 合并后 bd 说某票还 open、镜像已说 closed,
  于是**同一棵干净的树**上带陈旧 bd 的人看到红、CI(只有镜像)看到绿(实测:去掉 PATH 里的
  bd,同样两个文件 71 passed;带陈旧 bd 则 2 failed)。两个方向的失效形状不同,都写进了代码
  注释与用例:**镜像陈旧 ⇒ 闸变瞎(只漏不误);live bd 陈旧 ⇒ 闸假红,而且陈旧的源赢过新鲜的
  源**——后者更坏,因为红的原因不在树里,而信息里原本没有一句能让人看出这一点。
  分歧只**报**不**判**:让它变成失败会让每个 bd 稍旧的人一片红,那是用一个更烦的假红换掉
  一个假红。三条阳性对照钉住不误报:两源一致时静默、没有 bd(CI)时恒空、失败文本自带取数口。
