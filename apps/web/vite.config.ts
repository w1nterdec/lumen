import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

const API = process.env.LUMEN_API || "http://127.0.0.1:8020";

/**
 * 带 SPA 兜底的代理。
 * 原来把 /tasks、/approvals 这些路径整体代理给后端，导致开发时在地址栏
 * 直接打开 http://127.0.0.1:5173/tasks 会看到一坨 JSON（刷新即白屏）。
 * 这里看 Accept：浏览器导航（text/html）交回 index.html 走前端路由，
 * fetch 发起的接口请求照常转发给后端。
 */
const spaBypass = (req: { method?: string; headers: Record<string, unknown> }) => {
  const accept = String(req.headers?.accept || "");
  if (req.method === "GET" && accept.includes("text/html")) return "/index.html";
  return null;
};

const prefixes = [
  "/auth", "/conversations", "/tasks", "/approvals", "/connectors", "/drive",
  "/todos", "/calendar", "/mail", "/browser", "/memories", "/notes",
  "/schedules", "/me", "/usage", "/health",
];

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: Object.fromEntries(
      prefixes.map((p) => [p, { target: API, changeOrigin: true, bypass: spaBypass }])
    ),
  },
  build: { outDir: "dist", sourcemap: false, target: "es2020" },
});
