import { queryOptions } from "@tanstack/react-query";
import createClient from "openapi-fetch";
import type { paths } from "./schema";

// Same-origin base, but absolute: undici's Request (jsdom tests) rejects relative
// URLs that browsers accept. Late-bound fetch so tests can vi.stubGlobal after import.
export const apiClient = createClient<paths>({
  baseUrl: typeof window === "undefined" ? "http://localhost" : window.location.origin,
  fetch: (request) => globalThis.fetch(request),
});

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

export type DataCatalogResponse =
  paths["/api/data/catalog"]["get"]["responses"]["200"]["content"]["application/json"];
export type SymbolsResponse =
  paths["/api/data/symbols"]["get"]["responses"]["200"]["content"]["application/json"];
export type BarsJsonResponse =
  paths["/api/data/bars/json"]["get"]["responses"]["200"]["content"]["application/json"];
export type Bar = BarsJsonResponse["bars"][number];

export function catalogQueryOptions() {
  return queryOptions({
    queryKey: ["data-catalog"] as const,
    queryFn: async (): Promise<DataCatalogResponse> => {
      const { data, error } = await apiClient.GET("/api/data/catalog");
      if (error) throw new Error("catalog request failed");
      return data;
    },
  });
}

export function symbolsQueryOptions(dataset: string, q: string) {
  return queryOptions({
    queryKey: ["data-symbols", dataset, q] as const,
    enabled: q.length > 0,
    queryFn: async (): Promise<SymbolsResponse> => {
      const { data, error } = await apiClient.GET("/api/data/symbols", {
        params: { query: { dataset, q } },
      });
      if (error) throw new Error("symbols request failed");
      return data;
    },
  });
}

export function barsJsonQueryOptions(params: { symbol: string; start?: string; end?: string }) {
  return queryOptions({
    queryKey: ["data-bars-json", params.symbol, params.start, params.end] as const,
    enabled: params.symbol.length > 0,
    queryFn: async (): Promise<BarsJsonResponse> => {
      const { data, error } = await apiClient.GET("/api/data/bars/json", {
        params: { query: params },
      });
      if (error) throw new Error("bars request failed");
      return data;
    },
  });
}

export type MacroResponse =
  paths["/api/reports/macro"]["get"]["responses"]["200"]["content"]["application/json"];

export function macroQueryOptions(params: { series: string[] }) {
  const series = params.series.join(",");
  return queryOptions({
    queryKey: ["macro", series] as const,
    queryFn: async (): Promise<MacroResponse> => {
      const { data, error } = await apiClient.GET("/api/reports/macro", {
        params: { query: { series } },
      });
      if (error) throw new Error("macro request failed");
      return data;
    },
  });
}

export type MacroflowPanelResponse =
  paths["/api/reports/macroflow/panel"]["get"]["responses"]["200"]["content"]["application/json"];

export type MacroflowStateResponse =
  paths["/api/reports/macroflow/state"]["get"]["responses"]["200"]["content"]["application/json"];

/** Descriptive flow state — polled like the snapshot so the page reads as live. */
export function macroflowStateQueryOptions() {
  return queryOptions({
    queryKey: ["macroflow-state"] as const,
    queryFn: async (): Promise<MacroflowStateResponse> => {
      const { data, error } = await apiClient.GET("/api/reports/macroflow/state", {});
      if (error) throw new Error("macroflow state request failed");
      return data;
    },
    refetchInterval: 60_000,
  });
}

export type MacroflowLatestResponse =
  paths["/api/reports/macroflow/latest"]["get"]["responses"]["200"]["content"]["application/json"];

/** Global liquidity monitor: the selected feature frame (+ the grouped feature catalog). */
export function macroflowPanelQueryOptions(params: { features: string[] }) {
  const features = params.features.join(",");
  return queryOptions({
    queryKey: ["macroflow-panel", features] as const,
    queryFn: async (): Promise<MacroflowPanelResponse> => {
      const { data, error } = await apiClient.GET("/api/reports/macroflow/panel", {
        params: { query: { features } },
      });
      if (error) throw new Error("macroflow panel request failed");
      return data;
    },
  });
}

/** The published rolling-OOS snapshot. Polled on an interval so the page reads as live. */
export function macroflowLatestQueryOptions() {
  return queryOptions({
    queryKey: ["macroflow-latest"] as const,
    queryFn: async (): Promise<MacroflowLatestResponse> => {
      const { data, error } = await apiClient.GET("/api/reports/macroflow/latest", {});
      if (error) throw new Error("macroflow latest request failed");
      return data;
    },
    refetchInterval: 60_000,
  });
}

export type EnsembleResponse =
  paths["/api/reports/ensemble"]["get"]["responses"]["200"]["content"]["application/json"];

export function ensembleQueryOptions(params: { lookback: number; window: number }) {
  return queryOptions({
    queryKey: ["ensemble", params.lookback, params.window] as const,
    queryFn: async (): Promise<EnsembleResponse> => {
      const { data, error } = await apiClient.GET("/api/reports/ensemble", {
        params: { query: { lookback: params.lookback, window: params.window } },
      });
      if (error) throw new Error("ensemble request failed");
      return data;
    },
  });
}

