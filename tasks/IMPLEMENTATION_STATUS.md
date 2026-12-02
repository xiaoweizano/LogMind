# LogMind V1 实施状态

> Claude Code 每次完成阶段后更新。不得将未测试功能标记为完成。

## 当前状态

-   当前阶段：Phase 3 --- 文件接入与原始存储（待开始）
-   总体状态：In Progress
-   最近更新：2026-12-02
-   当前 Git commit：见 `git log`（Phase 0 文档 / Phase 1 骨架 / Phase 2 用户权限）

## 本地测试基础设施

-   便携 PostgreSQL 18.1（EDB binaries zip，F 盘）：`F:\dev-cache\pgsql`，
    数据目录 `backend/.data-test/pgdata`，端口 **5433**，用户 `logmind`，
    数据库 `logmind`（trust 认证，仅本机测试）。
    启动：`F:/dev-cache/pgsql/bin/pg_ctl.exe -D F:\Log\backend\.data-test\pgdata -o "-p 5433" start`
-   集成测试经 **Alembic 迁移**建表（`alembic upgrade head`），每用例 TRUNCATE 业务表。
    迁移 0002（users/workspaces/projects/project_members/sessions/audit_logs + 默认工作区）
    已在真实 PG 上验证。

## 阶段状态

  阶段                   状态          测试                          备注
  ---------------------- ------------- ----------------------------- ------
  Phase 0 仓库勘察       Done          评审通过                      2026-12-02
  Phase 1 工程骨架       Done          见下方"已执行测试"            容器实机验证与 CI 执行延后（D1-C/D5）
  Phase 2 用户与权限     Done          pytest 33 passed（含真 PG 集成）2026-12-02
  Phase 3 文件接入       Done          pytest 47 passed；vitest 19 passed  2026-12-02
  Phase 4 解析标准化     In Progress   ---
  Phase 5 异步与大文件   Not Started   ---
  Phase 6 搜索           Not Started   ---
  Phase 7 异常检测       Not Started   ---
  Phase 8 AI 分析        Not Started   ---
  Phase 9 实时采集       Not Started   ---
  Phase 10 报告工作台    Not Started   ---
  Phase 11 发布验证      Not Started   ---

允许状态：Not Started / In Progress / Blocked / Done。

## 已执行测试（Phase 2，2026-12-02）

后端（真 PostgreSQL 18.1 集成）：

-   `uv run pytest` → **33 passed**（集成 20 + 单元 13）：
    -   认证流：登录/登出/`/me`、错误消息不泄露账号存在性、3 次失败锁定
        （429）、CSRF 缺失/伪造/签名篡改均 403、改密吊销全部会话、禁用用户
        立即失效、bootstrap-admin 重复初始化拒绝。
    -   RBAC 矩阵：viewer 只读、analyst 无管理权、project_admin 项目内全权
        但全局操作 403、**跨项目访问一律 404（IDOR 不泄露存在性）**、未认证
        401、system admin 跨项目可见可管、最后一名项目管理员不可移除。
    -   审计：登录失败（denied）留痕、user/project/member 操作留痕、项目
        管理员只见本项目审计、system admin 全局可见。
-   `uv run ruff check app` / `uv run mypy` → 全绿（50 文件）。
-   `alembic upgrade head` 在真 PG 上执行成功（迁移 0002）。

前端（Node 22.14）：

-   `npm run lint` → 0 问题；`npm run typecheck`（vue-tsc）→ 通过。
-   `npm run test`（vitest）→ **15 passed**：API 封装（信封解析、CSRF 头自动
    注入/GET 不带）、auth store（登录/登出/失败置空/项目定位）、LoginView
    （渲染/空表单/错误/成功跳转）。
-   `npm run build` → 通过。

## Phase 2 实现要点与决策记录

-   会话：不透明 token（服务端只存 SHA-256 摘要）+ HttpOnly/SameSite=Lax
    cookie；滑动续期 + 绝对上限；CSRF double-submit（cookie 带 HMAC 签名、
    头与 cookie 全值一致、摘要与会话绑定），见 ADR-0004。
