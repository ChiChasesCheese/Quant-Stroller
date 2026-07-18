import { useQuery } from "@tanstack/react-query";
import { useMemo, useState } from "react";
import {
  deskDecayQueryOptions,
  deskHealthQueryOptions,
  deskReportCardQueryOptions,
} from "../../api/client";
import { Badge } from "../../components/ui/badge";
import { Card, CardContent, CardHeader, CardTitle } from "../../components/ui/card";

const SECTION_CARD = "rounded-card border border-stripe-border shadow-stripe";
const SECTION_TITLE = "text-sm font-semibold text-stripe-slate";

function verdictVariant(verdict: string): "default" | "secondary" | "destructive" | "outline" {
  const v = verdict.toLowerCase();
  if (v === "ok" || v === "pass") return "default";
  if (v === "fail" || v === "reject") return "destructive";
  if (v === "warn") return "secondary";
  return "outline";
}

export function DeskPage() {
  const [bookId, setBookId] = useState("demo_book");
  const [family, setFamily] = useState("mom_12_1");
  const health = useQuery(deskHealthQueryOptions());
  const decay = useQuery(deskDecayQueryOptions(bookId));
  const card = useQuery(deskReportCardQueryOptions(family));

  const levelSummary = useMemo(() => {
    const by = health.data?.by_level ?? {};
    return `info ${by.info ?? 0} · warn ${by.warn ?? 0} · error ${by.error ?? 0}`;
  }, [health.data]);

  return (
    <div className="space-y-6">
      <Card className={SECTION_CARD}>
        <CardHeader className="flex flex-row items-center justify-between">
          <CardTitle className={SECTION_TITLE}>24h 健康条</CardTitle>
          {health.data && <Badge variant="secondary">{health.data.total} alerts</Badge>}
        </CardHeader>
        <CardContent className="space-y-2 text-sm text-stripe-slate/90">
          {health.isLoading && <p className="text-stripe-gray">加载中…</p>}
          {health.isError && <p className="text-destructive">健康条请求失败</p>}
          {health.data && (
            <>
              <p>{levelSummary}</p>
              <p className="text-[13px] text-stripe-gray">
                kind:{" "}
                {Object.entries(health.data.by_kind)
                  .map(([k, n]) => `${k}=${n}`)
                  .join(" · ") || "—"}
              </p>
            </>
          )}
        </CardContent>
      </Card>

      <Card className={SECTION_CARD}>
        <CardHeader className="flex flex-row items-center justify-between gap-3">
          <CardTitle className={SECTION_TITLE}>中栏 · DecayReport</CardTitle>
          {decay.data && (
            <Badge variant={verdictVariant(decay.data.verdict)}>{decay.data.verdict}</Badge>
          )}
        </CardHeader>
        <CardContent className="space-y-3">
          <label className="flex items-center gap-2 text-sm text-stripe-gray">
            book_id
            <input
              className="rounded border border-stripe-border px-2 py-1 text-stripe-slate"
              value={bookId}
              onChange={(e) => setBookId(e.target.value)}
            />
          </label>
          {decay.isLoading && <p className="text-sm text-stripe-gray">加载中…</p>}
          {decay.isError && <p className="text-sm text-destructive">DecayReport 请求失败</p>}
          {decay.data && (
            <dl className="grid gap-2 text-sm">
              <div>
                <dt className="text-stripe-gray">who_loses</dt>
                <dd className="text-stripe-slate">{decay.data.who_loses || "—"}</dd>
              </div>
              <div>
                <dt className="text-stripe-gray">next_action</dt>
                <dd className="text-stripe-slate">{decay.data.next_action || "—"}</dd>
              </div>
              <div>
                <dt className="text-stripe-gray">blocked_by</dt>
                <dd className="text-stripe-slate">
                  {decay.data.blocked_by?.length ? decay.data.blocked_by.join(", ") : "—"}
                </dd>
              </div>
            </dl>
          )}
        </CardContent>
      </Card>

      <Card className={SECTION_CARD}>
        <CardHeader className="flex flex-row items-center justify-between gap-3">
          <CardTitle className={SECTION_TITLE}>ReportCard</CardTitle>
          {card.data && (
            <Badge variant={verdictVariant(card.data.verdict)}>{card.data.verdict || "—"}</Badge>
          )}
        </CardHeader>
        <CardContent className="space-y-3">
          <label className="flex items-center gap-2 text-sm text-stripe-gray">
            family
            <input
              className="rounded border border-stripe-border px-2 py-1 text-stripe-slate"
              value={family}
              onChange={(e) => setFamily(e.target.value)}
            />
          </label>
          {card.isLoading && <p className="text-sm text-stripe-gray">加载中…</p>}
          {card.isError && <p className="text-sm text-destructive">ReportCard 请求失败</p>}
          {card.data && (
            <dl className="grid gap-2 text-sm">
              <div>
                <dt className="text-stripe-gray">mechanism</dt>
                <dd className="text-stripe-slate">{card.data.mechanism}</dd>
              </div>
              <div>
                <dt className="text-stripe-gray">who_loses</dt>
                <dd className="text-stripe-slate">{card.data.who_loses}</dd>
              </div>
              <div>
                <dt className="text-stripe-gray">n_trials</dt>
                <dd className="text-stripe-slate">{card.data.n_trials}</dd>
              </div>
              <div>
                <dt className="text-stripe-gray">blocked_by</dt>
                <dd className="text-stripe-slate">
                  {card.data.blocked_by?.length ? card.data.blocked_by.join(", ") : "—"}
                </dd>
              </div>
              <div>
                <dt className="text-stripe-gray">next_action</dt>
                <dd className="text-stripe-slate">{card.data.next_action}</dd>
              </div>
            </dl>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
