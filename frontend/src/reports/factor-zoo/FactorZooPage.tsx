import { useQuery } from "@tanstack/react-query";
import { useEffect, useMemo, useState } from "react";
import { factorCatalogQueryOptions } from "../../api/client";
import { DataTable } from "../../components/DataTable";
import { MultiSelect } from "../../components/MultiSelect";
import { Badge } from "../../components/ui/badge";
import { Button } from "../../components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "../../components/ui/card";

const SECTION_CARD = "rounded-card border border-stripe-border shadow-stripe";
const SECTION_TITLE = "text-sm font-semibold text-stripe-slate";
// All data is reachable by paging, but only 200 rows are mounted in the DOM at a time
// (rendering 2000+ rows x 17 columns at once would lag)
const PAGE_SIZE = 200;

type Row = (string | number | boolean | null)[];

// Comma-joined cell (tags/markets) -> distinct option list across all rows.
function uniqueParts(rows: Row[], idx: number): string[] {
  const set = new Set<string>();
  for (const row of rows) {
    for (const part of String(row[idx] ?? "").split(",")) {
      if (part) set.add(part);
    }
  }
  return [...set].sort();
}

export function FactorZooPage() {
  const { data, isLoading, isError } = useQuery(factorCatalogQueryOptions());
  const [search, setSearch] = useState("");
  const [origins, setOrigins] = useState<string[] | null>(null);
  const [tags, setTags] = useState<string[] | null>(null);
  const [statuses, setStatuses] = useState<string[] | null>(null);
  const [page, setPage] = useState(0);

  const columns = data?.table.columns ?? [];
  const rows = useMemo(() => (data?.table.rows ?? []) as Row[], [data]);
  const idx = useMemo(
    () => Object.fromEntries(columns.map((c, i) => [c, i])) as Record<string, number>,
    [columns],
  );

  const originOptions = useMemo(() => uniqueParts(rows, idx.origin ?? -1), [rows, idx]);
  const tagOptions = useMemo(() => uniqueParts(rows, idx.tags ?? -1), [rows, idx]);
  const statusOptions = useMemo(() => uniqueParts(rows, idx.status ?? -1), [rows, idx]);

  const selOrigins = origins ?? originOptions;
  const selTags = tags ?? tagOptions;
  const selStatuses = statuses ?? statusOptions;

  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase();
    return rows.filter((row) => {
      if (!selOrigins.includes(String(row[idx.origin]))) return false;
      if (!selStatuses.includes(String(row[idx.status]))) return false;
      const rowTags = String(row[idx.tags] ?? "")
        .split(",")
        .filter(Boolean);
      // untagged rows survive the tag filter unless the user narrowed it explicitly
      if (rowTags.length > 0 && !rowTags.some((t) => selTags.includes(t))) return false;
      if (tags !== null && rowTags.length === 0) return false;
      if (q) {
        const hay =
          `${row[idx.id]} ${row[idx.name]} ${row[idx.family]} ${row[idx.formula]}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });
  }, [rows, idx, selOrigins, selStatuses, selTags, tags, search]);

  // Any filter change returns to the first page so we never sit on an out-of-range page
  // biome-ignore lint/correctness/useExhaustiveDependencies: depending on filtered's length is enough
  useEffect(() => {
    setPage(0);
  }, [filtered.length]);

  const nPages = Math.max(1, Math.ceil(filtered.length / PAGE_SIZE));
  const pageRows = filtered.slice(page * PAGE_SIZE, (page + 1) * PAGE_SIZE);

  function downloadCsv() {
    const esc = (v: string | number | boolean | null) => {
      const s = v === null ? "" : String(v);
      return /[",\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
    };
    const lines = [columns.map(esc).join(","), ...filtered.map((r) => r.map(esc).join(","))];
    const blob = new Blob([lines.join("\n")], { type: "text/csv;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = "factor-catalog.csv";
    a.click();
    URL.revokeObjectURL(url);
  }

  return (
    <div className="space-y-6">
      {isLoading && <p className="text-sm text-stripe-gray">加载中…(committed 账本,离线)</p>}
      {isError && <p className="text-sm text-destructive">请求失败。后端起了吗?</p>}

      {data && (
        <>
          <div className="flex flex-wrap items-center gap-2">
            <Badge variant="secondary">全库 {data.counts.total}</Badge>
            <Badge variant="secondary">已过闸 {data.counts.tested}</Badge>
            <Badge variant="secondary">PASS {data.counts.passes}</Badge>
            {Object.entries(data.counts.origins).map(([origin, n]) => (
              <Badge key={origin} variant="outline">
                {origin} {n}
              </Badge>
            ))}
          </div>

          {Object.keys(data.skipped_sources).length > 0 && (
            <p className="text-[13px] text-amber-600">
              本机未加载的源:
              {Object.entries(data.skipped_sources)
                .map(([src, why]) => ` ${src}(${why})`)
                .join(" · ")}
            </p>
          )}

          <Card className={SECTION_CARD}>
            <CardHeader>
              <CardTitle className={SECTION_TITLE}>筛选</CardTitle>
            </CardHeader>
            <CardContent className="space-y-3">
              <input
                type="search"
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                placeholder="搜索 id / 名称 / 族 / 公式…"
                aria-label="搜索因子"
                className="w-full rounded-md border border-stripe-border px-3 py-1.5 text-sm text-stripe-slate outline-none focus:border-stripe-slate"
              />
              <MultiSelect
                label="来源"
                options={originOptions}
                selected={selOrigins}
                onChange={setOrigins}
              />
              <MultiSelect
                label="风格标签"
                options={tagOptions}
                selected={selTags}
                onChange={setTags}
              />
              <MultiSelect
                label="闸门状态"
                options={statusOptions}
                selected={selStatuses}
                onChange={setStatuses}
              />
            </CardContent>
          </Card>

          <Card className={SECTION_CARD}>
            <CardHeader className="flex flex-row items-center justify-between">
              <CardTitle className={SECTION_TITLE}>
                因子全量表(公式 / 出处 / license / 闸门判决,逐列可排序)
              </CardTitle>
              <div className="flex items-center gap-2">
                <Button variant="outline" size="sm" onClick={downloadCsv}>
                  下载 CSV
                </Button>
                <Badge variant="secondary">{filtered.length}</Badge>
              </div>
            </CardHeader>
            <CardContent className="space-y-3 overflow-x-auto">
              <DataTable columns={columns} rows={pageRows} />
              {nPages > 1 && (
                <div className="flex items-center gap-3">
                  <Button
                    variant="outline"
                    size="sm"
                    disabled={page === 0}
                    onClick={() => setPage((p) => Math.max(0, p - 1))}
                  >
                    上一页
                  </Button>
                  <span className="text-[13px] text-stripe-gray">
                    第 {page + 1} / {nPages} 页(每页 {PAGE_SIZE} 行)
                  </span>
                  <Button
                    variant="outline"
                    size="sm"
                    disabled={page >= nPages - 1}
                    onClick={() => setPage((p) => Math.min(nPages - 1, p + 1))}
                  >
                    下一页
                  </Button>
                </div>
              )}
            </CardContent>
          </Card>

          <p className="text-[13px] text-stripe-gray">
            status=untested 表示尚未进 run_experiment 闸门;判决行来自 committed ledger(按族取最高
            Sharpe 的一次**候选** run,与记分板同一条判据)。status=UNDECLARED 表示这个方向跑过、但没有
            一行申报自己是候选臂(`arm` 空 = 未申报),所以它没有可报的成绩 —— 不是「没测过」。
          </p>
        </>
      )}
    </div>
  );
}
