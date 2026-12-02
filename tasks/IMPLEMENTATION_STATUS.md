# LogMind V1 实施状态

> Claude Code 每次完成阶段后更新。不得将未测试功能标记为完成。

## 当前状态

-   当前阶段：Phase 0 --- 仓库勘察与工程决策
-   总体状态：In Progress（勘察与决策产出完成，待用户确认决策点 D1--D6 后收尾）
-   最近更新：2026-12-02
-   当前 Git commit：未初始化（git init 待确认，见 `tasks/PHASE0_ASSESSMENT.md` D4）

## Phase 0 产出

-   `tasks/PHASE0_ASSESSMENT.md`：环境勘察、架构可行性、分阶段计划、
    每阶段测试验收方案、风险清单 R1--R14、待确认决策点 D1--D6。
-   `docs/adr/ADR-0001` 依赖与平台版本锁定（含 2026-12-02 实查版本表）。
-   `docs/adr/ADR-0002` 仓库与目录结构。
-   `docs/adr/ADR-0003` 事件存储、索引与幂等写入。
-   `docs/adr/ADR-0004` 认证、会话与密钥管理（提案，待确认）。

## 阶段状态

  阶段                   状态          测试   备注
  ---------------------- ------------- ------ ------
  Phase 0 仓库勘察       In Progress   ---    待确认 D1--D6 后 Done
  Phase 1 工程骨架       Not Started   ---    阻塞项：Docker 环境（D1）
  Phase 2 用户与权限     Not Started   ---
  Phase 3 文件接入       Not Started   ---
  Phase 4 解析标准化     Not Started   ---
  Phase 5 异步与大文件   Not Started   ---
  Phase 6 搜索           Not Started   ---
  Phase 7 异常检测       Not Started   ---
  Phase 8 AI 分析        Not Started   ---
  Phase 9 实时采集       Not Started   ---
  Phase 10 报告工作台    Not Started   ---
  Phase 11 发布验证      Not Started   ---

允许状态：Not Started / In Progress / Blocked / Done。

## 已知风险

-   ClickHouse 与 OpenSearch 双写不存在跨库事务，需要幂等和
    reconciliation。（方案见 ADR-0003）
-   10GB 文件性能取决于硬件、日志格式、索引策略和存储设备。
-   OpenSearch 与 ClickHouse 同机运行需要足够内存和磁盘。
-   多行日志自动识别存在格式歧义，必须允许配置和保留原始数据。
-   云端 AI 的脱敏不能保证识别所有秘密，需默认关闭外发并支持用户审查。
-   实时目录采集只覆盖 LogMind 主机本地可访问目录，V1 不支持远程 Agent。
-   本机未安装 Docker/WSL2，Phase 1 集成测试环境待定（决策点 D1）。
-   本机访问 PyPI/npm 需经代理 `http://192.168.1.2:7890`，构建与部署环境
    需配置等效代理出口。
-   celery 5.7/kombu 与 redis-py 8.2 兼容性需 Phase 1 冒烟验证（ADR-0001）。
-   TypeScript 7 尚未被 Vue 工具链完全支持，前端锁定 TS 6.0.3（ADR-0001）。
-   单机 32GB 需为各容器设置内存上限，避免 ClickHouse/OpenSearch 与
    PostgreSQL/Worker 争用内存（风险 R6）。

## 变更记录

  日期         阶段     更新人       说明
  ------------ -------- ------------ --------------------------------------
  待开始       ---      ---          初始状态
  2026-12-02   Phase 0  Claude Code  完成勘察与依赖调研；产出 PHASE0_ASSESSMENT.md 与 ADR-0001~0004；版本经 PyPI/npm 实查锁定；待用户确认后进入 Phase 1
