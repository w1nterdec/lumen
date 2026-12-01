import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
var API = process.env.LUMEN_API || "http://127.0.0.1:8020";
export default defineConfig({
    plugins: [react()],
    server: {
        port: 5173,
        proxy: Object.fromEntries([
            "/auth", "/conversations", "/tasks", "/approvals", "/connectors", "/drive",
            "/todos", "/calendar", "/mail", "/browser", "/memories", "/notes",
            "/schedules", "/me", "/usage", "/health",
        ].map(function (p) { return [p, { target: API, changeOrigin: true }]; })),
    },
    build: { outDir: "dist", sourcemap: false, target: "es2020" },
});
