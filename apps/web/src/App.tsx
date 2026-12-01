import React from "react";
import { BrowserRouter, Navigate, NavLink, Route, Routes, useLocation } from "react-router-dom";
import { AuthProvider, useAuth } from "./auth";
import { ToastProvider } from "./components/Toast";
import { api, apiBase, type Approval } from "./api";
import { useAsync } from "./hooks/useAsync";
import { usePolling } from "./hooks/usePolling";
import Login from "./pages/Login";
import Chat from "./pages/Chat";
import Tasks from "./pages/Tasks";
import Approvals from "./pages/Approvals";
import Data from "./pages/Data";
import Me from "./pages/Me";

/* ---------- 图标：1.7px 线宽，24 网格，随字号缩放 ---------- */
const Ico = ({ d }: { d: string }) => (
  <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8"
       strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
    <path d={d} />
  </svg>
);
const ICONS = {
  chat: "M21 11.5a8.4 8.4 0 0 1-9 8.4 8.9 8.9 0 0 1-3.8-.9L3 21l1.9-4.9A8.4 8.4 0 0 1 12 3.1a8.4 8.4 0 0 1 9 8.4z",
  task: "M9 6h11M9 12h11M9 18h11M4 6l1 1 2-2M4 12l1 1 2-2M4 18l1 1 2-2",
  check: "M12 3l7 3v6c0 4.4-3 7.6-7 9-4-1.4-7-4.6-7-9V6l7-3zM9 12l2 2 4-4",
  data: "M12 3c4 0 7 1.3 7 3s-3 3-7 3-7-1.3-7-3 3-3 7-3zM5 6v6c0 1.7 3 3 7 3s7-1.3 7-3V6M5 12v6c0 1.7 3 3 7 3s7-1.3 7-3v-6",
  me: "M20 21v-2a4 4 0 0 0-4-4H8a4 4 0 0 0-4 4v2M12 11a4 4 0 1 0 0-8 4 4 0 0 0 0 8z",
};

const TABS = [
  { to: "/", label: "对话", icon: ICONS.chat, end: true },
  { to: "/tasks", label: "任务", icon: ICONS.task },
  { to: "/approvals", label: "审批", icon: ICONS.check },
  { to: "/data", label: "数据", icon: ICONS.data },
  { to: "/me", label: "我的", icon: ICONS.me },
];

function Nav() {
  const loc = useLocation();
  // 审批数做角标：切页刷新 + 25s 轮询，避免一直挂着过期的数字
  const pending = useAsync((signal) => api<Approval[]>("/approvals", { signal }), [loc.pathname]);
  usePolling(() => pending.reload({ quiet: true }), 25_000, true);

  const count = pending.data?.length || 0;

  return (
    <nav className="tabbar" aria-label="主导航">
      <div className="tabbrand">
        <div className="mark" aria-hidden="true" />
        <div>
          <span className="name">Lumen</span>
          <span className="tag">个人智能体</span>
        </div>
      </div>

      {TABS.map((t) => (
        <NavLink
          key={t.to}
          to={t.to}
          end={t.end}
          className={({ isActive }) => `tab ${isActive ? "on" : ""}`}
        >
          <span className="tab-ico">
            <Ico d={t.icon} />
          </span>
          <span>{t.label}</span>
          {t.to === "/approvals" && count > 0 && (
            <span className="badge" aria-label={`${count} 项待审批`}>
              {count > 99 ? "99+" : count}
            </span>
          )}
        </NavLink>
      ))}

      <div className="rail-foot">
        服务端
        <br />
        <span className="mono">{apiBase() || "同源"}</span>
      </div>
    </nav>
  );
}

/* ---------- 启动占位 ---------- */
function Boot() {
  return (
    <div className="app app--auth">
      <div className="login-wrap">
        <div className="row" style={{ gap: 10 }}>
          <div className="mark" aria-hidden="true" />
          <span className="faint">正在连接…</span>
        </div>
      </div>
    </div>
  );
}

/* ---------- 兜底：渲染异常时给一条活路 ---------- */
class Boundary extends React.Component<{ children: React.ReactNode }, { err: Error | null }> {
  state = { err: null as Error | null };

  static getDerivedStateFromError(err: Error) {
    return { err };
  }

  componentDidCatch(err: Error) {
    console.error("[lumen] 渲染失败", err);
  }

  render() {
    if (!this.state.err) return this.props.children;
    return (
      <div className="app app--auth">
        <div className="login-wrap">
          <div className="glass" style={{ padding: 24, maxWidth: 420 }}>
            <h2 style={{ marginBottom: 8 }}>界面出了点问题</h2>
            <p className="dim" style={{ fontSize: 13, marginBottom: 14 }}>
              {this.state.err.message || "未知错误"}
            </p>
            <button className="btn primary block" onClick={() => location.reload()}>
              重新加载
            </button>
          </div>
        </div>
      </div>
    );
  }
}

/* ---------- 外壳 ---------- */
function Shell() {
  const { user, ready } = useAuth();
  const loc = useLocation();

  if (!ready) return <Boot />;

  if (!user) {
    return (
      <div className="app app--auth">
        <a className="skip-link" href="#main">
          跳到主要内容
        </a>
        {loc.pathname === "/login" ? <Login /> : <Navigate to="/login" replace />}
      </div>
    );
  }

  return (
    <div className="app">
      <a className="skip-link" href="#main">
        跳到主要内容
      </a>
      <main className="shell-main" id="main" tabIndex={-1}>
        <Routes>
          <Route path="/" element={<Chat />} />
          <Route path="/tasks" element={<Tasks />} />
          <Route path="/approvals" element={<Approvals />} />
          <Route path="/data" element={<Data />} />
          <Route path="/me" element={<Me />} />
          {/* 已登录访问 /login 直接回首页，不再渲染一份 Chat */}
          <Route path="/login" element={<Navigate to="/" replace />} />
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
      </main>
      <Nav />
    </div>
  );
}

export default function App() {
  return (
    <BrowserRouter>
      <ToastProvider>
        <AuthProvider>
          <Boundary>
            <Shell />
          </Boundary>
        </AuthProvider>
      </ToastProvider>
    </BrowserRouter>
  );
}
