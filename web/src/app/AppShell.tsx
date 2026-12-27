import { Activity, Boxes, Database, FlaskConical, Hammer, KeyRound, LayoutDashboard, LogOut, Network, Rocket, Search, Warehouse } from "lucide-react";
import { NavLink, Outlet, matchPath, useLocation, useNavigate } from "react-router-dom";

import { clearSession, readSession } from "../features/auth/session";
import { useAdminAccessQuery } from "../api/endpoints/ops";
import { shortenMiddle } from "../ui";
import { KbSwitcher } from "./KbSwitcher";
import { parseKbId } from "./kbRoute";

export const KB_SECTIONS = [
  { key: "overview", label: "知识库概览", icon: LayoutDashboard },
  { key: "assets", label: "资产与导入", icon: Boxes },
  { key: "production", label: "知识生产", icon: Hammer },
  { key: "search", label: "检索台", icon: Search },
  { key: "release", label: "发布与授权", icon: Rocket },
  { key: "ontology", label: "本体治理", icon: Network },
] as const;

const GLOBAL_SECTIONS = [
  { to: "/keys", label: "API 密钥", icon: KeyRound },
  { to: "/warehouse", label: "Warehouse", icon: Warehouse },
  { to: "/runs", label: "分析运行", icon: FlaskConical },
  { to: "/ops", label: "运维", icon: Activity },
] as const;

export function AppShell() {
  const location = useLocation();
  const navigate = useNavigate();
  const match = matchPath({ path: "/knowledge/:kbId/:section/*" }, location.pathname) ?? matchPath({ path: "/knowledge/:kbId" }, location.pathname);
  const kbId = parseKbId(match?.params.kbId);
  const section = (match?.params as { section?: string } | undefined)?.section ?? "overview";
  const session = readSession();
  const adminAccess = useAdminAccessQuery();

  function logout() {
    clearSession();
    navigate("/login", { replace: true });
  }

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <div className="brand-row">
          <div className="brand-mark">K</div>
          <div className="brand-copy">
            <strong>Knowledge</strong>
            <span>知识工作台</span>
          </div>
        </div>
        <nav aria-label="知识库工作台">
          <NavLink to="/knowledge" end className={({ isActive }) => `nav-item${isActive ? " active" : ""}`}>
            <Database size={16} /> 知识库
          </NavLink>
          {kbId !== null && KB_SECTIONS.map(({ key, label, icon: Icon }) => (
            <NavLink
              key={key}
              to={`/knowledge/${kbId}/${key}`}
              className={({ isActive }) => `nav-item${isActive ? " active" : ""}`}
            >
              <Icon size={16} /> {label}
            </NavLink>
          ))}
        </nav>
        <nav aria-label="全局" className="nav-secondary">
          {GLOBAL_SECTIONS.filter(({ to }) => to !== "/ops" || adminAccess.data === true).map(({ to, label, icon: Icon }) => (
            <NavLink key={to} to={(to === "/warehouse" || to === "/runs") && kbId ? `${to}?kb=${kbId}` : to} className={({ isActive }) => `nav-item${isActive ? " active" : ""}`}>
              <Icon size={16} /> {label}
            </NavLink>
          ))}
        </nav>
        <div className="sidebar-footer">
          <span title={session?.walletAddress}>{session ? shortenMiddle(session.walletAddress) : "未登录"}</span>
          <button type="button" className="icon-button" onClick={() => void logout()} aria-label="退出登录" title="退出登录">
            <LogOut size={16} />
          </button>
        </div>
      </aside>
      <div className="content-column">
        <header className="topbar">
          {location.pathname === "/knowledge" || location.pathname === "/runs" || location.pathname.startsWith("/warehouse") ? <span>知识工作台</span> : location.pathname === "/keys" ? <span>API 密钥</span> : <KbSwitcher kbId={kbId} section={section} />}
          <a className="text-link" href="/docs" target="_blank" rel="noreferrer">
            API 文档
          </a>
        </header>
        <main className="content">
          <Outlet />
        </main>
      </div>
    </div>
  );
}
