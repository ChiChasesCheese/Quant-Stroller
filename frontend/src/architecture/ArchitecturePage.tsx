import { BookOpen, Code2, ExternalLink, Network, Sparkles } from "lucide-react";
import { Card, CardContent, CardHeader, CardTitle } from "../components/ui/card";
import { cn } from "../lib/utils";

const DOCS_SITE = "https://quant-stroller-2-the-moon.scofieldacreep.workers.dev/";

const LINKS = [
  { href: DOCS_SITE, label: "文档站", desc: "概念/深度/工程全站(mkdocs)", icon: BookOpen },
  {
    href: `${DOCS_SITE}architecture/module-graph/`,
    label: "模块依赖图",
    desc: "tier 分组 mermaid + 源码链接表",
    icon: Network,
  },
  {
    href: `${DOCS_SITE}reference/api/`,
    label: "API reference",
    desc: "四大 ABC / run_experiment / reports(docstring 自动生成)",
    icon: Code2,
  },
  {
    href: "https://deepwiki.com/ChiChasesCheese/Quant-Stroller",
    label: "DeepWiki",
    desc: "LLM 生成的交互式 codebase wiki",
    icon: Sparkles,
  },
];

const SECTION_CARD = "rounded-card border border-stripe-border shadow-stripe";
const SECTION_TITLE = "text-sm font-semibold text-stripe-slate";

/** Doc-site link cards + the live Scalar API console (embedded, try-it-ready). */
export function ArchitecturePage() {
  return (
    <div className="flex h-full flex-col gap-4">
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
        {LINKS.map((l) => (
          <a
            key={l.href}
            href={l.href}
            target="_blank"
            rel="noreferrer"
            className={cn(
              SECTION_CARD,
              "block bg-white p-4 transition-all duration-200 ease-in-out hover:-translate-y-0.5 hover:shadow-md",
            )}
          >
            <div className="flex items-center gap-2 text-sm font-semibold text-stripe-slate">
              <l.icon className="size-4 shrink-0 text-stripe-blurple" />
              {l.label}
              <ExternalLink className="size-3.5 shrink-0 text-stripe-gray" />
            </div>
            <div className="mt-1 text-xs text-stripe-gray">{l.desc}</div>
          </a>
        ))}
      </div>

      <Card className={cn(SECTION_CARD, "flex flex-1 flex-col overflow-hidden")}>
        <CardHeader>
          <CardTitle className={SECTION_TITLE}>REST API(Scalar,可直接 try-it)</CardTitle>
        </CardHeader>
        <CardContent className="flex flex-1 flex-col p-0">
          <iframe
            title="API 文档(Scalar)"
            src="/api/docs"
            className="min-h-[560px] w-full flex-1 border-0"
          />
        </CardContent>
      </Card>
    </div>
  );
}
