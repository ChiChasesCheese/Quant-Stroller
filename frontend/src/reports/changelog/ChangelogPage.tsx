import { useQuery } from "@tanstack/react-query";
import { changelogQueryOptions } from "../../api/client";
import { MarkdownView } from "../../components/MarkdownView";
import { Card, CardContent } from "../../components/ui/card";

const SECTION_CARD = "rounded-card border border-stripe-border shadow-stripe";

export function ChangelogPage() {
  const { data, isLoading, isError } = useQuery(changelogQueryOptions());

  return (
    <div className="mx-auto max-w-3xl space-y-6">
      {isLoading && <p className="text-sm text-stripe-gray">加载中…</p>}
      {isError && <p className="text-sm text-destructive">请求失败。后端起了吗?</p>}

      {data &&
        (data.present ? (
          <Card className={SECTION_CARD}>
            <CardContent className="space-y-3">
              <p className="text-[13px] text-stripe-gray">
                同步自 committed `docs/changelog.md`(能力与基础设施演进的单一事实来源);
                带内链的完整版见文档站 changelog 页。
              </p>
              <MarkdownView markdown={data.markdown} />
            </CardContent>
          </Card>
        ) : (
          <p className="text-sm text-stripe-gray">
            docs/changelog.md 不在此部署里——见文档站 changelog 页。
          </p>
        ))}
    </div>
  );
}
