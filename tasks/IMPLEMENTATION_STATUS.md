# LogMind V1 实施状态

> Claude Code 每次完成阶段后更新。不得将未测试功能标记为完成。

## 当前状态

-   当前阶段：Phase 11 --- 安全、压测、部署与发布（本地可交付项完成；性能专项与
    容器实机验收按决策 D1-C 延后）
-   总体状态：In Progress（代码全部阶段完成；RC 门槛对照见 §发布门槛对照）
-   最近更新：2026-12-03（开发补完轮次）
-   当前 Git commit：见 `git log`（Phase 0~11 各阶段独立提交）

## 测试基础设施

-   便携 PostgreSQL 18.1（F:\dev-cache\pgsql，端口 5433，trust 仅本机）；
    集成测试经 Alembic 迁移建表，每用例清表+重播种默认规则。
-   测试中不依赖 Redis/CH/OS：broker 派发可关（LOGMIND_DISPATCH_ENABLED），
    存储层走接口注入（FakeSink/FakeLogStore），真实 CH/OS 交互待容器环境。
-   吞吐基准：`tools/bench_throughput.py`（本机实测见 §已执行测试）。

## 阶段状态

  阶段                   状态          测试                              备注
  ---------------------- ------------- --------------------------------- ------
  Phase 0 仓库勘察       Done          评审通过                          2026-12-02
  Phase 1 工程骨架       Done          pytest/vitest/build 全绿          容器项延后（D1-C）
  Phase 2 用户与权限     Done          RBAC/IDOR 全绿                    2026-12-02
  Phase 3 文件接入       Done          上传/解压安全全绿                 2026-12-02
  Phase 4 解析标准化     Done          golden+hypothesis 全绿            2026-12-02
  Phase 5 异步与大文件   Done          恢复/幂等/取消/SSE 全绿           CH 写入待容器
  Phase 6 搜索           Done          语法/游标/限流/审计全绿           CH/OS 实测待容器
  Phase 7 异常检测       Done          规则/聚类/统计/关联全绿           2026-12-02
  Phase 8 AI 分析        Done          门禁/脱敏/证据校验全绿            云端默认关闭
  Phase 9 实时采集       Done          增量/轮转/copytruncate 全绿       CH sink 待容器
  Phase 10 报告工作台    Done          渲染/下载权限/dashboard 全绿      PDF 待容器
  Phase 11 发布验证      In Progress   安全回归+吞吐基准完成             见 §延后事项

允许状态：Not Started / In Progress / Blocked / Done。

## 已执行测试（最终回归，2026-12-02）

-   后端：`uv run pytest` → **150 passed**（单元 60+ / 集成 90+，真 PG 18.1）：
    -   安全：RBAC 矩阵、跨项目 IDOR→404、CSRF 三种攻击路径 403、登录锁定、
        Zip Slip/绝对路径/压缩比炸弹、配额、密钥不回传、伪造证据 ID 丢弃、
        报告越权 404、safe_join 路径穿越、错误响应不泄露堆栈。
    -   可靠性：kill 场景（sink 批次失败→回退 queued→checkpoint 续跑无重复）、
        取消部分量→续跑完成、终态跳过、OpenSearch 失败降级 os_skipped、
        broker 不可用降级 + scheduler 兜底重投、采集 offset 续采不重复。
    -   功能：解析 golden samples（JSON/JSONL/CSV/Nginx/syslog/log4j/Go/.NET/
        堆栈）× 编码（UTF-8/BOM/GBK/替换）、hypothesis 模糊（解码/切分不抛错）、
        游标分页不重不漏、报告三格式渲染与下载、AI 全链路（FakeProvider）。
-   静态：`ruff check`（0 违规）、`mypy`（119 文件 0 错误）。
-   前端：`eslint` 0 问题、`vue-tsc` 通过、`vitest` **19 passed**、`build` 通过。
-   吞吐基准（本机，仅流水线单进程）：**28,217 events/s**
    （20 MiB 确定性样本；修复 ByteLineSplitter O(n²) 缓冲切片缺陷后测得；
    全链路含 CH 写入的 20k 行/秒目标需专用硬件实测，见延后事项）。

## 发布门槛对照（ACCEPTANCE §7）

