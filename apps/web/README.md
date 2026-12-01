# Lumen Web / APK 前端

React 18 + Vite + TypeScript，无 UI 框架依赖，样式是手写的一套「液态玻璃」设计系统。

## 跑起来

```bash
cd apps/web
npm install
npm run dev          # http://127.0.0.1:5173，默认代理到 127.0.0.1:8020
LUMEN_API=http://<后端> npm run dev   # 指向别的后端
```

后端同域部署（Caddy 反代）时直接 `npm run build`，把 `dist/` 交给 Caddy；APK 里则在登录页填后端地址。

## 设计

- 暗底 (#07080b) + 半透明玻璃层（backdrop-filter 24px）+ 1px 高光内描边
- 极低对比度的柔光背景，34 秒缓慢漂移；叠一层 3.5% 颗粒让玻璃有材质
- 玻璃卡片跟随指针产生径向高光（`--mx/--my`），按下有 0.98 缩放回弹
- 强调色是暖金 #d8a657（不是常见的紫蓝 AI 渐变），次要色鼠尾草绿
- 全部动效 180–260ms，`cubic-bezier(.22,1,.36,1)`，尊重 `prefers-reduced-motion`

## 页面

| 路由 | 内容 |
|---|---|
| `/` | 对话：会话列表、SSE 流式、断线后回读历史 |
| `/tasks` | 任务：状态机按钮（暂停/恢复/取消/重试）、步骤时间线、单步撤销 |
| `/approvals` | 审批：待处理/历史，L3 二次确认，"总是允许"与撤销授权 |
| `/data` | 待办 / 日历 / 笔记 / 邮件草稿 / 云盘 / 记忆 |
| `/me` | 连接器、用量、导出、删号、服务器地址 |

## 不做的事

- 不造假数据：所有列表都来自后端，503 就显示 503
- 不在前端做权限判断：审批级别、可撤销性都由后端给
- 不打包无用的 UI 库：总共 43 个模块，gzip 后 63KB

## APK

```bash
npm run build
npx cap sync android
cd android && ./gradlew assembleDebug
# 产物：android/app/build/outputs/apk/debug/app-debug.apk
```

APK 的 origin 是 `https://localhost`，后端需要放行 CORS（`CORS_ORIGINS` 环境变量，默认已包含）。

## 端到端验收

```bash
node scripts/e2e.mjs http://127.0.0.1:5173 http://127.0.0.1:8020
# 真注册 → 真发一条消息 → 五个页面截图到 /tmp/lumen-shots
```