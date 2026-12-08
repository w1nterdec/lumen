# 硬化记录 · 2026-12-08

针对代码审查（P0 七项 / P1 五项 / P2 若干）的落地情况。每条都注明**改在哪**和**怎么验**。

## P0 · 正确性与安全

### 1. 任务双跑竞态 ✅

`server/api/app/engine.py` · `run_task()`

原来 `if task.status == queued: task.status = running` 是 check-then-act：
双击 approve、`run-now` 与 worker 轮询、API 兜底与 worker 同时触发，两个执行者
都能通过检查 → 同一任务双跑，读步骤重复执行、token 重复计费。

现在改成原子认领：

```python
claimed = (db.query(Task)
           .filter(Task.id == task.id, Task.status == TaskStatus.queued)
           .update({Task.status: TaskStatus.running}, synchronize_session=False))
db.commit(); db.refresh(task)
if claimed == 0:
    return task          # 已被别的执行者抢走
```

### 2. approve 同步执行阻塞 HTTP ✅

`engine.py` · `decide_approval()`

批准后原来直接 `run_task(...)`，含模型调用的步骤会把 HTTP 请求挂几十秒。
现在 `transition_task(queued)` + `enqueue_task()` 立即返回；只有 Redis 不可用时
才退回进程内执行（queue 的断路器已有 30 秒快速失败）。

### 3. 用量统计时区 + 并发 ✅

`server/api/app/usage.py`

* `date.today()` → `utc_day()`（`datetime.now(timezone.utc)`）。原来在 UTC+8 下，
  早八点后的每一次调用都记到「明天」，日上限被错位消耗。
* `record_usage()` 改原子自增；行不存在时 INSERT，撞唯一约束则回滚重试为自增。
* `daily_tokens_used()` 改 `func.sum` 聚合——它在**每次模型调用前**都会跑。

### 4. 认证接口限流 ✅

新增 `app/ratelimit.py`（Redis INCR + EXPIRE，不引新依赖）：
`/auth/login`（5 次/5 分钟，按邮箱+IP）、`/auth/register`、
`/auth/email-code/request`（3 次/5 分钟）。Redis 不可用时放行并 warning。

### 5. JWT 吊销 ✅

新增 `app/revocation.py`：签发 refresh 时把 `jti` 落 Redis（TTL = token 剩余寿命），
刷新时校验在册性，旋转后作废旧 jti，删号时 `forget_all()` 清空。
登记放在 `security.create_refresh_token()` 内部——签发点有两处（密码登录 +
邮箱验证码登录），放路由里必漏一个。

### 6. 生产配置强校验 ✅

`app/main.py` · `lifespan` → `_validate_production_config()`

`environment=production` 时缺 `CREDENTIALS_FERNET_KEY` 或 `JWT_SECRET` 强度不足
直接 `RuntimeError` 启动失败。原来 fernet key 缺失会运行时生成 dev key，
重启后已加密的 IMAP 凭据永远解不开，且没人知道，直到用户报障。

### 7. 磁盘写入配额 ✅

`app/config.py` 新增 `max_file_bytes`（5 MB）、`drive_user_quota_bytes`（200 MB）；
`app/connectors.py` 的 `drive.create_file` 写入前检查，统计含回收站里尚未 GC 的文件。

## P1 · 可靠性与运维

### 8. SSE 心跳 ✅

`app/routers/chat.py`：`asyncio.wait_for(agen.__anext__(), timeout=15)`，
超时发一行 `: ping\n\n`（SSE 注释，客户端天然忽略）。首 token 前的静默期不再被
Caddy / 运营商 NAT 判定为死连接。

### 9. 回收站 GC ✅

`server/worker/main.py` · `_trash_gc()`，每小时随调度轮询跑一次：
扫 `recycle_expires_at < now`，删盘上文件 + 删行。原来只写标记没有清理者，
「30 天自动清空」是空承诺。

### 10. 备份加密 ✅

`infra/backup.sh`：设置 `BACKUP_AGE_RECIPIENT` 即用 `age` 加密并 `shred` 明文；
retention 同时清理 `.tar.gz.age`。未设置时行为不变。

### 11. CI ✅

新增 `.github/workflows/ci.yml`：API 跑 `pytest`（SQLite，无需 services）、
Web 跑 `tsc -b` + `vite build`、compose 跑 `docker compose config` 语法校验。

### 12. 容器降权 + 端口收敛 ✅

两个 Dockerfile 加 `useradd + USER lumen`（uid 10001）；
`docker-compose.yml` 的 `8000:8000` 改 `expose`，调试映射移入
`docker-compose.dev.yml` 并绑 `127.0.0.1`。

## 额外发现（审查报告未提及）

`alembic/versions/0007_muse_alignment.py` 在 `create_table` 之后单独调用
`op.create_unique_constraint()`，SQLite 不支持 `ALTER TABLE ADD CONSTRAINT` →
`alembic upgrade head` 在 SQLite（dev / CI）上直接 `NotImplementedError`，
`tests/test_migrations.py` 在改动前就是红的。已把唯一约束写进建表语句。

## 验证

```
改动前  57 passed, 1 failed（test_migration_up_and_down）
改动后  68 passed（原 58 + 新增 10 条硬化用例）
前端    npm ci && npm run typecheck && npm run build → rc=0（gzip 73 KB）
```

新增用例 `server/api/tests/test_hardening.py`：UTC 计费日、用量自增不丢更新、
限流触发与 fail-open、refresh 登记/作废/清空、配额统计含回收站文件。

## 未做（有意留下）

* **planner 重规划**（P2 #13）：需要 agent loop 设计，改动面比前面这些加起来都大，
  单独一个 PR 做。
* **connectors.py 拆分**（P2 #14）：纯结构重构，等新增 CalDAV/S3 时一起做更划算。
* **记忆向量检索**（P2 #15）：要引 embedding 模型与 pgvector，属于产品升级不是加固。
* **metrics 端点**（P2 #16）：`prometheus-client` 一行依赖 + 四个计数器，做之前先确定
  是否真的会接 Grafana，否则只是多一个没人看的端点。