# LogMind V1 — Phase 0 技术评估与实施计划

- 日期：2026-12-02
- 性质：Phase 0（仓库勘察与工程决策）核心交付物。经用户确认后转 Accepted。
- 配套决策记录：`docs/adr/ADR-0001` ~ `ADR-0004`。

---

## 1. 仓库与环境勘察结果

### 1.1 仓库现状

- 仓库仅含规格文档（CLAUDE.md、README.md、docs/ 6 份、tasks/ 2 份），**无任何代码**。
- **Git 未初始化**（`git status` → not a git repository）。git init 列入 Phase 0 待执行项。

### 1.2 开发环境（Windows 10 Pro 22H2，win32）

| 项 | 状态 | 影响 |
| ---- | ---- | ---- |
| Git | 2.55.0 ✓ | 已配置代理 `http://192.168.1.2:7890` |
| Python | 3.12.13 ✓（uv 管理） | 满足冻结"Python 3.12+" |
| uv | 0.10.8 ✓ | 依赖锁定工具链（uv.lock） |
| Node / npm | v22.14.0 / 10.9.2 ✓ | 满足 Vite 8 要求 |
| **Docker** | **未安装** ✗ | **Phase 1 阻塞项，见 D1** |
| WSL2 | 未见安装迹象 | Docker Desktop 前置条件 |
| 磁盘 | F: 可用 200 GB | 10GB 测试数据与镜像存储充足 |
| 网络 | 国际网直连不可达；经代理 `192.168.1.2:7890` 可达 PyPI/npm（已验证 200） | pip/uv/npm/镜像拉取必须配置 HTTPS_PROXY |

### 1.3 结论

可开始实施，但 **Docker 环境是 Phase 1 验收（compose 健康检查、集成测试）的硬前提**，
需要用户在方案 A/B/C 中选择（见 §9 D1）。

---

## 2. 技术架构可行性检查

**总判定：冻结架构可行，未发现需要变更冻结决策的问题。** 逐项核查：

| 检查项 | 结论 |
| ---- | ---- |
| 模块化单体 + API/Worker/Scheduler 分进程 | ✓ 标准成熟模式；Celery prefork 多 Worker 满足 3–5 并行导入；SSE 推送任务事件经 Nginx（`proxy_buffering off`） |
| 存储四件套职责（PG 元数据 / CH 事件 / OS 检索 / FS 原始文件） | ✓ 与 DATA_MODEL.md 分层一致；无职责冲突 |
| 跨库一致性（PG+CH+OS 无跨库事务） | ✓ 以"至少一次投递 + 稳定 event_id + ReplacingMergeTree 合并去重 + reconciliation 对账"落地，方案见 ADR-0003 |
| 10GB 单文件流式处理 | ✓ 8 MiB 二进制分块 + 增量解码（codecs incremental decoder 处理跨块多字节字符/GBK）+ 有界队列 + 批量写入；RSS ≤1GB 目标与该设计兼容 |
| 20,000 行/秒吞吐目标 | ⚠ 可达但非默认：须以 orjson、列式批量插入、避免逐行对象开销、多 Worker 并行达成；Phase 5 微基准尽早验证，未达标按 ACCEPTANCE §3 报告实测 |
| 单机 32GB 资源共存 | ⚠ 紧张但可行：CH ≤8G、OS JVM heap ≤8G、PG shared_buffers ≤2G、Redis ≤1G、API+Worker ≤6G，需 compose 资源上限防 OOM（见 R6） |
| 查询架构（语法 → AST → 安全 DSL） | ✓ 服务端解析器 + 强制 project scope/时间范围/limit/超时，规格已闭环 |
| AI 链路（Provider 抽象、脱敏、证据校验、降级） | ✓ 全部可确定性实现；AI 不可用不影响基础功能（AI 仅在独立任务链中调用） |
| 报告导出（HTML/PDF/JSON/CSV） | ✓ HTML 用 Jinja2；PDF 用 WeasyPrint（容器需 pango 系统库）；JSON/CSV 流式生成 |
| 实时目录采集（本机） | ✓ Scheduler 轮询 + offset/inode/generation 识别；仅覆盖本机挂载目录（规格已声明） |

---

## 3. 第三方依赖版本与兼容性检查

完整版本表、依据与验证点见 **ADR-0001**。关键结论（版本均为 2026-12-02 实查）：

