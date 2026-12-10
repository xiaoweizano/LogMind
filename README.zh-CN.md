# LogMind

[English](README.md) | 简体中文

面向开发、运维和系统管理员团队的智能日志分析 Web 平台。V1 部署在单台 Linux 服务器（Docker Compose），团队多人通过浏览器使用。

流水线：上传或持续采集日志文件 → 统一解析（JSON / JSONL / CSV / Nginx access / syslog / 常见文本 / 多行堆栈）→ 标准化写入 ClickHouse → 全文检索 → 规则 / 聚类 / 统计异常检测 → 问题关联 → AI 辅助根因分析（云端默认关闭，脱敏 + 证据约束）→ 报告导出（HTML / PDF / JSON / CSV）。

确定性规则与统计分析不依赖 AI；AI 只给建议——不执行 Shell、不修改服务器、不自动修复生产环境。

## 功能

**文件接入与持续采集**

- 采集源类型：allowlist 目录（支持递归）、单文件 tail（5 秒快轮询）、Docker `json-file` 容器日志（宿主只读挂载，可选只读 `docker.sock` 自动发现容器）；采集启停即时对 scheduler 生效
- 可选跨采集批次的多行堆栈续接：未闭合堆栈块写入检查点并在下一轮拼接；默认关闭以避免事件悬挂
- 分块断点续传上传；单文件测试目标 10 GB；压缩包（`.zip` / `.tar.gz`）安全解压，限制成员数量、单文件大小、解压总量、压缩比与路径（防 Zip Slip / Zip Bomb）
- 服务端 allowlist 约束的目录扫描与持续监视；追加 offset 检查点化，重启后续采不重复
- 感知 logrotate：rename 与 copy-truncate 两种轮转、压缩归档只消费一次、device:inode 文件身份防止重复导入
- 任务取消、幂等重试、checkpoint 续跑；有界队列在写入变慢时产生背压

**解析与标准化**

- 自动识别 JSON、JSONL、CSV、Nginx access、syslog、常见文本格式（log4j、Go、.NET）与多行 Java 堆栈
- UTF-8 / UTF-8 BOM / GBK 编码；超长行保护；可人工指定解析器（forced_parser），不适用时自动回落
- 事件标准化（UTC 存储，保留原始时区/解析信息）写入按天分区的 ClickHouse；原始文件不修改，作为原始证据留存

**检索**

- OpenSearch 全文检索 + ClickHouse 聚合；查询语法：自由词、`"精确短语"`、字段过滤 `level:` `service:` `host:` `logger:` `trace_id:` `span_id:` `parser_name:`
- 结果关键词高亮（先转义再包裹，XSS 安全）；事件 ID / 原文 / 可分享查询链接一键复制——结果表格与详情抽屉两处入口
- 游标分页（不重不漏）、查询长度上限、按请求限流与超时；OpenSearch 故障时优雅降级（`os_skipped`），不影响查询返回
- 查询行为全量审计

**异常检测**

- 规则引擎完整 CRUD（全局规则=System Admin、项目级规则=Project Admin）；pattern/severity 变更使规则版本 +1，检测结果可追溯
- 模板聚类把重复行折叠为模式
- 按时间桶的统计突增检测
- Incident 关联把相关异常归并成问题，样本事件可下钻

**AI 辅助分析**

- Provider：Anthropic、OpenAI-compatible、自定义 OpenAI-compatible endpoint、本地 Ollama——密钥只存服务端（加密配置或环境变量），绝不返回浏览器
- 三层门禁：全局策略 → 项目策略 → 单次请求确认；云端 AI 默认关闭，管理员按全局/项目策略控制
- 敏感字段出服务端前先脱敏；发送范围、Provider、模型、数据处理方式在确认前明示
- 根因输出结构化分离 observations（事实）/ hypotheses（假设）/ unknowns（未知）/ recommendations（建议）；每条结论必须引用真实 `event_id`——伪造证据引用会被丢弃
- 追问对话有上下文窗口上限；所有外发 Provider 调用带 SSRF 防护（协议/端口/私网 IP 校验，禁重定向）
- AI 结果不能触发命令执行、自动修复或工具调用

**告警通知（Webhook）**

