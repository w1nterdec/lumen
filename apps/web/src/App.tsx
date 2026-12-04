import React, { useCallback, useEffect, useState } from "react";
import { BrowserRouter, Navigate, NavLink, Route, Routes, useLocation, useNavigate } from "react-router-dom";
import { AuthProvider, useAuth } from "./auth";
import { ToastProvider } from "./components/Toast";
import { api, apiBase, type Approval, type ConnectorInfo, type Conversation } from "./api";
import { useAsync } from "./hooks/useAsync";
import { usePolling } from "./hooks/usePolling";
import { useFocusTrap } from "./hooks/useFocusTrap";
import Login from "./pages/Login";
import Chat from "./pages/Chat";
import Feed from "./pages/Feed";
import Ideas from "./pages/Ideas";
import Goals from "./pages/Goals";
import Data from "./pages/Data";
import Me from "./pages/Me";
import Tasks from "./pages/Tasks";
import Approvals from "./pages/Approvals";

const LS_CONV = "lumen.conv";

/* ---------- 图标：1.8px 线宽，24 网格，随字号缩放 ---------- */
const Ico = ({ d }: { d: string }) => (
  <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8"
       strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
    <path d={d} />
  </svg>
);
const ICONS = {
  chat: "M21 11.5a8.4 8.4 0 0 1-9 8.4 8.9 8.9 0 0 1-3.8-.9L3 21l1.9-4.9A8.4 8.4 0 0 1 12 3.1a8.4 8.4 0 0 1 9 8.4z",
  feed: "M4 5h13v13a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V5zM17 8h2a1 1 0 0 1 1 1v9a2 2 0 0 1-2 2M8 9h5M8 13h5M8 17h3",
  idea: "M9 18h6M10 21h4M12 3a6 6 0 0 0-3.6 10.8c.8.7 1.6 1.2 1.6 2.2h4c0-1 .8-1.5 1.6-2.2A6 6 0 0 0 12 3z",
  goal: "M12 3l7 3v6c0 4.4-3 7.6-7 9-4-1.4-7-4.6-7-9V6l7-3zM9 12l2 2 4-4",
  lib: "M12 3c4 0 7 1.3 7 3s-3 3-7 3-7-1.3-7-3 3-3 7-3zM5 6v6c0 1.7 3 3 7 3s7-1.3 7-3V6M5 12v6c0 1.7 3 3 7 3s7-1.3 7-3v-6",
  menu: "M4 7h16M4 12h16M4 17h16",
  gear: "M12 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6zM19.4 15a1.7 1.7 0 0 0 .34 1.87l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.7 1.7 0 0 0-1.87-.34 1.7 1.7 0 0 0-1 1.55V21a2 2 0 1 1-4 0v-.09a1.7 1.7 0 0 0-1-1.55 1.7 1.7 0 0 0-1.87.34l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06A1.7 1.7 0 0 0 4.6 15a1.7 1.7 0 0 0-1.55-1H3a2 2 0 1 1 0-4h.09A1.7 1.7 0 0 0 4.6 9a1.7 1.7 0 0 0-.34-1.87l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06A1.7 1.7 0 0 0 9 4.6a1.7 1.7 0 0 0 1-1.55V3a2 2 0 1 1 4 0v.09a1.7 1.7 0 0 0 1 1.51 1.7 1.7 0 0 0 1.87-.34l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06A1.7 1.7 0 0 0 19.4 9c.22.62.86 1 1.51 1H21a2 2 0 1 1 0 4h-.09a1.7 1.7 0 0 0-1.51 1z",
  task: "M9 6h11M9 12h11M9 18h11M4 6l1 1 2-2M4 12l1 1 2-2M4 18l1 1 2-2",
  check: "M20 6L9 17l-5-5",
  edit: "M12 20h9M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4L16.5 3.5z",
  close: "M6 6l12 12M18 6L6 18",
};

