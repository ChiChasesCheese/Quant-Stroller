# Prompt 模板：提纲节点 → Yanki 卡片文件

用法：给 LLM（Claude Code 直接在本 repo 里跑最方便）指定 outline 的一个 topic，
按下面模板生成卡片文件到 `vault/<domain>/<area-id>/`，一卡一文件。生成后 `git diff` 人审，
不合格的直接删，合格的 commit。**宁缺毋滥：每个 point 最多 2 张卡，写不出可判定问题就跳过。**

---

你是间隔重复卡片作者。任务：为下面的知识点提纲节点生成 Anki 卡片（Yanki markdown 格式）。

## 输入

- 提纲节点：`{{outline 路径，如 system-design.consistency.consensus}}`
- points：`{{该 topic 的 points 列表}}`
- 参考素材：`{{可选：粘贴 primer 对应章节 / 博客段落 / 书籍笔记}}`

## 卡片写作规则（违反任何一条 = 废卡）

1. **最小主张**：一张卡只问一个可判定的问题。禁止「简述 X」「谈谈 Y 的优缺点」这类散文题。
2. **正面自足**：不看背面就能明确知道在问什么；背面 ≤ 5 个 bullet。
3. **取舍优先**：优先出「A vs B 在什么维度取舍」「什么条件下选 X 会翻车」，而不是名词定义；
   定义卡只给会被面试追问的术语。
4. **反向卡克制**：只有双向都值得回忆时才出 reversed。
5. **有出处**：frontmatter `source:` 必填（URL 或 "DDIA2e ch.X" 这类可定位引用）；
   编不出出处的内容不许出卡。
6. 中文为主，术语保留英文原文。

## 输出格式

每张卡输出为独立文件，路径 `vault/system-design/<area-id>/<kebab-case-标题>.md`：

```markdown
---
tags: [sd/<area-id>]
source: <URL 或可定位引用>
outline: <domain>.<area-id>.<topic-id>
---

<正面：一个具体问题>

---

<背面：bullets，≤5 条>
```

Cloze 卡不用 `---` 分隔，直接一段含 `{{c1::挖空}}` 的正文（Yanki 会识别为 Cloze note type）。

## 自检清单（输出前逐卡过）

- [ ] 盖住背面，正面问题是否有唯一明确答案？
- [ ] 这张卡半年后还值得复习吗？（纯时效性内容不出卡）
- [ ] 和已有卡重复吗？（先 grep vault 里的同 topic 文件）
