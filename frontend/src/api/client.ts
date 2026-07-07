import { queryOptions } from "@tanstack/react-query";
import createClient from "openapi-fetch";
import type { paths } from "./schema";

export const apiClient = createClient<paths>({ baseUrl: "" });

export type FactorLabResponse =
  paths["/api/reports/factor-lab"]["get"]["responses"]["200"]["content"]["application/json"];

export type Fit = "ols" | "gls";

export function factorLabQueryOptions(params: { fit: Fit; lookback: number }) {
  return queryOptions({
    queryKey: ["factor-lab", params.fit, params.lookback] as const,
    queryFn: async (): Promise<FactorLabResponse> => {
      const { data, error } = await apiClient.GET("/api/reports/factor-lab", {
        params: { query: { fit: params.fit, lookback: params.lookback } },
      });
      if (error) throw new Error("factor-lab request failed");
      return data;
    },
  });
}
