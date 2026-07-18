import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useMemo, useState } from "react";
import { fileInsightTicket, insightsQueryOptions } from "../../api/client";
import { Badge } from "../../components/ui/badge";
import { Card, CardContent, CardHeader, CardTitle } from "../../components/ui/card";

const SECTION_CARD = "rounded-card border border-stripe-border shadow-stripe";
const SECTION_TITLE = "text-sm font-semibold text-stripe-slate";

const TIER_LABEL: Record<number, string> = {
  1: "tier 1 · 高价值(数据轴 / 容量角落 / 结构窗口)",
  2: "tier 2 · 次级信号(谁知道什么 / 执行层)",
  3: "tier 3 · 公式空间(存档,发表即衰减)",
};
const TIER_BADGE: Record<number, string> = {
  1: "bg-emerald-100 text-emerald-800",
  2: "bg-amber-100 text-amber-800",
  3: "bg-stripe-bg text-stripe-gray",
};

type Row = (string | number | boolean | null)[];

export function InsightsPage() {
  const queryClient = useQueryClient();
  const { data, isLoading, isError } = useQuery(insightsQueryOptions());
  const [day, setDay] = useState<string | null>(null);
  const ticketMutation = useMutation({
    mutationFn: (input: Parameters<typeof fileInsightTicket>[0]) => fileInsightTicket(input),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["insights"] }),
  });

  const columns = data?.table.columns ?? [];
  const idx = useMemo(
    () => Object.fromEntries(columns.map((c, i) => [c, i])) as Record<string, number>,
    [columns],
  );
  const rows = useMemo(() => (data?.table.rows ?? []) as Row[], [data]);
  const selectedDay = day ?? data?.days[0] ?? null;
  const dayRows = useMemo(
    () => rows.filter((r) => String(r[idx.date]) === selectedDay),
    [rows, idx, selectedDay],
  );
  const byTier = useMemo(() => {
    const groups: Record<number, Row[]> = { 1: [], 2: [], 3: [] };
    for (const r of dayRows) groups[Number(r[idx.tier])]?.push(r);
    return groups;
  }, [dayRows, idx]);

  return (
    <div className="space-y-6">
      {isLoading && <p className="text-sm text-stripe-gray">加载中…(committed 归档,离线)</p>}
      {isError && <p className="text-sm text-destructive">请求失败。后端起了吗?</p>}

      {data && (
        <>
          <Card className={SECTION_CARD}>
            <CardHeader>
              <CardTitle className={SECTION_TITLE}>
                方法论:edge 在哪找(分档 = 搜索预算的定价,编码于 quant.scout.insights)
              </CardTitle>
            </CardHeader>
            <CardContent className="grid gap-3 md:grid-cols-2">
              {data.categories.map((c) => (
                <div key={c.key} className="rounded-md border border-stripe-border p-3">
                  <div className="mb-1 flex items-center gap-2">
                    <span className={`rounded px-1.5 py-0.5 text-xs ${TIER_BADGE[c.tier]}`}>
                      tier {c.tier}
                    </span>
                    <span className="text-sm font-medium text-stripe-slate">{c.label}</span>
                  </div>
                  <p className="text-[13px] text-stripe-slate">找什么:{c.what_to_look_for}</p>
                  <p className="text-[13px] text-stripe-gray">为什么:{c.rationale}</p>
                </div>
              ))}
            </CardContent>
          </Card>

          <div className="flex flex-wrap items-center gap-2">
            <span className="text-[13px] text-stripe-gray">按日检查:</span>
            {data.days.map((d) => (
              <button
                key={d}
                type="button"
                onClick={() => setDay(d)}
                className={`rounded-md border px-2 py-1 text-[13px] transition-colors ${
                  d === selectedDay
                    ? "border-stripe-slate bg-stripe-bg text-stripe-slate"
                    : "border-stripe-border text-stripe-gray hover:text-stripe-slate"
                }`}
              >
                {d}
              </button>
            ))}
            {data.days.length === 0 && (
              <span className="text-[13px] text-stripe-gray">
                尚无归档 —— 跑 `uv run quant insights` 生成当日洞见。
              </span>
            )}
          </div>

          {[1, 2, 3].map((tier) => (
            <Card key={tier} className={SECTION_CARD}>
              <CardHeader className="flex flex-row items-center justify-between">
                <CardTitle className={SECTION_TITLE}>{TIER_LABEL[tier]}</CardTitle>
                <Badge variant="secondary">{byTier[tier].length}</Badge>
              </CardHeader>
              <CardContent className="space-y-3">
                {byTier[tier].length === 0 && (
                  <p className="text-[13px] text-stripe-gray">当日无此档条目。</p>
                )}
                {byTier[tier].map((r) => {
                  const origin = String(r[idx.origin] ?? "");
                  const title = String(r[idx.title] ?? "");
                  const nextAction =
                    idx.next_action === undefined ? "" : String(r[idx.next_action] ?? "");
                  const ticketId =
                    idx.ticket_id === undefined ? "" : String(r[idx.ticket_id] ?? "");
                  const canFileTicket = origin === "curated" && nextAction.length > 0;

                  return (
                    <div key={title} className="rounded-md border border-stripe-border p-3">
                      <div className="mb-1 flex flex-wrap items-center gap-2">
                        <Badge variant="outline">{String(r[idx.category])}</Badge>
                        <Badge variant={origin === "curated" ? "default" : "secondary"}>
                          {origin}
                        </Badge>
                        <a
                          href={String(r[idx.source])}
                          target="_blank"
                          rel="noreferrer"
                          className="text-[13px] text-stripe-gray underline-offset-2 hover:underline"
                        >
                          来源
                        </a>
                      </div>
                      <p className="text-sm font-medium text-stripe-slate">{title}</p>
                      {r[idx.body] ? (
                        <p className="text-[13px] text-stripe-gray">{String(r[idx.body])}</p>
                      ) : null}
                      {canFileTicket ? (
                        <div className="mt-2 flex flex-wrap items-center gap-2 rounded-md bg-stripe-bg p-2 text-[13px]">
                          <span className="font-medium text-stripe-slate">下一步</span>
                          <span className="text-stripe-gray">{nextAction}</span>
                          <button
                            type="button"
                            disabled={ticketMutation.isPending || ticketId.length > 0}
                            onClick={() =>
                              ticketMutation.mutate({
                                date: String(r[idx.date] ?? ""),
                                origin,
                                title,
                                source: String(r[idx.source] ?? ""),
                              })
                            }
                            className="ml-auto rounded-md border border-stripe-border px-2 py-1 text-[13px] text-stripe-slate transition-colors hover:bg-white disabled:cursor-not-allowed disabled:opacity-60"
                          >
                            {ticketId ? `已建票 ${ticketId}` : "建票"}
                          </button>
                        </div>
                      ) : null}
                    </div>
                  );
                })}
                {ticketMutation.isError ? (
                  <p className="text-[13px] text-destructive">建票失败,请检查后端日志。</p>
                ) : null}
              </CardContent>
            </Card>
          ))}
        </>
      )}
    </div>
  );
}