- 项目级通道：Slack / 企业微信 / 钉钉 / 飞书 / 自定义端点（HMAC-SHA256 签名）
- 新建异常组/问题事件时推送；事务性 outbox + 唯一去重键保证每个事件只投递一次
- 投递状态机：指数退避重试、超过上限放弃，通道与投递记录可查看最近错误；载荷只含摘要与深链，不含原始日志
- Webhook URL 走与 AI Provider 相同的 SSRF 防护（https、80/443、拒绝私网），签名密钥加密存储、只进不出

**导出与工作台**

- 检索结果导出 CSV / JSONL：服务端按游标翻页取数直到行数上限（默认 10 万）并流式下载；CSV 单元格公式注入防护
- 工作台面板按 用户×项目 自定义（服务端保存）：排序/隐藏/宽度、自定义查询面板
- 工作台 Dashboard 含系统健康卡片（组件状态与延迟、RSS、磁盘占用、队列深度、请求错误率、近 24h AI 用量——仅 System Admin）
- 报告快照导出 HTML / PDF / JSON / CSV，下载走服务端权限校验
- 独立任务列表页查看导入/采集任务状态

**平台与安全**

- 多用户 RBAC：全局 System Admin / User；项目级 Project Admin / Analyst / Viewer——所有查询与下载在服务端鉴权，按项目隔离
- 会话 + CSRF 防护、登录锁定、IP 维度限速、密码强度基线、登录审计记录 User-Agent
- 全量审计日志（时间 / 操作 / 结果 / 资源 / 操作人 / IP），管理员专页支持前缀过滤
- 导出文件 CSV 公式注入防护；磁盘水位保护；Nginx 层 CSP / Permissions-Policy 安全头
- 管理员指标端点（`/api/v1/admin/metrics`）：请求计数、错误率、耗时分桶、任务状态分布、Celery 队列深度、进程 RSS、数据盘占用、近 24h AI 用量——个别依赖不可用时标记降级，不阻断其余指标
- 保留闭环：OpenSearch ISM 策略（热态 → 只读 → 删除，周期由 `event_retention_days` 派生）、ClickHouse 分区 DROP 执行器、审计/报告清理——全部由 scheduler 周期执行且幂等

## 技术栈

| 层 | 选型 |
| --- | --- |
| 后端 | Python 3.12 + FastAPI + Celery（API / Worker / Scheduler 分进程，模块化单体） |
| 前端 | Vue 3 + TypeScript（strict）+ Vite + Element Plus |
| 元数据 | PostgreSQL 18（用户、项目、数据源、文件元数据、任务与 checkpoint、规则、AI 结果、审计） |
| 事件与统计 | ClickHouse（按天分区标准化事件） |
| 全文索引 | OpenSearch（可重建；绝不作为唯一数据来源） |
| 队列 / 缓存 | Redis（Celery broker/backend、短期缓存） |
| 入口 | Nginx（静态资源 + 反向代理 + 安全头） |
| 测试 | pytest（195）+ Vitest（44）+ Playwright（13 条 E2E） |
| 部署 | Docker Compose（8 服务）+ Nginx |

## 开发

后端（Python 3.12 + uv，需 PostgreSQL 可达）：

```bash
cd backend
uv sync --default-index https://pypi.org/simple
uv run pytest                            # 195 个测试，含真 PG 集成
uv run uvicorn app.main:app --port 8000
uv run python -m app.cli bootstrap-admin # 首次初始化管理员
```

前端（Node 22）：

```bash
cd frontend
npm ci
npm run dev              # http://localhost:5173（/api 代理到 :8000）
npm run test             # vitest
npm run build            # 类型检查 + 产物
```

质量门禁：

```bash
cd backend && uv run ruff check app tools && uv run mypy && uv run pytest
cd frontend && npm run lint && npm run typecheck && npm run test && npm run build
```

工具脚本（`backend/tools/`）：`gen_testdata.py`（可重复测试数据，最大 10 GB）、`bench_throughput.py` / `bench_10gb.py`（吞吐基准）、`reindex.py`（OpenSearch 重建）、`dev_seed.py`（标注 Demo 的演示数据）、`ci_status.py`。

品牌资产（`frontend/public/`）：`favicon.svg` 与 `brand-mark.svg` 为 SVG 源文件；`favicon.ico`、PNG favicon、`apple-touch-icon.png`、PWA 图标（`icons/`）与 `site.webmanifest` 由源文件生成：`cd frontend && npm i --no-save sharp && node tools/generate-icons.mjs`。主题色在 `frontend/src/styles/main.css`（`--el-color-primary` 与 `--lm-*` 变量）。