| 门槛 | 状态 |
| ---- | ---- |
| P0 功能测试通过 | ✅ 自动化测试覆盖并全绿 |
| 关键集成测试通过 | ✅ 真 PG 集成 + **GitHub runner 容器全栈验收通过**（2026-12-07） |
| 安全验收通过 | ✅ 自动化项全绿（映射见下）；渗透级测试未做 |
| 10GB 专项测试 | ⏳ 生成器/基准就绪；实测需容器+硬件 |
| 故障恢复测试 | ✅ 关键路径自动化（worker 失败/取消/broker 降级/OS 降级）；磁盘满实测待环境 |
| Linux 容器栈验证 | ✅ GitHub Actions ubuntu-latest 上 8 服务 healthy + 迁移 + readiness 200（2026-12-07） |
| Linux 全新部署 | ⏳ compose/脚本就绪；实机验证待容器环境 |
| 文档/版本/迁移/升级 | ✅ OPERATIONS.md + USER_GUIDE.md + 迁移链 0001~0008 + 回滚说明 |

安全验收映射（ACCEPTANCE §5 → 测试）：路径穿越=uploads/safe_join 用例；
Zip Slip/炸弹=test_uploads；未授权=各资源 401 用例；IDOR=test_projects_rbac；
CSRF=test_auth_flow；密钥不泄露=test_ai_api；脱敏与外发开关=test_ai 单元+集成；
SSRF=test_ai/test_hardening（URL 校验+私网拒绝+禁重定向）；DSL 注入=
test_query；报告下载权限=test_reports。

## 延后事项（需容器环境 / 专用硬件，决策 D1-C）

1.  容器实机验收：compose 全 healthy、Linux 全新机部署、备份恢复演练。
2.  10GB 单文件全链路、3–5 并发导入、查询 P95、5 秒采集可见延迟实测
    （工具已就绪：gen_testdata / bench_throughput / reindex / doctor）。
3.  ADR-0001 运行时冒烟：celery×redis、opensearch-py×server、
    clickhouse-connect×server 26.8（含 urllib3 PoolKey 兼容问题，见下）。
4.  Playwright E2E（登录/导入/检索/异常/AI/报告全流程）。
5.  CI 实际执行（workflow 已交付，待仓库托管平台确定）。

## 规格收尾（2026-12-07）

补齐 PRD 中"只有 API 没有界面/实现"的最后 5 处：
- **检索栏目关键词高亮**（PRODUCT_SPEC §5.4）：自由词/引号短语在结果消息中 `<mark>` 高亮，
  内容先转义再包裹（XSS 安全）
- **检索栏目复制功能**（§5.4）：事件 ID / 原文 / 查询链接，表格行与详情抽屉两处入口
- **项目创建 UI**（§2.2）：系统管理员可建项目并自动成为其项目管理员；列表展示状态与时间
- **审计日志页面**（§3.2）：系统管理员查看全部审计（时间/操作/结果/资源/操作人/IP），
  支持按操作前缀过滤与分页
- **OpenSearch ISM 保留策略**（DATA_MODEL §1）：热态→只读→删除三态生命周期，
  周期由 `event_retention_days` 派生，scheduler 幂等安装

验证：pytest 195 / vitest 44（+8）/ E2E 13；ruff/mypy/eslint/vue-tsc/build 全绿。

## 容器环境验收（2026-12-07，GitHub Actions runner）

本机 Docker Desktop 无法运行（Win10 已停止支持，安装器报“此应用无法在你的电脑上运行”；
WSL2 功能启用与内核 MSI 安装均反复失败）。改用 **GitHub Actions ubuntu-latest runner
（全新 Linux + Docker）** 完成容器验收，workflow 在 `integration` 分支推送时自动触发。

**结果：backend / frontend / integration 三个 job 全部通过。**

已验证（首次真实容器环境）：
- `docker compose` 全栈 8 服务启动、healthcheck 全部通过
- `alembic upgrade head` 在容器内 PostgreSQL 18 上成功
- readiness **200**：PostgreSQL / Redis / ClickHouse / OpenSearch 四组件全部 ok
- ADR-0001 运行时冒烟：**ClickHouse 26.8.57.3** 版本查询成功、OpenSearch 响应正常、
  celery worker ping 应答

过程中修复的真实问题（都是只在真实容器环境暴露的）：
1. PostgreSQL 18 镜像数据卷布局变更（`/var/lib/postgresql/18/docker`），旧挂载点致启动失败
2. API/Worker 未接收 ClickHouse 口令（服务端设了口令、客户端为空 → 194 认证失败）
3. CH 镜像在空口令时禁用 default 用户网络访问（CI 环境须显式非空口令）
4. readiness 检测脚本状态码解析错误
5. celery ping 节点名需在容器内求值（宿主 `$(hostname)` 不匹配）
6. 测试代码两处 Windows/Linux 平台语义差异（safe_join 反斜杠、PDF pango）

**仍未完成**：10GB 全链路导入、3–5 并发导入、搜索 P95、5 秒采集延迟实测
（需在 runner 上跑大数据量，耗时较长，可作为后续单独 workflow 或本地有 Docker 时执行）。

