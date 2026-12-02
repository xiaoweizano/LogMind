# LogMind V1 开发任务拆分

## 执行方式

按阶段实施。每阶段先列出具体任务和验收测试，完成后更新
`IMPLEMENTATION_STATUS.md`。不要一次性生成全部项目。

## Phase 0 --- 仓库勘察与工程决策

-   [x] 检查仓库、Git 状态、运行环境。
-   [x] 阅读所有规格。
-   [x] 确定依赖版本并锁定。（docs/adr/ADR-0001，2026-12-02 实查）
-   [x] 建立 ADR（架构决策记录）。（ADR-0001~0004，均 Accepted）
-   [x] 建立任务状态文件。
-   [x] 输出风险清单和分阶段计划。（tasks/PHASE0_ASSESSMENT.md）

验收：架构决策与冻结方案一致；依赖兼容性有依据。

## Phase 1 --- 工程骨架与本地开发环境

-   [x] Backend FastAPI 项目骨架。
-   [x] Frontend Vue 3 + TS + Vite。
-   [x] 代码质量工具和测试框架。
-   [x] Pydantic Settings。
-   [ ] Docker Compose 开发环境。（编排与镜像文件已交付；实机验证延后，决策 D1-C）
-   [x] PostgreSQL / Redis / ClickHouse / OpenSearch 健康检查。（readiness 端点含降级路径测试；容器内实机验证延后）
-   [x] Alembic 初始迁移。
-   [x] 统一 API 错误格式和 request_id。
-   [ ] CI：lint、type check、unit test、frontend build。（workflow 已交付；实际执行待仓库托管平台确定）

验收：全新 clone 后按文档启动；所有服务健康；CI 通过。

## Phase 2 --- 用户、项目与权限

-   [x] 安全管理员初始化。（`app.cli bootstrap-admin` 交互式；已存在管理员时拒绝）
-   [x] 登录、登出、会话管理。（服务端 session + HttpOnly cookie + CSRF 绑定会话，ADR-0004）
-   [x] 用户管理。（system admin 专用；含禁用/启用、密码重置并吊销会话）
-   [x] 项目 CRUD。（创建者为 project_admin；删除仅 system admin）
-   [x] 项目成员与角色。（viewer/analyst/project_admin；最后一名管理员保护）
-   [x] 后端统一权限依赖。（app/core/permissions.py；非成员 404 / 角色不足 403）
-   [x] 审计日志。（全部权限变更留痕；系统级与项目级查询范围隔离）
-   [x] 前端登录、项目切换、用户管理页面。（+成员管理页；Playwright E2E 待容器栈可用后补）

验收：角色矩阵和跨项目越权测试通过。（test_projects_rbac.py：viewer 只读、
analyst 无管理权、padmin 项目内全权、跨项目一律 404；真 PostgreSQL 18.1 上通过）

## Phase 3 --- 文件接入与原始存储

-   [x] 上传初始化/分块/完成 API。（raw octet-stream PUT 流式落盘，不经内存聚合）
-   [x] 文件类型、大小、配额校验。（单文件上限/项目配额，超限 409/422）
-   [x] 安全文件名和随机存储 key。（服务端随机路径 + 展示名清洗）
-   [x] 原始文件持久化。（{data_dir}/raw/{project}/{file_id}/{random}）
-   [x] ZIP/GZIP 流式解压与安全限制。（+TAR.GZ；Zip Slip/加密/符号链接/成员数/压缩比/解压总量限制，测试覆盖）
-   [x] 文件 hash、generation 和元数据。（sha256 项目级去重；device/inode/size/mtime 指纹）
-   [x] 导入任务状态机。（queued→running→succeeded/partial/failed；queued 立即取消、running 转取消请求；重试生成新任务）
-   [x] 上传 UI、进度、取消和错误展示。（XHR 进度回调 + 任务详情页取消/重试）

验收：多文件上传；恶意压缩包/路径测试通过；原始文件可追溯。
（test_uploads.py：Zip Slip/绝对路径/压缩比炸弹/大小不一致/配额/越权/删除级联均验证；真 PG 18.1 通过）

## Phase 4 --- 解析与标准化

-   [ ] 二进制分块 Reader。
-   [ ] 增量编码识别与 decoder。
-   [ ] 行边界与超长行保护。
-   [ ] 多行日志合并。
-   [ ] Parser Registry。
-   [ ] JSON/JSONL/CSV 解析器。
-   [ ] Nginx/Apache/syslog 解析器。
-   [ ] Python/Java 堆栈解析。
-   [ ] 标准事件 schema。
-   [ ] 原始位置映射。
-   [ ] 解析器单元测试和模糊测试。

验收：跨块、多编码、多行、异常输入样本正确处理。

## Phase 5 --- 异步流水线与大文件可靠性

