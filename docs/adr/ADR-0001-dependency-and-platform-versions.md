# ADR-0001 依赖与平台版本锁定

- 状态：Accepted（2026-12-02 用户确认；运行时冒烟验证待容器环境可用后补做）
- 日期：2026-12-02
- 背景要求：ARCHITECTURE.md §2 "版本应在项目启动时选择兼容的稳定版本并锁定，
  不允许使用浮动 latest 镜像作为生产默认值"。所有版本为 2026-12-02 通过
  PyPI JSON API / npm registry 实际查询确认的最新稳定版。

## 决定

### 运行时

| 组件 | 版本 | 说明 |
| ---- | ---- | ---- |
| Python | 3.12.13 | 本机由 uv 管理（`-V:Astral/CPython3.12.13`）；部署镜像 `python:3.12-slim`，同 minor |
| 包管理 | uv（本机 0.10.8） | `pyproject.toml` 声明约束范围，`uv.lock` 锁定精确版本并提交仓库 |
| Node | 22.14.0 LTS | 本机已有；满足 Vite 8 要求（≥20.19 / ≥22.12）；构建镜像 `node:22-alpine` |

### 后端依赖（pyproject.toml 用 `~=` 约束，uv.lock 锁定）

| 包 | 版本 | 职责 | 兼容性说明 |
| ---- | ---- | ---- | ---- |
| fastapi | ~0.165.0 | Web API | requires_python >=3.11；与 pydantic 2.14 同代发布 |
| pydantic | ~2.14.4 | Schema 校验 | — |
| pydantic-settings | ~2.16.3 | 配置 | — |
| uvicorn[standard] | ~0.55.0 | ASGI 服务器 | uvloop 0.23 仅 Linux 容器内生效，Windows 开发自动回退 |
| sqlalchemy | ~2.1.9 | ORM | 2.1 为 2.x 系列当前稳定线，满足冻结约束"SQLAlchemy 2.x" |
| psycopg[binary] | ~3.3.9 | PostgreSQL 驱动 | SQLAlchemy 方言 `postgresql+psycopg`；2026-12-02 补查锁定 |
| alembic | ~1.20.1 | 迁移 | 与 SQLAlchemy 2.1 兼容 |
| celery[redis] | ~5.7.0 | 任务队列 | 附带 kombu 5.7.0 |
| redis | ~8.2.0 | redis-py 客户端 | **kombu 5.7.0 声明 `redis>=6.4.0,<9.0.0`，8.2.0 在约束内**（已核对 PyPI requires_dist）；运行时冒烟待容器环境 |
| clickhouse-connect | ~1.14.0 | ClickHouse 官方客户端 | 支持 ClickHouse 26.x |
| opensearch-py | ~3.2.0 | OpenSearch 官方客户端 | 3.x 客户端兼容 3.x 服务端；与 server 3.10.1 在集成测试确认 |
| httpx | ~0.29.0 | Provider HTTP / 健康检查 | — |
| anthropic | ~2.16.0 | Anthropic Messages API | — |
| openai | ~3.62.2 | OpenAI-compatible 端点 + Ollama | 通过 base_url 指向 Ollama 兼容接口 |
| argon2-cffi | ~25.1.0 | 密码哈希 Argon2id | — |
| python-multipart | ~0.0.34 | multipart 解析 | 分块上传主通道用 raw PUT，multipart 作为兼容入口 |
| orjson | ~3.13.0 | 高性能 JSON | — |
| jinja2 | ~3.1.6 | 报告模板 | — |
| weasyprint | ~70.0 | HTML→PDF | 容器内需安装 pango/cairo 系统库（Dockerfile 处理）；仅报告渲染时懒加载导入 |
| sse-starlette | ~3.7.1 | SSE 任务事件推送 | — |
| psutil | ~7.2.2 | Worker RSS/CPU 可观测 | — |
| cryptography | uv.lock 锁定 | AI 密钥 Fernet 加密 | — |

开发/测试依赖：pytest ~9.2.0、pytest-asyncio ~1.5.0、hypothesis ~6.170
（解析器模糊/属性测试）、mypy ~2.4.1、ruff ~0.17.6、faker ~40.63
（可重复测试数据）。

### 前端依赖（package-lock.json 锁定）

