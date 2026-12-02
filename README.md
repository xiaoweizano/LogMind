# LogMind V1 --- Claude Code 开发规格包

本资料包用于指导 Claude Code 实施 LogMind V1。

## 冻结决策

-   单台 Linux 服务器部署，Docker Compose。
-   团队多人使用，用户/角色/项目级授权。
-   默认脱敏，管理员可配置云端 AI 外发策略。
-   Python + FastAPI 后端，Vue 3 + TypeScript 前端。
-   PostgreSQL + Redis + ClickHouse + OpenSearch。
-   模块化单体，API / Worker / Scheduler 独立进程。
-   大文件流式处理，10GB 单文件作为专用验收目标。
-   不在 V1 实现多节点集群、Kubernetes、自动修复。

## 文件结构

``` text
LogMind-V1-Development-Spec/
├── CLAUDE.md
├── README.md
├── docs/
│   ├── PRODUCT_SPEC.md
│   ├── ARCHITECTURE.md
│   ├── DATA_MODEL.md
│   ├── API_AI_SPEC.md
│   ├── SECURITY_DEPLOYMENT.md
│   └── ACCEPTANCE.md
└── tasks/
    ├── DEVELOPMENT_PLAN.md
    └── IMPLEMENTATION_STATUS.md
```

## 如何交给 Claude Code

1.  在 GitHub 创建 LogMind 仓库，或在本地创建项目目录。
2.  将本资料包中的全部文件复制到仓库根目录，保留目录结构。
3.  在仓库根目录启动 Claude Code。
4.  首条指令建议使用：

``` text
请先完整阅读 CLAUDE.md、README.md 和 docs/ 下全部规格文档。
检查当前仓库、Git 状态和运行环境。
不要立即生成全部代码。先给出阶段化实施计划、依赖关系、风险清单、
目录结构建议和每阶段验收方式，并创建/更新 tasks/IMPLEMENTATION_STATUS.md。
计划经确认后，从阶段 0 和阶段 1 开始实施。
严格遵守冻结架构和验收标准；如需改变冻结决策，先说明原因并等待确认。
```

5.  后续按 `tasks/DEVELOPMENT_PLAN.md` 分阶段下达任务。

## 开发原则

规格是目标，不代表性能已经实现。吞吐量、10GB
文件处理和查询延迟必须通过固定环境压测验证，不得仅凭代码推断达标。

## 本地开发环境

### 后端（backend/）

前置：uv（≥0.10）、Python 3.12。

``` bash
cd backend
uv sync --default-index https://pypi.org/simple   # 安装依赖到 backend/.venv
uv run pytest                                     # 单元测试
uv run uvicorn app.main:app --port 8000           # 启动 API（文档 /docs）
uv run alembic upgrade head                       # 数据库迁移（需 PostgreSQL）
uv run python -m app.cli check                    # 各依赖服务可达性检查
```

### 前端（frontend/）

前置：Node 22。

``` bash
cd frontend
npm install
npm run dev          # http://localhost:5173，/api 代理到 localhost:8000
npm run test         # Vitest 单元测试
npm run build        # vue-tsc 类型检查 + 产物构建
```

### 基础设施（Docker Compose）

``` bash
cp .env.example .env
docker compose --env-file .env -f deploy/docker-compose.yml up -d
```

> 决策 D1-C（2026-12-02）：当前开发机暂无 Docker，容器编排与镜像文件已交付但
> **尚未实机验证**；首次验证待容器环境可用，可触发 CI 的 `integration` job
> 或按上述命令执行。

### 依赖锁定与缓存约定

- 版本锁定：`backend/uv.lock`、`frontend/package-lock.json`；版本选型依据见
  `docs/adr/ADR-0001`。
- Python 包索引：本项目显式使用官方 PyPI（`--default-index`）；如需内网
  镜像，请用命令行参数覆盖而不是修改 `pyproject.toml`。
- 依赖缓存：uv/npm 缓存统一放 `F:\dev-cache\`（`UV_CACHE_DIR` 环境变量、
  npm cache 配置），不占用系统盘。