export type ScoreboardResponse =
  paths["/api/reports/scoreboard"]["get"]["responses"]["200"]["content"]["application/json"];

export function scoreboardQueryOptions() {
  return queryOptions({
    queryKey: ["scoreboard"] as const,
    queryFn: async (): Promise<ScoreboardResponse> => {
      const { data, error } = await apiClient.GET("/api/reports/scoreboard");
      if (error) throw new Error("scoreboard request failed");
      return data;
    },
  });
}

export type DeskHealthResponse =
  paths["/api/reports/desk/health"]["get"]["responses"]["200"]["content"]["application/json"];

export function deskHealthQueryOptions() {
  return queryOptions({
    queryKey: ["desk-health"] as const,
    queryFn: async (): Promise<DeskHealthResponse> => {
      const { data, error } = await apiClient.GET("/api/reports/desk/health", {
        params: { query: { hours: 24 } },
      });
      if (error) throw new Error("desk health request failed");
      return data;
    },
  });
}

export type DecayReportView =
  paths["/api/reports/desk/decay"]["get"]["responses"]["200"]["content"]["application/json"];

export function deskDecayQueryOptions(bookId: string) {
  return queryOptions({
    queryKey: ["desk-decay", bookId] as const,
    queryFn: async (): Promise<DecayReportView> => {
      const { data, error } = await apiClient.GET("/api/reports/desk/decay", {
        params: { query: { book_id: bookId } },
      });
      if (error) throw new Error("desk decay request failed");
      return data;
    },
  });
}

export type ReportCardView =
  paths["/api/reports/desk/report-card"]["get"]["responses"]["200"]["content"]["application/json"];

export function deskReportCardQueryOptions(family: string) {
  return queryOptions({
    queryKey: ["desk-report-card", family] as const,
    queryFn: async (): Promise<ReportCardView> => {
      const { data, error } = await apiClient.GET("/api/reports/desk/report-card", {
        params: { query: { family } },
      });
      if (error) throw new Error("desk report-card request failed");
      return data;
    },
  });
}

export type FindingsResponse =
  paths["/api/reports/findings"]["get"]["responses"]["200"]["content"]["application/json"];

export function findingsQueryOptions() {
  return queryOptions({
    queryKey: ["findings"] as const,
    queryFn: async (): Promise<FindingsResponse> => {
      const { data, error } = await apiClient.GET("/api/reports/findings");
      if (error) throw new Error("findings request failed");
      return data;
    },
  });
}

export type BacktestResponse =
  paths["/api/reports/market/backtest"]["get"]["responses"]["200"]["content"]["application/json"];

export function backtestQueryOptions(params: { symbol: string; fast: number; slow: number }) {
  return queryOptions({
    queryKey: ["market-backtest", params.symbol, params.fast, params.slow] as const,
    queryFn: async (): Promise<BacktestResponse> => {
      const { data, error } = await apiClient.GET("/api/reports/market/backtest", {
        params: { query: params },
      });
      if (error) throw new Error("market backtest request failed");
      return data;
    },
  });
}

export type DataHealthResponse =
  paths["/api/reports/market/health"]["get"]["responses"]["200"]["content"]["application/json"];

export function dataHealthQueryOptions() {
  return queryOptions({
    queryKey: ["market-health"] as const,
    queryFn: async (): Promise<DataHealthResponse> => {
      const { data, error } = await apiClient.GET("/api/reports/market/health");
      if (error) throw new Error("data health request failed");
      return data;
    },
  });
}

export type ChangelogResponse =
  paths["/api/reports/changelog"]["get"]["responses"]["200"]["content"]["application/json"];

export function changelogQueryOptions() {
  return queryOptions({
    queryKey: ["changelog"] as const,
    queryFn: async (): Promise<ChangelogResponse> => {
      const { data, error } = await apiClient.GET("/api/reports/changelog");
      if (error) throw new Error("changelog request failed");
      return data;
    },
  });
}

export type FactorCatalogResponse =
  paths["/api/reports/factor-catalog"]["get"]["responses"]["200"]["content"]["application/json"];

export function factorCatalogQueryOptions() {
  return queryOptions({
    queryKey: ["factor-catalog"] as const,
    queryFn: async (): Promise<FactorCatalogResponse> => {
      const { data, error } = await apiClient.GET("/api/reports/factor-catalog");
      if (error) throw new Error("factor-catalog request failed");
      return data;
    },
  });
}

export type InsightsResponse =
  paths["/api/reports/insights"]["get"]["responses"]["200"]["content"]["application/json"];

export function insightsQueryOptions() {
  return queryOptions({
    queryKey: ["insights"] as const,
    queryFn: async (): Promise<InsightsResponse> => {
      const { data, error } = await apiClient.GET("/api/reports/insights");
      if (error) throw new Error("insights request failed");
      return data;
    },
  });
}

export type ResearchOsResponse =
  paths["/api/reports/research-os"]["get"]["responses"]["200"]["content"]["application/json"];

export function researchOsQueryOptions() {
  return queryOptions({
    queryKey: ["research-os"] as const,
    queryFn: async (): Promise<ResearchOsResponse> => {
      const { data, error } = await apiClient.GET("/api/reports/research-os");
      if (error) throw new Error("research-os request failed");
      return data;
    },
  });
}
