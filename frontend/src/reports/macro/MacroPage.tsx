import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { macroQueryOptions } from "../../api/client";
import { MultiSelect } from "../../components/MultiSelect";
import { TimeSeriesChart } from "../../components/TimeSeriesChart";
import { Card, CardContent, CardHeader, CardTitle } from "../../components/ui/card";

const DEFAULT_SERIES = ["VIX", "UST10Y", "UST3M"];

const SECTION_CARD = "rounded-card border border-stripe-border shadow-stripe";
const SECTION_TITLE = "text-sm font-semibold text-stripe-slate";

export function MacroPage() {
  const [selected, setSelected] = useState<string[]>(DEFAULT_SERIES);
  const { data, isLoading, isError } = useQuery(macroQueryOptions({ series: selected }));

  return (
    <div className="space-y-6">
      <Card className={SECTION_CARD}>
        <CardContent>
          <MultiSelect
            label="系列"
            options={data?.available ?? DEFAULT_SERIES}
            selected={selected}
            onChange={setSelected}
          />
        </CardContent>
      </Card>

      {isLoading && <p className="text-sm text-stripe-gray">计算中…(committed 基线,离线)</p>}
      {isError && <p className="text-sm text-destructive">请求失败。后端起了吗?</p>}

      {data && (
        <>
          {Object.keys(data.panel.series).length === 0 ? (
            <p className="text-sm text-stripe-gray">选择至少一个系列以查看图表。</p>
          ) : (
            <Card className={SECTION_CARD}>
              <CardHeader>
                <CardTitle className={SECTION_TITLE}>宏观系列</CardTitle>
              </CardHeader>
              <CardContent>
                <TimeSeriesChart frame={data.panel} />
              </CardContent>
            </Card>
          )}

          {data.term_spread && (
            <Card className={SECTION_CARD}>
              <CardHeader>
                <CardTitle className={SECTION_TITLE}>期限利差 (UST10Y − UST3M)</CardTitle>
              </CardHeader>
              <CardContent>
                <TimeSeriesChart frame={data.term_spread} />
              </CardContent>
            </Card>
          )}
        </>
      )}
    </div>
  );
}
