import { useQuery } from "@tanstack/react-query";
import { changelogQueryOptions } from "../../api/client";
import { MarkdownView } from "../../components/MarkdownView";

export function ChangelogPage() {
  const { data, isLoading, isError } = useQuery(changelogQueryOptions());

  return (
    <div>
      <h1 style={{ fontSize: 20 }}>更新日志</h1>

      {isLoading && <p>加载中…</p>}
      {isError && <p style={{ color: "#dc2626" }}>请求失败。后端起了吗?</p>}

      {data && (
        <>
          {data.present ? (
            <>
              <p style={{ color: "#6b7280", fontSize: 13 }}>
                同步自 committed `docs/changelog.md`(能力与基础设施演进的单一事实来源);
                带内链的完整版见文档站 changelog 页。
              </p>
              <MarkdownView markdown={data.markdown} />
            </>
          ) : (
            <p style={{ color: "#6b7280" }}>docs/changelog.md 不在此部署里——见文档站 changelog 页。</p>
          )}
        </>
      )}
    </div>
  );
}