1. **全链可用**：FastAPI 0.165 / SQLAlchemy 2.1.9 / Celery 5.7 / redis-py 8.2 /
   clickhouse-connect 1.14 / opensearch-py 3.2 均支持 Python 3.12，且与
   ClickHouse 26.8 LTS / OpenSearch 3.10.1 / PostgreSQL 18 / Redis 8 配套。
2. **TypeScript 必须锁 6.0.3**：npm latest 已是 7.0.2（Go 重写版），Vue 工具链
   （vue-tsc）完整支持自 7.1（beta）；用 TS 7 会破坏 SFC 类型检查。
3. **三处组合需 Phase 1 冒烟验证**（有降级路径，不阻塞）：
   celery+kombu × redis-py 8.2；opensearch-py 3.2 × server 3.10.1（minor 偏差）；
   pytest 9 × pytest-asyncio 1.5。
4. **WeasyPrint 70** 需容器安装 pango/cairo（Dockerfile 处理）。
5. **ClickHouse 26.3+ async_insert 默认开启**：写入会话显式关闭以保证
   checkpoint 语义（ADR-0003）。
6. drain3 0.9.11 维护不活跃：经 `detection/template_mining` 抽象隔离，
   规格允许替换，风险受控。

---

## 4. 项目目录结构设计

见 **ADR-0002**。要点：monorepo（backend / frontend / deploy / docs / tasks）；
backend 为 uv 项目，包结构遵循 ARCHITECTURE.md §4；frontend Vue3+Vite8+TS6；
deploy/ 收敛 compose、Dockerfile、Nginx、运维脚本；CI workflow 一个。

---

## 5. 数据库与存储方案检查

见 **ADR-0003**。逐组件结论：

| 存储 | 方案检查结论 |
| ---- | ---- |
| PostgreSQL 18 | DATA_MODEL.md 全部实体可直接落地；新增 `sessions` 表（ADR-0004）；Alembic 全量管理；审计单表 + 归档任务 |
| ClickHouse 26.8 LTS | `ReplacingMergeTree(ingest_time)` + `ORDER BY (project_id, event_time, source_id, event_id)` + 按月分区；查询层统一去重；`event_id FixedString(64)` 幂等键 |
| OpenSearch 3.10.1 | 月索引模板 + alias、`dynamic: strict` 显式 mapping、`_id = event_id` upsert 幂等、ISM 保留策略、可从 CH 重建 |
| Redis 8 | 仅 broker/result（TTL）+ 短期缓存；任务真相在 PG |
| 文件系统 | 按 DATA_MODEL.md `/data/logmind/{raw,staging,reports,temp}`；随机 storage key；dev 用 `LOGMIND_DATA_DIR`（gitignore 的 `.data/`），prod 挂载 `/var/lib/logmind/` |

checkpoint 状态机：批次 `pending → ch_committed → os_committed|os_skipped → committed`，
offset 仅 committed 后推进；对账任务补偿 skipped/悬挂批次。

---

## 6. 分阶段开发计划

阶段划分沿用 `tasks/DEVELOPMENT_PLAN.md`，此处补充依赖关系、交付物与粗估工作量
（人日为单开发者粗估，仅供排期参考；每阶段完成必须更新 IMPLEMENTATION_STATUS.md）：

