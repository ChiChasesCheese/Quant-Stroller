## 2026-08-16 · scout 社交源退休:social.py / `scout-post` / `SocialPost` 删除,抖音适配器保留(qs-6yyk.7,#682)

- **变更(收缩 epic qs-6yyk)**:删除 `quant.scout.social`(小红书 SSR + fxtwitter 抓取,232 行)、
  CLI `quant scout-post`、模型 `SocialPost`、`RawIdea.from_social`(仅测试引用)及其测试
  `tests/scout/test_scout_social.py`(185 行);`quant.scout.__init__` 不再导出上述名字。依据是
  审计 S2 的事件日志聚合:`research/ideas/raw` 146 条 raw idea → arxiv 124 / github 19 / video 3 /
  **social 0**;ADR-0005 把 scout 定义为「事件日志 + agent 复审」而非多源框架,零转化源退休。
  历史叙事(`docs/changelog.md` 2026-07-13 条目)保留不改。
- **保留(用户裁决,收窄自首版 PR)**:抖音适配器 `quant.scout.douyin` / `DouyinVideo` /
  `DouyinClient` / `douyin_transcript` **不删** —— 它是视频管线的入口能力(未来研究抖音视频算法
  思路),不是零产出的「源」;去留归 qs-6yyk.26 视频线裁决。视频线(`video.py` / `video_pipeline` /
  `video_store` / `scout-video` / `video-insights`)与 arxiv / github 源同样原样。pyproject 无社交
  专属 extra(`httpx` 是核心依赖),故无依赖可删。
- **兼容**:`RawIdea.source` 仍是自由字符串,历史事件日志里若出现已退休源(`xhs`/`x`)照常读回,
  不做枚举拒收 —— 探针 `tests/probes/test_qs_6yyk_7.py` 钉住这一点,并以 `find_spec("quant.scout.social")
  is None` / `quant --help` 无 `scout-post` 为主判据、以 sources/triage/douyin 可 import +
  `scout`/`insights` 仍在 help 里为阳性对照。CLI help 金样重生成:`N_ROOT_ENTRIES` 38→37、
  `N_HELP_SCREENS` 44→43。

PR link: #682
