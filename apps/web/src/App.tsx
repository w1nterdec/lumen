import React from "react";
import { BrowserRouter, Navigate, NavLink, Route, Routes, useLocation } from "react-router-dom";
import { AuthProvider, useAuth } from "./auth";
import { ToastProvider, useAsync } from "./ui";
import { api } from "./api";
import Login from "./pages/Login";
import Chat from "./pages/Chat";
import Tasks from "./pages/Tasks";
import Approvals from "./pages/Approvals";
import Data from "./pages/Data";
import Me from "./pages/Me";

function TabBar() {
  const loc = useLocation();
  const pending = useAsync(async () => {
    try {
      const list = await api<any[]>("/approvals");
      return list.length;
    } catch {
      return 0;
    }
  }, [loc.pathname]);

  const tabs = [
    { to: "/", label: "对话" },
    { to: "/tasks", label: "任务" },
    { to: "/approvals", label: "审批", badge: pending.data || 0 },
    { to: "/data", label: "数据" },
    { to: "/me", label: "我的" },
  ];

  return (
    <nav className="tabbar">
      {tabs.map((t) => (
        <NavLink key={t.to} to={t.to} className={({ isActive }) => `tab ${isActive ? "on" : ""}`} end={t.to === "/"}>
          {t.label}
          {!!t.badge && <span className="badge">{t.badge}</span>}
        </NavLink>
      ))}
    </nav>
  );
}

function Shell() {
  const { user, ready } = useAuth();
  const loc = useLocation();

  if (!ready) {
    return <div className="page" style={{ display: "grid", placeItems: "center" }}><span className="faint">正在连接…</span></div>;
  }
  if (!user) {
    return loc.pathname === "/login" ? <Login /> : <Navigate to="/login" replace />;
  }

  return (
    <>
      <Routes>
        <Route path="/login" element={<Chat />} />
        <Route path="/" element={<Chat />} />
        <Route path="/tasks" element={<Tasks />} />
        <Route path="/approvals" element={<Approvals />} />
        <Route path="/data" element={<Data />} />
        <Route path="/me" element={<Me />} />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
      <TabBar />
    </>
  );
}

export default function App() {
  return (
    <BrowserRouter>
      <ToastProvider>
        <AuthProvider>
          <div className="app">
            <Shell />
          </div>
        </AuthProvider>
      </ToastProvider>
    </BrowserRouter>
  );
}