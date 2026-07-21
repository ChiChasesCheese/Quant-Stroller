import { useQuery } from "@tanstack/react-query";
import { researchOsQueryOptions } from "../../api/client";
import { Badge } from "../../components/ui/badge";
import { Card, CardContent, CardHeader, CardTitle } from "../../components/ui/card";

const SECTION_CARD = "rounded-card border border-stripe-border shadow-stripe";
const SECTION_TITLE = "text-sm font-semibold text-stripe-slate";

export function ResearchOsPage() {
  const { data, isLoading, isError } = useQuery(researchOsQueryOptions());

  return (
    <div className="space-y-6">
      {isLoading && <p className="text-sm text-stripe-gray">加载中…(只读投影,离线)</p>}
      {isError && <p className="text-sm text-destructive">研究 OS 投影请求失败</p>}

      {data && (
        <>
          <Card className={SECTION_CARD}>
            <CardHeader className="flex flex-row items-center justify-between">
              <CardTitle className={SECTION_TITLE}>Triage 队列深度</CardTitle>
              <Badge variant="secondary">depth {data.triage.queue_depth}</Badge>
            </CardHeader>
            <CardContent className="space-y-2 text-sm text-stripe-slate/90">
              {data.triage.queue_depth === 0 && data.triage.raw_count === 0 ? (
                <p className="text-stripe-gray">空态 — 无 raw ideas / verdicts</p>
              ) : (
                <>
                  <p>
                    raw {data.triage.raw_count} · verdicts {data.triage.verdict_count} · pending{" "}
                    {data.triage.queue_depth}
                  </p>
                  <p className="text-[13px] text-stripe-gray">
                    decisions:{" "}
                    {Object.entries(data.triage.verdicts_by_decision)
                      .map(([k, n]) => `${k}=${n}`)
                      .join(" · ") || "—"}
                  </p>
                </>
              )}
            </CardContent>
          </Card>

          <Card className={SECTION_CARD}>
            <CardHeader className="flex flex-row items-center justify-between">
              <CardTitle className={SECTION_TITLE}>Jungle / Queue 最近跑</CardTitle>
              <Badge variant="outline">{data.recent_runs.length} runs</Badge>
            </CardHeader>
            <CardContent className="space-y-2 text-sm">
              {data.recent_runs.length === 0 ? (
                <p className="text-stripe-gray">空态 — 无 jungle JSON / aq_* ledger 行</p>
              ) : (
                <ul className="space-y-2">
                  {data.recent_runs.map((r) => (
                    <li
                      key={`${r.kind}-${r.label}-${r.family}`}
                      className="flex flex-wrap items-center gap-2 rounded-md border border-stripe-border px-3 py-2"
                    >
                      <Badge variant={r.kind === "jungle" ? "default" : "secondary"}>{r.kind}</Badge>
                      <span className="font-medium text-stripe-slate">{r.label}</span>
                      {r.family && <span className="text-stripe-gray">{r.family}</span>}
                      {r.verdict && (
                        <Badge variant={r.verdict === "PASS" ? "default" : "destructive"}>
                          {r.verdict}
                        </Badge>
                      )}
                      {(r.pass_count > 0 || r.reject_count > 0) && r.kind === "jungle" && (
                        <span className="text-[13px] text-stripe-gray">
                          pass {r.pass_count} · reject {r.reject_count}
                        </span>
                      )}
                    </li>
                  ))}
                </ul>
              )}
            </CardContent>
          </Card>

          <Card className={SECTION_CARD}>
            <CardHeader className="flex flex-row items-center justify-between">
              <CardTitle className={SECTION_TITLE}>Promote 漏斗</CardTitle>
              <Badge variant="secondary">{data.promote.candidates} candidates</Badge>
            </CardHeader>
            <CardContent className="space-y-2 text-sm text-stripe-slate/90">
              {data.promote.candidates === 0 ? (
                <p className="text-stripe-gray">空态 — ledger 无 family=promotion 行</p>
              ) : (
                <p>
                  research PASS {data.promote.research_pass} · REJECT {data.promote.research_reject} ·
                  confirmed {data.promote.confirmed}
                </p>
              )}
              <p className="text-[13px] text-stripe-gray">
                只读投影 — 不调用 promote / triage-apply / run_queue
              </p>
            </CardContent>
          </Card>
        </>
      )}
    </div>
  );
}
