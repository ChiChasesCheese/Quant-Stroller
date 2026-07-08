const DOCS_SITE = "https://quant-stroller-2-the-moon.scofieldacreep.workers.dev/";

const LINKS = [
  { href: DOCS_SITE, label: "文档站", desc: "概念/深度/工程全站(mkdocs)" },
  {
    href: `${DOCS_SITE}architecture/module-graph/`,
    label: "模块依赖图",
    desc: "tier 分组 mermaid + 源码链接表",
  },
  {
    href: `${DOCS_SITE}reference/api/`,
    label: "API reference",
    desc: "四大 ABC / run_experiment / reports(docstring 自动生成)",
  },
  {
    href: "https://deepwiki.com/ChiChasesCheese/Quant-Stroller",
    label: "DeepWiki",
    desc: "LLM 生成的交互式 codebase wiki",
  },
];

export function ArchitecturePage() {
  return (
    <div style={{ display: "flex", flexDirection: "column", height: "100%" }}>
      <h1 style={{ fontSize: 20 }}>架构 / API 文档</h1>

      <div style={{ display: "flex", gap: 12, flexWrap: "wrap", margin: "8px 0 16px" }}>
        {LINKS.map((l) => (
          <a
            key={l.href}
            href={l.href}
            target="_blank"
            rel="noreferrer"
            style={{
              border: "1px solid #e5e7eb",
              borderRadius: 8,
              padding: "10px 14px",
              minWidth: 160,
              textDecoration: "none",
              color: "inherit",
            }}
          >
            <div style={{ fontWeight: 600 }}>{l.label} ↗</div>
            <div style={{ fontSize: 12, color: "#6b7280" }}>{l.desc}</div>
          </a>
        ))}
      </div>

      <h3 style={{ margin: "0 0 8px" }}>REST API(Scalar,可直接 try-it)</h3>
      <iframe
        title="API 文档(Scalar)"
        src="/api/docs"
        style={{
          flex: 1,
          minHeight: 560,
          width: "100%",
          border: "1px solid #e5e7eb",
          borderRadius: 8,
        }}
      />
    </div>
  );
}
