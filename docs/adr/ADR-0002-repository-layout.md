# ADR-0002 仓库与目录结构

- 状态：Accepted（2026-12-02 用户确认）
- 日期：2026-12-02
- 背景：单仓库（monorepo）承载 backend / frontend / deploy。包结构以
  ARCHITECTURE.md §4 建议为基准，保持模块边界，不并入大文件。

## 决定

```text
F:\Log (repo root)
├── CLAUDE.md  README.md
├── .env.example                  # Pydantic Settings 全量键 + 注释
├── .gitignore                    # .data/、node_modules、__pycache__、.env 等
├── docs/                         # 规格 + adr/
├── tasks/
│   ├── DEVELOPMENT_PLAN.md
│   ├── IMPLEMENTATION_STATUS.md
│   └── PHASE0_ASSESSMENT.md      # Phase 0 评估产出
├── backend/                      # Python 项目（uv）
│   ├── pyproject.toml  uv.lock  .python-version
│   ├── alembic.ini
│   ├── app/
│   │   ├── main.py               # FastAPI 入口
│   │   ├── cli.py                # bootstrap-admin、运维子命令
│   │   ├── core/                 # config.py logging.py security.py permissions.py errors.py
│   │   ├── api/v1/               # auth users projects data_sources uploads tasks logs anomalies incidents ai reports settings health
│   │   ├── models/               # SQLAlchemy 2.x 模型
│   │   ├── schemas/              # Pydantic schema
│   │   ├── db/                   # postgres.py clickhouse.py opensearch.py redis.py migrations/（Alembic）
│   │   ├── services/             # auth projects ingestion search analysis incidents reports
│   │   ├── ingestion/            # readers/ archive/ file_identity.py checkpoints.py pipeline.py
│   │   ├── parsers/              # base registry json csv syslog nginx apache multiline autodetect
│   │   ├── normalization/        # event.py timestamp.py encoding.py
│   │   ├── detection/            # rules/ template_mining/ statistics/
│   │   ├── clustering/
│   │   ├── correlation/
│   │   ├── ai/                   # providers/ redaction/ context_builder.py schemas.py orchestrator.py prompts/
│   │   ├── storage/              # raw_files.py clickhouse_events.py opensearch_index.py
│   │   ├── tasks/                # celery_app.py ingestion_tasks.py analysis_tasks.py report_tasks.py
│   │   ├── reports/              # templates/ renderers/
│   │   ├── scheduler/            # 目录扫描、保留策略、reconciliation 周期任务
│   │   └── tests/                # unit/ integration/ fixtures/（按 ARCHITECTURE.md §4 置于 app/tests）
│   └── tools/                    # gen_testdata.py（10GB 生成器）、reindex 等
├── frontend/                     # Vue 3 + TS + Vite
│   ├── package.json  package-lock.json  vite.config.ts  tsconfig.json  eslint  prettier
│   ├── e2e/                      # Playwright
│   └── src/
│       ├── api/                  # 后端 API client（fetch 封装 + 类型）
│       ├── components/  composables/  router/  stores/  styles/  types/  utils/  views/
│       └── *.test.ts             # Vitest 与源码同目录
├── deploy/
│   ├── docker-compose.yml        # 开发默认（base）
│   ├── docker-compose.prod.yml   # 生产覆盖：资源限制、重启策略、只暴露 Nginx
│   ├── docker/Dockerfile.backend # python:3.12-slim + pango/cairo（WeasyPrint）
│   ├── docker/Dockerfile.frontend# node:22 构建阶段 + nginx 运行阶段
│   ├── nginx/logmind.conf
│   └── scripts/                  # install.sh backup.sh restore.sh doctor.sh gen_env.sh
└── .github/workflows/ci.yml      # lint / type check / unit test / frontend build / 集成测试
```

## 说明

- 命名与分层遵循 ARCHITECTURE.md §4 建议；仅做两处工程化补充：
  - `app/cli.py`：管理员初始化等运维命令（SECURITY_DEPLOYMENT.md §1 要求）。
  - `backend/tools/`：测试数据生成器与索引重建工具，不进入服务进程。
- 开发期数据目录由 `LOGMIND_DATA_DIR` 控制，默认 `<repo>/.data/`
  （gitignore）；生产按 SECURITY_DEPLOYMENT.md §3 挂载 `/var/lib/logmind/`。
- CI 托管平台待确认（GitHub Actions 或内网 GitLab CI），workflow 内容一致。

## 备选方案（已放弃）

- `src/logmind/` src-layout 包名重构：偏离 ARCHITECTURE.md 建议结构，收益小。
