# LogMind

面向开发/运维/系统管理员团队的智能日志分析 Web 平台（V1，单机 Linux 部署）。

功能：日志文件上传与持续采集 → 统一解析（JSON/JSONL/CSV/Nginx/syslog/常见文本/堆栈）→ 全文检索 → 规则/聚类/统计异常检测 → 问题关联 → AI 辅助根因分析（默认关闭云端，脱敏+证据约束）→ 报告导出（HTML/PDF/JSON/CSV）。

技术栈：Python 3.12 + FastAPI + Celery + PostgreSQL + ClickHouse + OpenSearch + Redis｜Vue 3 + TypeScript + Vite + Element Plus｜Docker Compose + Nginx。

## 仓库结构

```text
backend/            FastAPI 模块化单体（API/Worker/Scheduler 分进程）
  app/api/v1/       REST API（auth/users/projects/uploads/tasks/logs/anomalies/ai/reports/...）
  app/ingestion/    解析流水线（分块 Reader/多编码/多行合并/压缩包安全解压）
  app/detection/    规则引擎/模板聚类/统计突增/Incident 关联
  app/ai/           Provider 抽象/脱敏引擎/上下文构建/证据校验
  app/db/migrations/ Alembic（0001~0008）
  tools/            10GB 测试数据生成器/吞吐基准/CI 监控/索引重建
frontend/           Vue 3 SPA（登录/工作台/文件/检索/异常中心/AI/报告）
deploy/             Docker Compose（dev/prod）、镜像构建、nginx、安装/备份/恢复脚本
docs/               规格（PRODUCT_SPEC 等）、ADR、安全测试报告、运维/用户手册
tasks/              实施状态追踪（IMPLEMENTATION_STATUS.md）
```

## 快速开始（本地开发）

后端（Python 3.12 + uv，需 PostgreSQL 可达）：

```bash
cd backend
uv sync --default-index https://pypi.org/simple
uv run pytest            # 167 个测试（含真 PG 集成）
uv run uvicorn app.main:app --port 8000
uv run python -m app.cli bootstrap-admin   # 首次初始化管理员
```

前端（Node 22）：

```bash
cd frontend
npm ci
npm run dev              # http://localhost:5173（/api 代理到 8000）
npm run test             # vitest
npm run build            # 类型检查 + 产物
```

完整容器部署（单台 Linux）见 `docs/OPERATIONS.md`；日常使用见 `docs/USER_GUIDE.md`。

## 测试与质量

```bash
cd backend && uv run ruff check app tools && uv run mypy && uv run pytest
cd frontend && npm run lint && npm run typecheck && npm run test && npm run build
```

CI：GitHub Actions（`.github/workflows/ci.yml`）——backend（真 PG service 容器集成测试）/frontend/integration（compose 全栈 + 迁移 + readiness + 运行时冒烟，手动触发）。

## 文档索引

| 文档 | 内容 |
| --- | --- |
| `docs/PRODUCT_SPEC.md` | 产品需求与冻结范围 |
| `docs/ARCHITECTURE.md` | 技术架构与导入流水线 |
| `docs/DATA_MODEL.md` | 数据模型与存储设计 |
| `docs/API_AI_SPEC.md` | API 与 AI Provider/脱敏/证据约束 |
| `docs/SECURITY_DEPLOYMENT.md` | 安全基线与部署要求 |
| `docs/ACCEPTANCE.md` | 验收标准 |
| `docs/SECURITY_TEST_REPORT.md` | 安全测试映射与边界声明 |
| `docs/OPERATIONS.md` / `docs/USER_GUIDE.md` | 运维手册 / 用户手册 |
| `docs/adr/` | 架构决策记录（版本锁定/存储幂等/认证方案） |
| `tasks/IMPLEMENTATION_STATUS.md` | 实施状态与发布门槛对照 |
