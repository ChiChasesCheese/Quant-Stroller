import {
  Activity,
  Blend,
  BookOpenCheck,
  CandlestickChart,
  FlaskConical,
  Funnel,
  Globe,
  History,
  LineChart,
  type LucideIcon,
  Network,
  Table2,
  Trophy,
  Waves,
} from "lucide-react";
import { NavLink, Route, Routes, useLocation } from "react-router-dom";
import { ArchitecturePage } from "./architecture/ArchitecturePage";
import { CandlePage } from "./data-lab/CandlePage";
import { DataLabPage } from "./data-lab/DataLabPage";
import { cn } from "./lib/utils";
import { FactorLabPage } from "./reports/factor-lab/FactorLabPage";
import { REPORTS } from "./reports/registry";

type NavItem = { path: string; label: string; icon: LucideIcon };

// One icon per report — keyed by path so the mapping stays next to the route
// table it decorates instead of leaking a UI concern into reports/registry.tsx.
const REPORT_ICONS: Record<string, LucideIcon> = {
  "/reports/desk": Activity,
  "/reports/research-os": Funnel,
  "/reports/market": CandlestickChart,
  "/reports/factor-lab": FlaskConical,
  "/reports/ensemble": Blend,
  "/reports/scoreboard": Trophy,
  "/reports/macro": Globe,
  "/reports/macroflow": Waves,
  "/reports/findings": BookOpenCheck,
  "/reports/changelog": History,
};

const REPORT_ITEMS: NavItem[] = REPORTS.map((r) => ({
  path: r.path,
  label: r.label,
  icon: REPORT_ICONS[r.path] ?? FlaskConical,
}));

const DATA_ITEMS: NavItem[] = [
  { path: "/data", label: "数据工作台", icon: Table2 },
  { path: "/data/candles", label: "K 线", icon: LineChart },
];

const ARCHITECTURE_ITEMS: NavItem[] = [
  { path: "/architecture", label: "架构 / API 文档", icon: Network },
];

const ALL_NAV_ITEMS: NavItem[] = [...REPORT_ITEMS, ...DATA_ITEMS, ...ARCHITECTURE_ITEMS];

function NavGroup({ heading, items }: { heading: string; items: NavItem[] }) {
  return (
    <div className="mt-5 first:mt-0">
      <div className="mb-1 px-3 text-[11px] font-semibold uppercase tracking-wide text-stripe-gray">
        {heading}
      </div>
      <ul className="space-y-0.5">
        {items.map((item) => (
          <li key={item.path}>
            <NavLink
              to={item.path}
              end={item.path === "/data"}
              className={({ isActive }) =>
                cn(
                  "flex items-center gap-2.5 rounded-md px-3 py-1.5 text-sm text-stripe-slate/80 transition-colors hover:bg-stripe-bg hover:text-stripe-slate",
                  isActive &&
                    "bg-stripe-blurple/8 font-medium text-stripe-blurple hover:bg-stripe-blurple/8 hover:text-stripe-blurple",
                )
              }
            >
              <item.icon className="size-4 shrink-0" />
              <span>{item.label}</span>
            </NavLink>
          </li>
        ))}
      </ul>
    </div>
  );
}

function Sidebar() {
  return (
    <nav className="flex w-60 shrink-0 flex-col border-r border-stripe-border bg-white px-3 py-5">
      <div className="mb-4 px-3 text-base font-semibold text-stripe-slate">Quant 研究台</div>
      <NavGroup heading="报表" items={REPORT_ITEMS} />
      <NavGroup heading="数据" items={DATA_ITEMS} />
      <NavGroup heading="架构" items={ARCHITECTURE_ITEMS} />
    </nav>
  );
}

function TopBar() {
  const location = useLocation();
  const current = ALL_NAV_ITEMS.find((item) => item.path === location.pathname);
  return (
    <header className="flex h-14 shrink-0 items-center border-b border-stripe-border bg-white px-6">
      <h1 className="text-sm font-medium text-stripe-slate">{current?.label ?? "Quant 研究台"}</h1>
    </header>
  );
}

export function App() {
  return (
    <div className="flex min-h-screen">
      <Sidebar />
      <div className="flex min-h-screen flex-1 flex-col bg-stripe-bg">
        <TopBar />
        <main className="flex-1 p-6">
          <Routes>
            {REPORTS.map((r) => (
              <Route key={r.path} path={r.path} element={r.element} />
            ))}
            <Route path="/data" element={<DataLabPage />} />
            <Route path="/data/candles" element={<CandlePage />} />
            <Route path="/architecture" element={<ArchitecturePage />} />
            <Route path="*" element={<FactorLabPage />} />
          </Routes>
        </main>
      </div>
    </div>
  );
}