-   [ ] Celery app 和任务队列。
-   [ ] 有界批量缓冲。
-   [ ] ClickHouse batch writer。
-   [ ] PostgreSQL checkpoint。
-   [ ] 稳定 event_id 和幂等策略。
-   [ ] Worker 中断恢复。
-   [ ] 任务取消/重试。
-   [ ] 背压和队列监控。
-   [ ] 导入任务详情与进度推送。
-   [ ] 10GB 测试数据生成器。

验收：任务 kill/restart 后恢复；无不可控重复；RSS 可测。

## Phase 6 --- 搜索与日志浏览器

-   [ ] ClickHouse 查询层。
-   [ ] OpenSearch mapping/template。
-   [ ] 索引写入与失败重试。
-   [ ] 索引重建工具。
-   [ ] 安全查询语法解析。
-   [ ] 时间/级别/主机/服务过滤。
-   [ ] 上下文查询。
-   [ ] 游标分页和查询限制。
-   [ ] Explorer UI。

验收：固定查询集结果正确；权限和查询限制有效。

## Phase 7 --- 异常检测、聚类与问题关联

-   [ ] 规则引擎。
-   [ ] 规则配置和版本。
-   [ ] Drain3 或替代模板聚类。
-   [ ] 异常统计窗口。
-   [ ] 异常组持久化。
-   [ ] Incident 模型和关联逻辑。
-   [ ] 时间线 API。
-   [ ] 异常中心和详情 UI。
-   [ ] 确认/忽略/解决操作与审计。

验收：构造数据集上检测、聚类和关联结果符合预期。

## Phase 8 --- AI 混合分析

-   [ ] AI Provider Protocol。
-   [ ] Anthropic Provider。
-   [ ] OpenAI-compatible Provider。
-   [ ] Ollama Provider/兼容测试。
-   [ ] Provider 配置安全存储。
-   [ ] 脱敏引擎和策略版本。
-   [ ] AI Context Builder。
-   [ ] Token 预算和证据去重。
-   [ ] 结构化输出 schema。
-   [ ] 证据 ID 服务端校验。
-   [ ] AI 任务、取消、重试和用量记录。
-   [ ] AI 对话和分析结果 UI。
-   [ ] 外发预览与显式授权。

验收：AI 不可用时基础功能正常；未启用外发时无云端请求；证据伪造被拒绝。

## Phase 9 --- 实时目录采集

-   [ ] 目录 allowlist 管理。
-   [ ] 目录扫描 Scheduler。
-   [ ] 文件身份和 generation。
-   [ ] 增量 offset 读取。
-   [ ] rename rotation。
-   [ ] copy-truncate。
-   [ ] 压缩归档策略。
-   [ ] 实时任务状态推送。
-   [ ] 采集恢复测试。

验收：本机允许目录可持续采集；轮转和重启测试通过。

## Phase 10 --- 报告与工作台

-   [ ] Dashboard 聚合 API。
-   [ ] 报告数据快照。
-   [ ] HTML 模板。
-   [ ] PDF 导出。
-   [ ] JSON/CSV 导出。
-   [ ] 报告权限和下载。
-   [ ] 报告中心 UI。
-   [ ] 项目概览和趋势图。

验收：导出数据准确、权限正确、报告证据可定位。

## Phase 11 --- 安全、压测、部署与发布

-   [x] 全量安全测试。（自动化覆盖：RBAC/IDOR/CSRF/ZipSlip/炸弹/配额/密钥/注入/报告权限，见状态文件映射）
-   [ ] 10GB 文件专项压测。（生成器+吞吐基准就绪，本机流水线 28k events/s；全链路实测需容器+专用硬件）
-   [ ] 并发导入压测。（同上，待容器环境）
-   [ ] 搜索 P95 测试。（同上）
-   [x] 磁盘满/依赖故障测试。（关键路径自动化：sink 失败重试、OS 降级、broker 降级、CH 健康降级；磁盘满实测待环境）
-   [x] 备份恢复。（backup/restore 脚本 + 文档；演练待容器环境）
-   [ ] Linux 全新环境部署。（compose/安装脚本就绪；实机验证待容器环境，D1-C）
-   [x] 安装/升级/回滚脚本。（install/backup/restore/doctor + 迁移策略文档）
-   [x] 运维手册和用户手册。（docs/OPERATIONS.md、docs/USER_GUIDE.md）
-   [ ] Release Candidate 检查。（对照表见 IMPLEMENTATION_STATUS.md；RC 待容器验收项完成后判定）

验收：满足 `docs/ACCEPTANCE.md` 发布门槛。（自动化项全绿；性能专项与实机部署延后）

## 每阶段交付模板

1.  目标和范围。
2.  实际修改文件。
3.  数据库迁移。
4.  API/页面变化。
5.  测试命令和结果。
6.  未完成项。
7.  风险和技术债。
8.  下一阶段依赖。
