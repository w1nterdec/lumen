# Lumen 部署纪要（本机实测）

## 依赖
- Python 3.10（系统 python3），venv 装 `server/api/requirements.txt`（去掉 psycopg2）
- 不用 Docker/Postgres：单机用 SQLite，够用到几百用户量级
- Redis 缺失时 /health 报 degraded，不影响对话与任务

## 步骤
```bash
cd /root/lumen-api                     # 或任意目录
python3 -m venv .venv
./.venv/bin/pip install -r requirements.sqlite.txt
cp .env.example .env                   # 填 JWT_SECRET / CREDENTIALS_FERNET_KEY / 模型 key
./.venv/bin/alembic upgrade head
```

## 服务
`infra/lumen-api.service` → `~/.config/systemd/user/lumen-api.service`，监听 127.0.0.1:8021。
对外用 Cloudflare 隧道：`lumen.example.com → http://localhost:8021`。

## 手机端
APK 首次启动在登录页填 `https://lumen.example.com`（origin 是 `https://localhost`，后端 CORS 已放行）。

## 坑
- Cloudflare 会拦没有浏览器 UA 的请求（403 error 1010）：脚本调用要带 UA
- compileSdk 必须是 37（androidx 依赖要求），SDK 包名是 `platforms;android-37.0`，需软链成 `android-37`
- 构建需 JDK 21（Java 17 报 `invalid source release: 21`）
