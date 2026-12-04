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

> 开发时可以直接在地址栏打开 `/tasks`、`/approvals` 这类路由：dev 代理按 `Accept` 头区分
> 页面导航和接口请求，导航请求会回落到 `index.html`（见 `vite.config.ts` 的 `spaBypass`）。

## 目录结构

```
src/
├── api.ts              # 接口客户端：超时、401 刷新、AbortSignal、SSE
├── auth.tsx            # 会话状态：本地缓存 + 静默校验
├── App.tsx             # 路由、外壳、桌面侧栏、错误边界
├── components/         # 通用件：Glass / Sheet / Segmented / Toast / 状态视图
├── hooks/              # useAsync / usePolling / useFocusTrap / useMediaQuery
├── lib/format.ts       # 时间、相对时间、文件大小
├── pages/              # 五个页面
└── styles/
    ├── tokens.css      # 设计令牌（颜色/字阶/间距/圆角/动效）
    ├── base.css        # 重置、排版、氛围层、应用骨架、可访问性
    ├── components.css  # 按钮/表单/徽章/列表/导航/抽屉/Toast
    └── pages.css       # 对话、任务时间线、审批、登录
```

样式只允许通过 `tokens.css` 里的变量取值，组件里不写死颜色。

## 设计

方向：**冷中性炭黑 + 单一黄铜强调**（Editorial Dark / Brass）。

- 底色是中性偏冷的炭黑 `#08090b`，不带棕黄底噪 —— 底色一泛黄，黄铜就浑，
  整屏发脏。这是上一版最大的问题
- 氛围只三层：顶部一束冷环境光、左下一点黄铜暖光、四角暗角，再叠 2.5% 颗粒
- 黄铜 `#c9a063` 是全站唯一强调色，按 60/30/10 使用：只出现在主按钮、
  当前导航项、用户消息、状态点，一屏不超过三处
- 玻璃（`backdrop-filter`）只给真正浮起来的层用：导航、输入条、抽屉；
  普通卡片用 1px 描边 + 内高光 + 微渐变，不再整页盖玻璃
- 标题用**细字重衬线**（Iowan / Palatino / Songti SC / SimSun），正文用
  苹方 / 鸿蒙 / 雅黑；数字和代码用等宽并开 `tabular-nums`
  不引 webfont：国内网络、APK 体积、首屏预算都不划算
- 对话是编辑式排版：AI 消息不加气泡框，靠头像、署名和留白承载；用户消息
  收成黄铜实心块。连续多条 AI 消息只显示一次署名
- 动效 120–480ms，`cubic-bezier(.16,1,.3,1)`，只动 `transform` / `opacity`，
  尊重 `prefers-reduced-motion`
- 窄屏是底部图标+文字导航，≥1024px 变左侧竖排侧栏，≥1180px 对话页多一列会话列表

## 页面

| 路由 | 内容 |
|---|---|
| `/` | 对话：会话列表、SSE 流式、停止生成、失败重发、断线后回读历史 |
| `/tasks` | 任务：状态机按钮（暂停/恢复/取消/重试）、步骤时间线、单步撤销、运行中自动轮询 |
| `/approvals` | 审批：待处理/历史，L3 二次确认（6 秒自动作废），"总是允许"与撤销授权 |
| `/data` | 待办 / 日历 / 笔记 / 邮件草稿 / 云盘 / 记忆 |
| `/me` | 连接器、用量、导出、删号、服务器地址 |

## 可访问性

- 正文对比度 ≥ 4.5:1（`--ink-faint` 5.1:1，浅色说明文字也达标），界面控件 ≥ 3:1
- 全站 `:focus-visible` 黄铜描边；无鼠标操作也能走完所有流程
- 触屏上所有可点元素 ≥ 44×44；分段控件支持左右方向键
- 抽屉有 `role="dialog"` + 焦点陷阱 + Esc 关闭 + 关闭后焦点归还
- 状态不只靠颜色：徽章的指示点用圆形/方形/菱形区分
- 空态和错误态分开：接口挂了显示原因 + 重试，不再假装"这里还是空的"
- 不禁用页面缩放；`prefers-reduced-motion` 下关闭全部动效

## 不做的事

- 不造假数据：所有列表都来自后端，503 就显示 503
- 不在前端做权限判断：审批级别、可撤销性都由后端给
- 不打包无用的 UI 库：总共 53 个模块，gzip 后 JS 68.7KB + CSS 5.9KB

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