## 可观测性与保留闭环（2026-12-05）

-   **指标端点 `/api/v1/admin/metrics`**（ARCHITECTURE §8 "必须提供"）：请求计数/
    错误率/耗时桶（中间件记录，排除健康轮询）、导入任务状态分布、Celery 队列深度、
    API 进程 RSS/CPU、数据盘占用、近 24h AI 用量；任一依赖不可用时字段标记 error
    不阻断其余指标。System Admin 专用。
-   **events 分区保留执行器**（DATA_MODEL §3 闭环）：`DROP PARTITION IF EXISTS`
    执行器 + scheduler 周期执行（`event_retention_days>0` 启用，CH 不可用时记录
    日志下一轮重试）。
-   **Nginx CSP/Permissions-Policy 安全头**（XSS 纵深防御）。
-   **工作台系统健康卡片**（PRODUCT_SPEC §5.1，仅 System Admin）：组件状态与
    延迟、RSS、磁盘剩余、队列深度、请求错误率、AI 用量。
-   测试：pytest 195 passed（+9）；vitest 36；E2E 13。

## 开发补完（2026-12-03，规格缺口 + V1.1 候选）

**规格缺口补齐（A 系列，9 项）**
- 检测规则 CRUD API：全局规则=SystemAdmin、项目级=ProjectAdmin；pattern/severity 变更
  version+1（检测结果的规则版本可追溯）；同名 409；增删改全审计
- 数据源 GET/PATCH/DELETE + `/watch/start|stop` 采集启停；删除时有日志文件 → 409
  （原始证据不可隐式删除），空源可删并级联清理 offsets/上传会话
- 系统设置只读快照 API `/admin/settings`（环境变量为唯一事实来源，12-factor）
- 解析器人工覆盖（`forced_parser` 绕过自动识别，不适用时回落）+ CSV 表头自动识别
- 前端：用户下拉菜单（修改密码/退出登录）+ 修改密码对话框（改密后全会话失效重登）、
  独立任务列表页 `/tasks`、异常组样本事件下钻对话框

**V1.1 候选实现**
- Phase 9 压缩归档采集：轮转归档（*.log.N.gz / .zip / .tar.gz）整体解压一次消费，
  复用压弹/成员数/压缩比防护；重扫不重复
- 跨批堆栈续接原语：`MultilineAssembler.snapshot_open/restore_open` +
  `collection_pending_blocks` 表（迁移 0009）。**语义决策（诚实记录）**：单批到
  EOF 无法区分"完整单行"与"堆栈开头"，默认 EOF 即 flush 防事件永久悬挂；
  续接原语供"已知持续写入"的显式场景叠加
- AI 追问上下文窗口：仅保留最近 6 轮、单条截断 2k 字符、结果摘要 6k、脱敏映射不外发

**回归**：pytest 186 passed（+19）；ruff/mypy 全绿；前端 vitest 19、eslint/vue-tsc/build 全绿。

## 加固补丁（2026-12-03，commit）

-   **SSRF 防护落地**（此前列为未实现项）：Provider URL 注册与调用双重校验
    （协议/端口/凭据/解析 IP 私网段拒绝；本地 Provider 走 allowlist；
    follow_redirects=False），ADR-0001 兼容性验证点同步更新。
-   Reconciliation 任务落地（ARCHITECTURE §5.1 要求）：os_skipped 批次自动补偿，
    scheduler 周期执行，测试覆盖成功/仍失败两路径。
-   保留策略落地（DATA_MODEL §3）：audit/report 清理真 PG 测试，
    events 分区 DROP 构建器 dry-run 测试，scheduler 周期执行。
-   登录 IP 维度限速补充（叠加用户级锁定）。
-   目录采集批内多行堆栈合并（跨批续接仍列 V1.1）。
-   回归：pytest 164 passed。

## 已知风险与重要发现

-   规格风险（继承）：跨库无事务（ADR-0003 幂等方案）、多行歧义、单机内存、
    AI 脱敏不完美、采集仅本机目录。
-   **clickhouse-connect 1.14 `get_pool_manager(max_retries=0)` 与新版 urllib3
    不兼容（PoolKey 参数变更）**——已移除该用法；容器内版本组合需按 ADR-0001
    验证点 3 实测。
-   采集 offset 的轮转判定使用 device:inode 稳定标识（mtime/size 每次追加都变，
    不能进轮转判定）；Windows 与 Linux 的 st_ino 语义差异已在真 PG+本机文件
    场景验证，容器内 Linux 行为待实测。
