import { useQuery } from "@tanstack/react-query";
import { findingsQueryOptions } from "../../api/client";
import { DataTable } from "../../components/DataTable";
import { MarkdownView } from "../../components/MarkdownView";

export function FindingsPage() {
  const { data, isLoading, isError } = useQuery(findingsQueryOptions());

  return (
    <div>
      <h1 style={{ fontSize: 20 }}>研究结论</h1>
      <p style={{ color: "#6b7280" }}>
        诚实研究记录(全部穿过双闸;数字是 purged/embargo OOS、net of cost)
      </p>

      {isLoading && <p>加载中…</p>}
      {isError && <p style={{ color: "#dc2626" }}>请求失败。后端起了吗?</p>}

      {data && (
        <>
          <DataTable columns={data.table.columns} rows={data.table.rows} />
          <div style={{ marginTop: 16 }}>
            <MarkdownView markdown={data.notes_md} />
          </div>
        </>
      )}
    </div>
  );
}
