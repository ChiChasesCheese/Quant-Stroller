import { NavLink, Route, Routes } from "react-router-dom";
import { ArchitecturePage } from "./architecture/ArchitecturePage";
import { CandlePage } from "./data-lab/CandlePage";
import { DataLabPage } from "./data-lab/DataLabPage";
import { FactorLabPage } from "./reports/factor-lab/FactorLabPage";
import { REPORTS } from "./reports/registry";

const groupStyle = { fontSize: 12, color: "#6b7280", margin: "12px 0 4px" };

export function App() {
  return (
    <div style={{ display: "flex", minHeight: "100vh", fontFamily: "system-ui" }}>
      <nav style={{ width: 220, padding: 16, borderRight: "1px solid #e5e7eb" }}>
        <h2 style={{ fontSize: 16 }}>Quant 研究台</h2>
        <div style={groupStyle}>报表</div>
        <ul style={{ listStyle: "none", padding: 0, margin: 0 }}>
          {REPORTS.map((r) => (
            <li key={r.path}>
              <NavLink to={r.path}>{r.label}</NavLink>
            </li>
          ))}
        </ul>
        <div style={groupStyle}>数据</div>
        <ul style={{ listStyle: "none", padding: 0, margin: 0 }}>
          <li>
            <NavLink to="/data">数据工作台</NavLink>
          </li>
          <li>
            <NavLink to="/data/candles">K 线</NavLink>
          </li>
        </ul>
        <div style={groupStyle}>架构</div>
        <ul style={{ listStyle: "none", padding: 0, margin: 0 }}>
          <li>
            <NavLink to="/architecture">架构 / API 文档</NavLink>
          </li>
        </ul>
      </nav>
      <main style={{ flex: 1, padding: 24 }}>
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
  );
}