/* muse 五项主导航：对话 / 动态 / 点子 / 目标 / 资源库 */
const TABS = [
  { to: "/", label: "对话", icon: ICONS.chat, end: true },
  { to: "/feed", label: "动态", icon: ICONS.feed },
  { to: "/ideas", label: "点子", icon: ICONS.idea },
  { to: "/goals", label: "目标", icon: ICONS.goal },
  { to: "/library", label: "资源库", icon: ICONS.lib },
];

/** 待审批数：聊天卡片条和抽屉共用，独立成 hook 避免两处分头轮询 */
function usePendingApprovals() {
  const loc = useLocation();
  const pending = useAsync((signal) => api<Approval[]>("/approvals", { signal }), [loc.pathname]);
  usePolling(() => pending.reload({ quiet: true }), 25_000, true);
  return pending.data?.length || 0;
}

/* ---------- 底部坞栏（窄屏）/ 左侧竖排（宽屏） ---------- */
function Nav() {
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
          aria-label={t.label}
          className={({ isActive }) => `tab ${isActive ? "on" : ""}`}
        >
          <span className="tab-ico">
            <Ico d={t.icon} />
          </span>
          <span className="tab-text">{t.label}</span>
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

/* ---------- 顶部 agent 区（窄屏）：muse 的吉祥物 + 状态药丸 ---------- */
function AgentBar({ onMenu }: { onMenu: () => void }) {
  // /health 不需鉴权；失败只说明网络/服务不可达，不做假状态
  const health = useAsync((signal) => api<{ status?: string }>("/health", { signal, timeout: 6000 }), []);
  usePolling(() => health.reload({ quiet: true }), 30_000, true);
  const down = !!health.error;

  return (
    <header className="agentbar">
      <button className="agentbar-btn" type="button" onClick={onMenu} aria-label="打开菜单">
        <Ico d={ICONS.menu} />
      </button>
      <div className="agentbar-id">
        <div className="mark" aria-hidden="true" />
        <div className="agentbar-pill" data-down={down || undefined}>
          <span className="agentbar-name">Lumen</span>
          <span className="agentbar-status">{down ? "连接中断" : "在线"}</span>
        </div>
      </div>
      <NavLink to="/settings" className="agentbar-btn" aria-label="设置">
        <Ico d={ICONS.gear} />
      </NavLink>
    </header>
  );
}

/* ---------- 左侧抽屉：选项卡 / 空间 / 频道 / 旁聊 ---------- */
function Drawer({ open, onClose }: { open: boolean; onClose: () => void }) {
  const navigate = useNavigate();
  const trapRef = useFocusTrap<HTMLElement>(open);
  const approvals = usePendingApprovals();

  // 抽屉打开时才拉取频道与旁聊，平时零开销
  const conns = useAsync(
    (signal) => (open ? api<ConnectorInfo[]>("/connectors", { signal }) : Promise.resolve(null)),
    [open]
  );
  const convs = useAsync(
    (signal) => (open ? api<Conversation[]>("/conversations", { signal }) : Promise.resolve(null)),
    [open]
  );

  const go = useCallback(
    (to: string) => {
      onClose();
      navigate(to);
    },
    [navigate, onClose]
  );

  const openConv = useCallback(
    (id: string) => {
      localStorage.setItem(LS_CONV, id);
      window.dispatchEvent(new CustomEvent("lumen:open-conv", { detail: id }));
      go("/");
    },
    [go]
  );

  const newConv = useCallback(() => {
    window.dispatchEvent(new CustomEvent("lumen:new-conv"));
    go("/");
  }, [go]);

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [open, onClose]);

  if (!open) return null;

  return (
    <div className="drawer-overlay" onClick={onClose}>
      <aside
        className="drawer"
        role="dialog"
        aria-modal="true"
        aria-label="菜单"
        ref={trapRef}
        onClick={(e) => e.stopPropagation()}
      >
        <div className="drawer-head">
          <div className="mark" aria-hidden="true" />
          <span className="drawer-title">Lumen</span>
          <button className="sheet-close" style={{ position: "static" }} type="button" onClick={onClose} aria-label="关闭菜单">
            <Ico d={ICONS.close} />
          </button>
        </div>

        <div className="drawer-label">选项卡</div>
        <div className="drawer-group">
          {TABS.map((t) => (
            <button key={t.to} className="drawer-item" type="button" onClick={() => go(t.to)}>
              <Ico d={t.icon} />
              <span>{t.label}</span>
            </button>
          ))}
        </div>

        <div className="drawer-label">空间</div>
        <div className="drawer-group">
          <button className="drawer-item" type="button" onClick={() => go("/tasks")}>
            <Ico d={ICONS.task} />
            <span>任务</span>
          </button>
          <button className="drawer-item" type="button" onClick={() => go("/approvals")}>
            <Ico d={ICONS.check} />
            <span>审批</span>
            {approvals > 0 && <span className="badge">{approvals > 99 ? "99+" : approvals}</span>}
          </button>
        </div>

        <div className="drawer-label">频道</div>
        <div className="drawer-group">
          {(conns.data || []).map((c) => (
            <button key={c.type} className="drawer-item" type="button" onClick={() => go("/settings")}>
              <span className={`conn-dot ${c.status === "connected" ? "on" : c.status === "expired" ? "warn" : ""}`} aria-hidden="true" />
              <span className="grow">{c.type}</span>
              <span className="faint" style={{ fontSize: 11 }}>
                {c.status === "connected" ? "已连接" : c.status === "expired" ? "已过期" : "未连接"}
              </span>
            </button>
          ))}
          {conns.data && !conns.data.length && <div className="faint drawer-hint">还没有可用频道</div>}
          {conns.error && <div className="faint drawer-hint">频道状态读取失败</div>}
        </div>

        <div className="drawer-label">旁聊</div>
        <div className="drawer-group">
          {(convs.data || []).slice(0, 6).map((c) => (
            <button key={c.id} className="drawer-item" type="button" onClick={() => openConv(c.id)}>
              <Ico d={ICONS.chat} />
              <span className="truncate">{c.title || "未命名对话"}</span>
            </button>
          ))}
          {convs.data && !convs.data.length && <div className="faint drawer-hint">还没有旁聊</div>}
          {convs.error && <div className="faint drawer-hint">旁聊加载失败，请重试</div>}
        </div>

        <div className="drawer-foot">
          <button className="drawer-foot-btn" type="button" onClick={() => go("/settings")} aria-label="设置">
            <Ico d={ICONS.gear} />
          </button>
          <button className="drawer-foot-btn wide" type="button" onClick={newConv}>
            <Ico d={ICONS.edit} />
            <span>新对话</span>
          </button>
        </div>
      </aside>
    </div>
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
  const [drawerOpen, setDrawerOpen] = useState(false);

  // 切页自动收抽屉
  useEffect(() => setDrawerOpen(false), [loc.pathname]);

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
      <AgentBar onMenu={() => setDrawerOpen(true)} />
      <main className="shell-main" id="main" tabIndex={-1}>
        <Routes>
          <Route path="/" element={<Chat />} />
          <Route path="/feed" element={<Feed />} />
          <Route path="/ideas" element={<Ideas />} />
          <Route path="/goals" element={<Goals />} />
          <Route path="/library" element={<Data />} />
          <Route path="/settings" element={<Me />} />
          {/* 任务与审批不在主导航：从聊天卡片 / 抽屉进入 */}
          <Route path="/tasks" element={<Tasks />} />
          <Route path="/approvals" element={<Approvals />} />
          {/* 旧路径重定向，书签不 404 */}
          <Route path="/data" element={<Navigate to="/library" replace />} />
          <Route path="/me" element={<Navigate to="/settings" replace />} />
          {/* 已登录访问 /login 直接回首页，不再渲染一份 Chat */}
          <Route path="/login" element={<Navigate to="/" replace />} />
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
      </main>
      <Nav />
      <Drawer open={drawerOpen} onClose={() => setDrawerOpen(false)} />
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