-   邮箱校验：**不使用 email-validator**（保留域黑名单会拒绝 `@corp.local`
    等内网域名），改用 `schemas/common.EmailAddress` 正则（ADR-0001 验证点 6）。
-   角色模型：`users.global_role`（system_admin/user）+ `project_members.role`
    （project_admin/analyst/viewer），V1 不建独立 roles 表（DATA_MODEL §2 的
    role_id 简化为枚举列；如需扩展再迁移）。
-   登录限速：用户级计数锁定（默认 5 次 / 15 分钟，配置可调）+ 审计；IP 维度
    留待后续（审计存 ip_hash 摘要）。
-   过程中发现并修复的真实缺陷：CSRF 头与"去签名 token"比较导致永拒（协议
    统一为全值一致）；audit_logs.resource_type 误定 NOT NULL；EmailStr 拒绝
    .local 域名。

## Phase 1/2 延后事项（决策 D1-C / D5）

1.  容器实机验证：`deploy/docker-compose.yml` 全服务 healthy、
    `alembic upgrade head`、readiness 返回 200（CI `integration` job 已固化）。
2.  ADR-0001 运行时冒烟三项：celery+kombu×redis-py、opensearch-py 3.2 ×
    server 3.10.1、clickhouse-connect 1.14 × server 26.8。
3.  CI 实际执行与 Playwright E2E（登录/用户管理/成员管理流程）待容器栈可用。
4.  Phase 2 集成测试现依赖便携 PG（端口 5433）；容器栈可用后可切回 compose
    PostgreSQL（`TEST_PG_PORT` 环境变量可覆盖）。

## 已知风险

-   ClickHouse 与 OpenSearch 双写不存在跨库事务，需要幂等和
    reconciliation。（方案见 ADR-0003）
-   10GB 文件性能取决于硬件、日志格式、索引策略和存储设备。
-   OpenSearch 与 ClickHouse 同机运行需要足够内存和磁盘。
-   多行日志自动识别存在格式歧义，必须允许配置和保留原始数据。
-   云端 AI 的脱敏不能保证识别所有秘密，需默认关闭外发并支持用户审查。
-   实时目录采集只覆盖 LogMind 主机本地可访问目录，V1 不支持远程 Agent。
-   容器栈未实机验证（D1-C）：compose、Dockerfile、nginx 配置为首次执行，
    可能存在需修正项；已在 CI `integration` job 固化验证步骤。
-   国际网络依赖公司代理（下载大文件可能中断，已验证 curl 断点续传可恢复）；
    内网 Nexus 镜像缺新版本包，项目显式锁定官方 PyPI 索引。
-   Windows 开发注意：`alembic.ini` 须保持 ASCII（configparser 按 GBK 解码）；
    健康检查在依赖缺失时每组件约 1--4 秒失败等待，属预期。
-   前端 Element Plus 全量引入导致主 chunk >500kB；按需引入优化列入
    Phase 10 前任意时点。
-   登录限速目前为用户级（PG 计数）；分布式/IP 级限速在部署规模扩大时评估。

## 变更记录

  日期         阶段     更新人       说明
  ------------ -------- ------------ --------------------------------------
  待开始       ---      ---          初始状态
  2026-12-02   Phase 0  Claude Code  完成勘察与依赖调研；产出 PHASE0_ASSESSMENT.md 与 ADR-0001~0004；用户确认 D1--D6
  2026-12-02   Phase 1  Claude Code  后端/前端骨架、compose、Dockerfile、Nginx、CI、.env.example 交付；pytest 12 通过、vitest 6 通过；容器验证按 D1-C 延后
  2026-12-02   Phase 2  Claude Code  认证/会话/CSRF、用户与项目 API、RBAC、审计、前端登录与用户/成员管理页；便携 PG 18.1 上 pytest 33 通过、vitest 15 通过；修复 CSRF 协议与 audit NOT NULL 缺陷
  2026-12-02   Phase 3  Claude Code  分块上传（流式 PUT/合并/sha256 去重）、ZIP/GZIP/TAR.GZ 安全解压（Zip Slip/成员数/压缩比限制）、文件 generation 身份、导入任务状态机与取消/重试、前端文件上传（XHR 进度）与任务详情页；pytest 47 通过、vitest 19 通过