| 阶段 | 目标 | 前置 | 关键交付 | 粗估 |
| ---- | ---- | ---- | ---- | ---- |
| P0 | 勘察与工程决策 | — | 本评估、ADR×4、版本锁定、git init | 0.5d |
| P1 | 工程骨架与本地环境 | P0、**Docker 环境（D1）** | backend/frontend 骨架、compose、Alembic 初始迁移、健康检查、统一错误格式、CI | 2–3d |
| P2 | 用户、项目与权限 | P1 | bootstrap-admin、session 登录、RBAC 依赖、审计、前端登录/用户/项目页 | 3–4d |
| P3 | 文件接入与原始存储 | P2 | 分块上传 API、安全存储、ZIP/GZIP 安全解压、文件元数据/generation、上传 UI | 4–5d |
| P4 | 解析与标准化 | P3 | 分块 Reader、多编码、多行合并、Parser Registry、6 类解析器、事件 schema | 5–7d |
| P5 | 异步流水线与大文件可靠性 | P4 | Celery 任务链、CH batch writer、checkpoint、幂等 event_id、取消/重试、背压、10GB 生成器 | 5–7d |
| P6 | 搜索与日志浏览器 | P5 | CH/OS 查询层、安全查询语法、索引写入/重建、游标分页、Explorer UI | 5–7d |
| P7 | 异常检测、聚类与关联 | P6 | 规则引擎、Drain3 聚类、统计窗口、异常组/Incident、时间线、操作审计 | 4–6d |
| P8 | AI 混合分析 | P7 | Provider×3、脱敏引擎、Context Builder、结构化输出校验、证据校验、对话 UI | 5–7d |
| P9 | 实时目录采集 | P5 | allowlist、目录扫描、rotation/copy-truncate、offset 续采、状态推送 | 4–5d |
| P10 | 报告与工作台 | P7/P8 | Dashboard 聚合、报告快照、HTML/PDF/JSON/CSV、报告中心 UI | 3–4d |
| P11 | 安全、压测、部署与发布 | 全部 | 全量安全测试、10GB/并发/P95 压测、故障注入、备份恢复演练、Linux 全新部署、RC 检查 | 5–8d |

总计约 45–63 人日（粗估）。串行依赖为主，P9/P10 可与 P8 并行。

---

## 7. 每阶段测试与验收方案

测试基建自 P1 建立（pytest+uv、Vitest、Playwright、ruff、mypy、CI）。
每阶段验收标准与 `docs/ACCEPTANCE.md` 条目对应：

| 阶段 | 测试类型（命令级） | 验收标准（exit criteria） |
| ---- | ---- | ---- |
| P0 | 本评估评审 | 决策与冻结方案一致；依赖兼容性有依据（ADR-0001） |
| P1 | `docker compose up -d` 全容器 healthy；`alembic upgrade head`；`pytest`（app 冒烟）；`npm run build` + `vitest run`；CI 全绿 | 全新 clone 按文档可启动；`/healthz` 汇总 PG/Redis/CH/OS 状态；ADR-0001 五项兼容性冒烟通过 |
| P2 | pytest：角色矩阵（4 角色正/反用例）、跨项目 IDOR、审计写入；Playwright：登录/登出/改密 | ACCEPTANCE §2"登录和团队权限"全条目；Viewer 只读；越权返回拒绝/不存在 |
| P3 | pytest+集成：上传分块/断点、特殊文件名、路径穿越、Zip Slip/Zip Bomb fixture、配额；并发上传 | ACCEPTANCE §2"文件导入"全条目；恶意样本全部被拒且有审计 |
| P4 | 单测 golden samples：JSON/JSONL/CSV/Nginx/syslog/堆栈 × UTF-8/BOM/GBK；hypothesis 模糊测试跨块边界与超长行 | ACCEPTANCE §2"解析"全条目；每事件可追溯 file_id+byte/line range；未识别行不丢弃 |
| P5 | 故障注入：批次中 kill -9 worker 后恢复；重复投递去重断言；RSS 采样（psutil）；20k 行/秒微基准（记录实测） | ACCEPTANCE §2+§4：恢复无不可控重复；checkpoint 不越过未提交批次；性能实测数据留档 |
| P6 | pytest：固定查询集正确性、游标分页不变量（不重不漏）、DSL 注入样本、超时/上限；集成：索引写入失败重试与重建工具 | ACCEPTANCE §2"检索"全条目；越权搜索拒绝 |
| P7 | 单测 golden dataset：规则命中、聚类归并、构造突增；重复导入幂等断言；操作审计 | ACCEPTANCE §2"异常检测"全条目 |
| P8 | 单测：脱敏测试集（多正则+一致性替换）、schema 校验、伪造 event_id 拒绝；契约测试（录制 fixture）+ Ollama 本地实测（可选）；取消/超时/429/5xx 状态 | ACCEPTANCE §2"AI"全条目；未启用外发零云端请求（mock 断言） |
| P9 | 集成：rename/copy-truncate/压缩归档脚本化轮转场景；kill 采集进程后从 checkpoint 续采；allowlist 逃逸尝试 | ACCEPTANCE §2"实时目录采集"全条目 |
| P10 | 单测：报告快照数据一致性；权限：无权下载拒绝；四格式导出内容断言 | ACCEPTANCE §2"报告"全条目 |
| P11 | 全量安全套件（§5）；10GB/3–5 并发/P95/5 秒延迟压测（记录硬件与数据集）；故障注入（§4）：Redis 重启、CH/OS 不可用、磁盘满；备份恢复演练；Linux 全新机部署 | ACCEPTANCE §7 发布门槛全部满足，性能数据如实记录 |