运维脚本（`deploy/scripts/`）：`install.sh`、`backup.sh`、`restore.sh`、`doctor.sh`。

CI（GitHub Actions）：backend（真 PG service 容器集成测试）/ frontend / integration（compose 全栈 + 迁移 + readiness + 运行时冒烟）。

文档：

| 文档 | 内容 |
| --- | --- |
| `docs/PRODUCT_SPEC.md` | 产品需求与冻结范围 |
| `docs/ARCHITECTURE.md` | 技术架构与导入流水线 |
| `docs/DATA_MODEL.md` | 数据模型与存储设计 |
| `docs/API_AI_SPEC.md` | API 与 AI Provider / 脱敏 / 证据约束 |
| `docs/SECURITY_DEPLOYMENT.md` | 安全基线与部署要求 |
| `docs/ACCEPTANCE.md` | 验收标准 |
| `docs/OPERATIONS.md` / `docs/USER_GUIDE.md` | 运维手册 / 用户手册 |
| `docs/adr/` | 架构决策记录 |
| `tasks/IMPLEMENTATION_STATUS.md` | 实施状态与发布门槛对照 |

## 数据存放位置

| 存储 | 内容 |
| --- | --- |
| 原始文件 | 部署主机持久化卷上的原始日志（`LOGMIND_DATA_DIR`，生产为 `/var/lib/logmind`）——不修改，是原始证据来源 |
| PostgreSQL | 用户、角色、项目、数据源、文件元数据、任务状态与 checkpoint、规则、AI 结果、审计日志 |
| ClickHouse | 标准化日志事件（按天分区）与聚合统计——事件主存储 |
| OpenSearch | 全文检索索引，随时可从 ClickHouse 重建 |
| Redis | Celery broker/result backend 与短期缓存——绝不作为唯一事实来源 |
| 前端镜像 | 构建产物 SPA 静态资源 + Nginx 统一入口 |

导入 checkpoint 只在相应批次成功持久化后才推进，中断的导入续跑时既不重复也不丢失。

## 已知限制

- V1 按冻结决策仅单机部署：不做 Kubernetes、不做集群。IP 维度登录限速为进程内实现，多实例部署时才迁 Redis。
- 目录采集只监视服务器本机目录，没有远程 Agent。
- 跨库操作（PostgreSQL + ClickHouse + OpenSearch）没有分布式事务；一致性靠幂等写入 + 对账任务，而非 ACID。
- 批次在堆栈中间结束与"完整单行"在 EOF 无法区分；默认 EOF 即 flush，避免事件永久悬挂（已知持续写入的场景可用显式续接原语）。
- AI 脱敏是启发式而非完美方案。敏感项目启用云端 Provider 前请先评估明示的发送范围；不确定时用本地 Ollama。
- 本 README 中的吞吐数据（28k events/s，单进程流水线基准）与 20k 行/秒全链路目标依赖特定硬件和数据集——不是无条件保证。10GB 单文件、3–5 并发导入、搜索 P95、采集延迟的全链路实测仍需专用硬件环境。
- Element Plus 为全量引入，主 chunk 超过 500 kB；按需引入已列入优化项。

## 免责声明

- 日志中常含密钥、凭据和个人数据。采集什么、谁能访问、存在哪里由使用者负责；请勿导入无权处理的日志。
- 启用云端 AI Provider 并确认请求后，明示的脱敏证据子集会发送给该服务商。服务商如何存储与使用这些数据超出本项目控制范围。请自行评估服务商可信度，或将 AI 保持在本地。
- AI 输出仅为建议，可能出错。结论区分事实、假设与未知并引用可核验的事件 ID，但不构成专业建议。采取行动前请自行核实——LogMind 绝不自行执行修复操作。
- 本 README 中的性能数据基于特定硬件与数据集测得，不构成性能保证。
- 本软件按「现状」提供，不附带任何明示或暗示的担保。请自行备份数据；对因使用本软件造成的数据丢失或安全事件，作者不承担责任。完整条款见下方 GPL-3.0。

## 第三方与致谢

基于 FastAPI、Celery、SQLAlchemy、Alembic、clickhouse-connect、opensearch-py、Vue、Vite、Element Plus、Playwright 及 PostgreSQL、ClickHouse、OpenSearch、Redis 生态构建。版权归各自作者所有，依赖按其原始许可分发。

## 许可

GPL-3.0，见 [LICENSE](LICENSE)。
