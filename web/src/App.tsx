import { Routes, Route } from "react-router-dom";
import Sidebar from "./components/Sidebar";
import DashboardPage from "./pages/DashboardPage";
import ThreadListPage from "./pages/ThreadListPage";
import ThreadDetailPage from "./pages/ThreadDetailPage";
import ContextPage from "./pages/ContextPage";
import SkillsPage from "./pages/SkillsPage";
import MCPPage from "./pages/MCPPage";
import "./App.css";

export default function App() {
  return (
    <div className="app-layout">
      <Sidebar />
      <main className="app-content">
        <Routes>
          <Route path="/" element={<DashboardPage />} />
          <Route path="/threads" element={<ThreadListPage />} />
          <Route path="/threads/:id" element={<ThreadDetailPage />} />
          <Route path="/context" element={<ContextPage />} />
          <Route path="/skills" element={<SkillsPage />} />
          <Route path="/mcp" element={<MCPPage />} />
        </Routes>
      </main>
    </div>
  );
}