| 包 | 版本 | 说明 |
| ---- | ---- | ---- |
| vue | ~3.5.46 | 当前稳定（3.6/Vapor 仍 beta，V1 不采用） |
| vite | ~8.4.1 | — |
| @vitejs/plugin-vue | ~6.1.1 | 配套 Vite 8 |
| typescript | ~6.0.3 | **不使用 npm latest（7.0.2）**：vue-tsc/Volar 对 TS7 完整支持自 7.1 起（当前 beta）；6.0.3 为配套稳定编译器线。TS7 升级列为后续事项 |
| vue-tsc | ~3.3.14 | SFC 类型检查 |
| @vue/tsconfig | ~0.9.1 | — |
| vue-router | ~5.6.0 | — |
| pinia | ~4.1.0 | — |
| element-plus | ~2.14.9 | UI 组件 |
| echarts | ~6.1.0 | 统计图 |
| vitest | ~5.1.2 | 单元测试（与 Vite 8 配套，peer 依赖已核对） |
| @playwright/test | ~1.65.2 | E2E（自 Phase 2 登录流程引入） |
| eslint / eslint-plugin-vue / @vue/eslint-config-typescript / typescript-eslint | ~10.16.0 / ~10.13.0 / ~14.9.0 / ~8.74.0 | 代码检查（peer 冲突时回退 eslint 9.x） |
| prettier | ~3.10.1 | 格式化 |
| happy-dom | ~21.0.4 | Vitest DOM 环境 |
| @vue/test-utils | ~2.6.0 | 组件测试 |
| @pinia/testing | ~2.0.2 | Pinia store 组件测试（Phase 2 引入；需配 `createSpy: vi.fn`） |

### 基础设施镜像（生产 tag 精确锁定，禁用 latest）

| 镜像 | 版本 | 说明 |
| ---- | ---- | ---- |
| clickhouse/clickhouse-server | 26.8 | 当前最新 LTS（2026-08）。注意：26.3 起 async_insert 默认开启，写入会话需显式关闭（见 ADR-0003） |
| opensearchproject/opensearch | 3.10.1 | 2026-11-24 发布，含 CVE-2026-114938 修复 |
| postgres | 18 (alpine) | 当前稳定大版本（19 未 GA） |
| redis | 8 (alpine) | — |
| nginx | 1.29 (alpine) | — |
| python | 3.12-slim | 与本机 3.12.13 同 minor |
| node | 22-alpine | 构建阶段 |
| ghcr.io/astral-sh/uv | 0.10.8 | 镜像内安装依赖 |

镜像 patch tag 在容器环境可用、首次构建验证时锁定并记录（决策 D1-C：
容器验证延后）。生产不使用 latest。

## 兼容性验证点

1. celery 5.7.0 + kombu 5.7.0 × redis-py 8.2.0：**元数据约束已核对通过**
   （kombu redis extra：`redis>=6.4.0,<9.0.0`）；运行时冒烟任务收发待容器
   环境可用后执行。
2. opensearch-py 3.2.0 × server 3.10.1：健康检查与索引读写（待容器环境）。
3. clickhouse-connect 1.14.0 × server 26.8 LTS：建表、批量插入、去重查询
   （待容器环境）。
4. pytest 9 + pytest-asyncio 1.5 + FastAPI TestClient 组合：已在 Windows 本机
   单元测试中验证（见 IMPLEMENTATION_STATUS.md）。
5. vitest 5 × vite 8 peer 依赖：`npm install` 解析结果确认（见状态文件）。
6. **不引入 email-validator**（Phase 2 决策）：其保留域黑名单会拒绝
   `@corp.local` 等企业内网域名，而这对内网日志平台是合法邮箱；改用
   schemas/common.EmailAddress 轻量正则校验（已删除该依赖）。

## 网络前提

本机直连 PyPI/npm 不可达，须经局域网代理（git 已配置，本机 IP 见
PHASE0_ASSESSMENT §1.2；不在仓库中固化具体代理地址）。pip/uv/npm/CI/镜像
拉取需设置 `HTTPS_PROXY`/`HTTP_PROXY`。

## 备选方案（已放弃）

- SQLAlchemy 2.0.x / TS 5.9 等更保守组合：均为上一代稳定线，无额外收益；
  锁定文件已提供回归保护，放弃。
- asyncpg / psycopg2：psycopg 3 为官方当前主推驱动，与 SQLAlchemy 2.1 配套；
  放弃前两者。
- axios：原生 fetch 封装即可满足，减少一个依赖。