-   目录采集批内已做堆栈合并；跨采集批次的续接列为 V1.1 候选。
-   登录限速为用户级锁定 + 进程内 IP 限速（多实例部署时迁 Redis）。
-   Element Plus 全量引入主 chunk >500kB；按需引入列入优化项。
-   前端 E2E 与容器集成 job 已固化在 CI（`integration` 手动触发）。

## 本地运行/验证

```bash
# 后端（需便携 PG 运行中）
cd backend && uv run pytest
uv run uvicorn app.main:app --port 8000
# 前端
cd frontend && npm run dev        # http://localhost:5173
# 容器栈（待容器环境）
cp .env.example .env && docker compose --env-file .env -f deploy/docker-compose.yml up -d
```

## 变更记录

  日期         阶段     更新人       说明
  ------------ -------- ------------ --------------------------------------
  待开始       ---      ---          初始状态
  2026-12-02   Phase 0  Claude Code  勘察与依赖调研；PHASE0_ASSESSMENT 与 ADR-0001~0004；用户确认 D1--D6
  2026-12-02   Phase 1  Claude Code  前后端骨架、compose/CI；pytest 12、vitest 6
  2026-12-02   Phase 2  Claude Code  认证/会话/CSRF/RBAC/审计 + 管理页；pytest 33、vitest 15
  2026-12-02   Phase 3  Claude Code  分块上传/安全解压/generation/任务状态机；pytest 47、vitest 19
  2026-12-02   Phase 4  Claude Code  解析流水线与 6 类解析器 + 模糊测试；pytest 86
  2026-12-02   Phase 5  Claude Code  批次/checkpoint/幂等/取消恢复/SSE/生成器；pytest 94
  2026-12-02   Phase 6  Claude Code  安全查询语法/游标/限流/OS 索引降级/Explorer；pytest 118 之前
  2026-12-02   Phase 7  Claude Code  规则/聚类/统计/Incident 关联 + 异常中心；pytest 118
  2026-12-02   Phase 8  Claude Code  Provider/脱敏/证据校验/三层门禁/AI UI
  2026-12-02   Phase 9  Claude Code  目录采集 allowlist/offset/轮转/copytruncate
  2026-12-02   Phase 10 Claude Code  报告快照/渲染/下载权限/Dashboard/报告中心
  2026-12-02   Phase 11 Claude Code  安全回归补充、吞吐基准（28k/s 单进程，修复 O(n²) 切片缺陷）、安装/备份/恢复/doctor 脚本、运维与用户手册、发布门槛对照；性能专项与容器验收延后（D1-C）
  2026-12-03   加固    Claude Code  SSRF 防护（规格强制项落地）、reconciliation 对账、保留策略清理、登录 IP 限速、采集批内堆栈合并；pytest 164 passed
  2026-12-08   文档    Claude Code  双语 README（README.md 默认英文 + README.zh-CN.md 中文，顶部互链），章节格式对齐 KnowGather 仓库（是什么/功能/技术栈/开发/数据存放位置/已知限制/免责声明/致谢/许可）
  2026-12-09   品牌    Claude Code  品牌视觉落地：Logo 资产（SVG 源 + favicon.ico/PNG/PWA/maskable）、主色改墨绿主题、页头/登录页/页脚品牌标识、site.webmanifest、报告 HTML 页头内联标记；新增 brand 单测 3、vitest 41
  2026-12-10   V1.1 扩展 Claude Code  四项新需求落地：①告警通知 Webhook（Slack/企业微信/钉钉/飞书/自定义 HMAC，事务性 outbox + 去重 + 退避重试）；②检索结果导出 CSV/JSONL（服务端分页循环流式下载、公式注入防护）；③工作台自定义面板（按 用户×项目 服务端保存布局、自定义查询面板）；④Docker json-file 与单文件 tail 采集（含 status 过滤修复、IP 限速配置修复）。迁移 0010。测试：pytest 239（+44）、vitest 57（+12）
  2026-12-10   收尾    Claude Code  欠账清理：跨批堆栈续接（配置开关，默认关）/ 登录 IP 限速迁 Redis（失败熔断+进程内降级）/ Docker 容器发现（可选 docker.sock 只读）/ 指标新增数据源与通知积压 / CI 增 e2e 与 perf-smoke job / 移除 logout debug print；pytest 244、vitest 57
  2026-12-10   续补    Claude Code  手册补齐 V1.1；调度器心跳 + compose healthcheck + metrics/工作台展示；通知支持问题状态变更与出站错误摘要脱敏；Docker 源默认目录回退；HomeView 拆分为面板组件。pytest 252、vitest 57、Playwright 19
