import { useQuery } from "@tanstack/react-query";
import { findingsQueryOptions } from "../../api/client";
import { DataTable } from "../../components/DataTable";
import { MarkdownView } from "../../components/MarkdownView";
import { Card, CardContent, CardFooter } from "../../components/ui/card";

const SECTION_CARD = "rounded-card border border-stripe-border shadow-stripe";

export function FindingsPage() {
  const { data, isLoading, isError } = useQuery(findingsQueryOptions());

  return (
    <div className="space-y-6">
      <p className="text-sm text-stripe-gray">
        诚实研究记录(全部穿过双闸;数字是 purged/embargo OOS、net of cost)
      </p>

      {isLoading && <p className="text-sm text-stripe-gray">加载中…</p>}
      {isError && <p className="text-sm text-destructive">请求失败。后端起了吗?</p>}

      {data && (
        <Card className={SECTION_CARD}>
          <CardContent className="overflow-x-auto">
            <DataTable columns={data.table.columns} rows={data.table.rows} />
          </CardContent>
          <CardFooter className="block">
            <MarkdownView markdown={data.notes_md} />
          </CardFooter>
        </Card>
      )}
    </div>
  );
}
