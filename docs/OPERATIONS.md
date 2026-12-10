# LogMind V1 运维手册

> 适用范围：单台 Linux 服务器，Docker Compose 部署（CLAUDE.md 冻结架构）。
> 性能数字均为目标值，需按 ACCEPTANCE §1 记录实测环境。

## 1. 全新部署

前置：Docker Engine + compose 插件；端口 80（或反向代理 TLS）；磁盘按保留策略评估。

```bash
git clone <repo> /opt/logmind-src && cd /opt/logmind-src
sudo bash deploy/scripts/install.sh          # 检查环境、生成 /opt/logmind/.env（600）、启动、迁移
cd /opt/logmind-src/deploy
docker compose --env-file /opt/logmind/.env -f docker-compose.prod.yml \
  exec -T api python -m app.cli bootstrap-admin   # 交互式创建首个系统管理员
```

验证：`bash deploy/scripts/doctor.sh`；浏览器访问 `http://<host>/`。

TLS：由外部反向代理终结后转发到 frontend:80；Nginx 配置示例见 `deploy/nginx/`。

### 1.1 采集相关挂载与开关（V1.1）

`docker-compose.prod.yml` 的 scheduler 已预置以下只读挂载，按需启用：

| 环境变量 | 默认 | 说明 |
| --- | --- | --- |
| `HOST_DOCKER_LOG_DIR` | `/var/lib/docker/containers` | 宿主容器日志目录，挂载到容器内 `/host/docker/containers:ro` |
| `HOST_DOCKER_SOCKET` | `/var/run/docker.sock` | 可选：只读 docker.sock，用于「容器发现」 |

应用侧开关（`.env`）：

- `LOGMIND_DOCKER_DISCOVERY_ENABLED=1`：经 docker.sock 枚举运行中容器的日志路径。
  注意 **只读挂载 docker.sock 等价于对宿主的极高权限**，仅在管理员确认后开启；
  关闭时只能按已登记目录扫描。
- `LOGMIND_FILE_TAIL_POLL_SECONDS`（默认 5）：单文件 tail 的轮询间隔。
- `LOGMIND_COLLECTION_CROSS_BATCH_MULTILINE=1`：跨采集批次拼接多行堆栈。默认关闭
  （日志停止增长时最后一个未闭合事件会一直等待）；仅对确认持续写入的源开启。

## 2. 升级与回滚

- 升级前：执行一次备份（见 §3）；`git pull` 后重新运行 `install.sh`（可重复执行）。
- 数据库迁移：升级过程自动执行 `alembic upgrade head`。
- **回滚**：镜像回退（`LOGMIND_VERSION=<旧 tag>` 重新 up）；若新迁移已执行且不兼容旧代码，
  使用 `alembic downgrade <revision>`（务必先备份）。禁止在未验证兼容性时跳级降级。
- 迁移失败：容器 `api` 日志会包含 Alembic 错误；恢复方式 = 备份恢复（§3）或手工
  `alembic downgrade`；不要直接改 production 表结构。

## 3. 备份与恢复

```bash
sudo bash deploy/scripts/backup.sh            # 默认输出 /var/backups/logmind/<时间戳>/
sudo bash deploy/scripts/restore.sh /var/backups/logmind/<时间戳>/
```

- 备份范围：PostgreSQL（唯一事实）、原始文件卷、`.env`（含 LOGMIND_SECRET_KEY）。
- ClickHouse/OpenSearch 不在常规备份内：CH 事件按保留策略过期；OS 索引可从 CH 重建
  （`tools/reindex.py`）。如需 CH 冷备，另行挂快照卷。
- **RPO/RTO**：未实测前不承诺具体数值；建议每日备份 + 备份校验（脚本内置 sha256）+ 季度演练。
- LOGMIND_SECRET_KEY 丢失影响：AI Provider 密钥不可解密、CSRF 失效（用户需重新登录）。

## 4. 日常巡检（doctor）

```bash
bash deploy/scripts/doctor.sh
```

关注点：容器是否全部 healthy / readiness 200 / queued 任务积压 / 磁盘水位。

`GET /api/v1/admin/metrics`（系统管理员）新增：

- `data_sources`：`<类型>:<状态>` → 数量（如 `directory:active`）。
- `notifications`：投递状态分布（`pending` / `sent` / `gave_up`）；`pending` 持续增长
  说明积压。
- `scheduler`：调度器心跳 `{last_heartbeat_at, age_seconds, stale}`。`stale=true`
  表示调度器超过约 90 秒未执行循环（采集、重试、保留策略都会停摆）。

## 5. 常见故障处理

| 现象 | 排查 | 处理 |
| ---- | ---- | ---- |
| readiness 503 | `/api/v1/health` 看哪个组件 degraded | 对应容器日志；CH/OS 不可用时导入会自动降级/重试 |
| 任务大量 queued | broker（Redis）是否可达；worker 是否存活 | 修复 Redis 后 scheduler 每 30s 自动重投 |
| 磁盘水位告警 | 定位是 raw 卷还是 CH 卷 | 优先按保留策略清理（禁止未经授权删原始日志）；扩容 |
| 登录被锁定 | `audit_logs` 中 `auth.account_locked` | 等待锁定期结束（默认 15 分钟，可配置） |
| OpenSearch 索引落后 | `task_batches` 中 `os_skipped` 批次 | 恢复 OS 后 `tools/reindex.py` 全量重建 |
| 通知投递积压 | `/admin/metrics` 的 `notifications.pending`；调度器心跳是否 stale | 先修 Redis/broker 与调度器；再看「通知」页投递记录的 `last_error`（远程拒绝/超时/签名错误） |
| 采集不推进 | 数据源「采集」开关是否开启；路径是否仍在 allowlist；`/admin/metrics` 心跳 | 开启开关；重登记 allowlist；文件被重建时 device:inode 变化会自动开启新代次 |

## 6. 保留策略

- 原始日志：按用户保留策略；**不允许未经授权删除原始日志释放空间**。
- ClickHouse 分区：按月；可用 `ALTER TABLE events DROP PARTITION` 实施保留策略（scheduler 任务，
  Phase 9+）。
- 报告文件：跟随 reports 目录，删除报告 API 会级联删除文件。

## 7. 安全基线核对

- 仅 frontend 暴露端口；数据库/Redis/CH/OS 不映射公网。
- `.env` 权限 600；密钥不入前端/日志/错误响应（有测试覆盖）。
- 云端 AI 默认全局关闭；启用需 admin 配置 Provider + 项目策略显式开启（三层门禁）。
- 全部权限变更、登录事件、AI 调用、报告下载、检索导出、Webhook 变更/测试均有审计
  （`/api/v1/audit-logs`）。
- 出站 Webhook：URL 双重 SSRF 校验（仅 https、80/443、拒绝私网）、不跟随重定向；
  签名密钥加密存储且不回传前端；推送内容不含日志正文。
- docker.sock 只读挂载是高权限操作，默认不开启容器发现。
