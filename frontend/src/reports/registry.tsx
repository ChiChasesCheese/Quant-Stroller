import type { ReactElement } from "react";
import { ChangelogPage } from "./changelog/ChangelogPage";
import { DeskPage } from "./desk/DeskPage";
import { EnsemblePage } from "./ensemble/EnsemblePage";
import { FactorLabPage } from "./factor-lab/FactorLabPage";
import { FactorZooPage } from "./factor-zoo/FactorZooPage";
import { FindingsPage } from "./findings/FindingsPage";
import { InsightsPage } from "./insights/InsightsPage";
import { MacroPage } from "./macro/MacroPage";
import { MacroflowPage } from "./macroflow/MacroflowPage";
import { MarketPage } from "./market/MarketPage";
import { ResearchOsPage } from "./research-os/ResearchOsPage";
import { ScoreboardPage } from "./scoreboard/ScoreboardPage";

/** One entry per report page — the sidebar nav and the router both consume this,
 *  so adding a report is one line here (no drift between nav and routes). */
export type ReportEntry = { path: string; label: string; element: ReactElement };

export const REPORTS: ReportEntry[] = [
  { path: "/reports/desk", label: "研究台中栏", element: <DeskPage /> },
  { path: "/reports/research-os", label: "研究 OS 漏斗", element: <ResearchOsPage /> },
  { path: "/reports/market", label: "行情回测与数据健康", element: <MarketPage /> },
  { path: "/reports/factor-lab", label: "因子风险实验室", element: <FactorLabPage /> },
  { path: "/reports/factor-zoo", label: "因子库", element: <FactorZooPage /> },
  { path: "/reports/insights", label: "Scout 洞见", element: <InsightsPage /> },
  { path: "/reports/ensemble", label: "信号集成优化器", element: <EnsemblePage /> },
  { path: "/reports/scoreboard", label: "研究记分板", element: <ScoreboardPage /> },
  { path: "/reports/macro", label: "宏观层", element: <MacroPage /> },
  { path: "/reports/macroflow", label: "全球流动性", element: <MacroflowPage /> },
  { path: "/reports/findings", label: "研究结论", element: <FindingsPage /> },
  { path: "/reports/changelog", label: "更新日志", element: <ChangelogPage /> },
];
