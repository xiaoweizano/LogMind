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