---

## 8. 技术风险清单

| # | 风险 | 等级 | 缓解 |
| ---- | ---- | ---- | ---- |
| R1 | 本机无 Docker/WSL2，P1 起集成测试无法本地执行 | **阻塞（待 D1）** | 方案 A/B/C 见 §9 |
| R2 | 国际网需经代理 192.168.1.2:7890；代理不可用则依赖安装/镜像拉取全部中断 | 中 | uv/npm/CI/部署环境统一配置代理；记录在安装文档 |
| R3 | celery 5.7+kombu × redis-py 8.2 兼容性未实测 | 低 | P1 冒烟；降级路径：按 kombu 支持范围锁 redis-py |
| R4 | opensearch-py 3.2.0 与 server 3.10.1 minor 偏差 | 低 | P1 健康检查 + P6 集成确认；官方声明 3.x 兼容 |
| R5 | TS7 生态迁移风险 | 低 | V1 锁 TS 6.0.3；TS 7.1 stable + vue-tsc 适配后再升级 |
| R6 | 单机 32GB 共存 9 容器内存紧张 | 高 | compose 硬性内存上限（CH 8G/OS heap 8G/PG 2G/Redis 1G）；压测环境建议独立硬件；不足时提前告知用户 |
| R7 | 20k 行/秒 Python 吞吐目标未达 | 中 | P5 即跑微基准；优化顺序：orjson/列式插入/批量大小/Worker 并行；未达标如实报告（ACCEPTANCE 允许） |
| R8 | WeasyPrint 系统库依赖使镜像变大/构建复杂 | 低 | Dockerfile 显式 apt 层 + 版本锁定 |
| R9 | drain3 维护不活跃 | 低 | template_mining 抽象隔离，规格允许替换 |
| R10 | 10GB 测试数据占用磁盘（F: 余 200G） | 低 | 生成器可复现、可清理；CI 只跑缩小样本 |
| R11 | 多行日志起始规则歧义（规格已知风险） | 中 | 起始模式可配置 + 最大字节/行数上限 + 保留原始定位 |
| R12 | Windows 开发与 Linux 运行差异（路径、st_ino/st_dev 语义） | 中 | 文件身份/采集相关测试在容器内执行；Windows 仅承担编辑与纯单测 |
| R13 | CH async_insert 默认值变化破坏 checkpoint 语义 | 低 | 写入会话显式 `async_insert=0`（ADR-0003） |
| R14 | CI 托管平台未定（外网 GitHub vs 内网 GitLab） | 低 | workflow 内容与平台解耦，P1 按 D5 落地 |

---

## 9. 待用户确认的决策点

| # | 决策 | 选项 |
| ---- | ---- | ---- |
| D1 | **Docker 环境（P1 阻塞项）** | A. 本机安装 Docker Desktop（需 WSL2，需代理拉镜像）；B. 使用内网/远程 Linux 开发服务器跑 compose，本机仅编辑与单测；C. 先只做 P1 中不依赖容器的部分（骨架/CI/单测），容器验证延后（不推荐长期） |
| D2 | 依赖版本锁定方案（ADR-0001） | 确认 / 调整 |
| D3 | 认证方案（ADR-0004：session+CSRF，非 JWT） | 确认 / 调整 |
| D4 | git init + 初始提交（仅文档） | 确认后执行 |
| D5 | CI 平台 | GitHub Actions / 内网 GitLab / 暂缓 |
| D6 | 阶段估算与节奏 | 按 §6 执行或调整 |

---

## 10. 下一步（确认后执行）

1. 执行 D4：`git init` + `.gitignore` + 初始提交。
2. Phase 0 收尾：按 D1 结论准备环境；Phase 0 标记 Done。
3. 开始 Phase 1：uv 初始化 backend（pyproject 按 ADR-0001 锁定）→
   frontend 脚手架 → compose + 健康检查 → Alembic 初始迁移 → 统一错误格式
   → CI；完成 ADR-0001 §兼容性验证点 五项冒烟。
