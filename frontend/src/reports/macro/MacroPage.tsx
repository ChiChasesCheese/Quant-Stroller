import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { macroQueryOptions } from "../../api/client";
import { MultiSelect } from "../../components/MultiSelect";
import { TimeSeriesChart } from "../../components/TimeSeriesChart";

const DEFAULT_SERIES = ["VIX", "UST10Y", "UST3M"];

export function MacroPage() {
  const [selected, setSelected] = useState<string[]>(DEFAULT_SERIES);
  const { data, isLoading, isError } = useQuery(macroQueryOptions({ series: selected }));

  return (
    <div>
      <h1 style={{ fontSize: 20 }}>宏观层</h1>

      <MultiSelect
        label="系列"
        options={data?.available ?? DEFAULT_SERIES}
        selected={selected}
        onChange={setSelected}
      />

      {isLoading && <p>计算中…(committed 基线,离线)</p>}
      {isError && <p style={{ color: "#dc2626" }}>请求失败。后端起了吗?</p>}

      {data && (
        <>
          {Object.keys(data.panel.series).length === 0 ? (
            <p style={{ marginTop: 16, color: "#6b7280" }}>选择至少一个系列以查看图表。</p>
          ) : (
            <>
              <h3 style={{ marginTop: 24 }}>宏观系列</h3>
              <TimeSeriesChart frame={data.panel} />
            </>
          )}

          {data.term_spread && (
            <>
              <h3 style={{ marginTop: 24 }}>期限利差 (UST10Y − UST3M)</h3>
              <TimeSeriesChart frame={data.term_spread} />
            </>
          )}
        </>
      )}
    </div>
  );
}
