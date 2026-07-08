import { NavLink, Route, Routes } from "react-router-dom";
import { ArchitecturePage } from "./architecture/ArchitecturePage";
import { CandlePage } from "./data-lab/CandlePage";
import { DataLabPage } from "./data-lab/DataLabPage";
import { FactorLabPage } from "./reports/factor-lab/FactorLabPage";

export function App() {
  return (
    <div style={{ display: "flex", minHeight: "100vh", fontFamily: "system-ui" }}>
      <nav style={{ width: 220, padding: 16, borderRight: "1px solid #e5e7eb" }}>
        <h2 style={{ fontSize: 16 }}>Quant 研究台</h2>
        <ul style={{ listStyle: "none", padding: 0 }}>
          <li>
            <NavLink to="/reports/factor-lab">因子风险实验室</NavLink>
          </li>
          <li>
            <NavLink to="/data">数据工作台</NavLink>
          </li>
          <li>
            <NavLink to="/data/candles">K 线</NavLink>
          </li>
          <li>
            <NavLink to="/architecture">架构 / API 文档</NavLink>
          </li>
        </ul>
      </nav>
      <main style={{ flex: 1, padding: 24 }}>
        <Routes>
          <Route path="/reports/factor-lab" element={<FactorLabPage />} />
          <Route path="/data" element={<DataLabPage />} />
          <Route path="/data/candles" element={<CandlePage />} />
          <Route path="/architecture" element={<ArchitecturePage />} />
          <Route path="*" element={<FactorLabPage />} />
        </Routes>
      </main>
    </div>
  );
}
