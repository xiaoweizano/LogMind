# LogMind V1 技术架构

## 1. 架构原则

-   单机部署、模块化单体。
-   API、Worker、Scheduler 分进程运行。
-   存储职责分离。
-   原始文件为原始证据，标准事件进入分析存储。
-   全文索引可重建。
-   任务状态持久化，Redis 不作为唯一事实来源。
-   所有关键处理链路可观测、可恢复、幂等。
-   为未来 Agent 接入预留抽象，但 V1 不交付远程 Agent 集群。

## 2. 技术基线

  组件          技术                        责任
  ------------- --------------------------- ------------------------
  Runtime       Python 3.12+                后端运行时
  API           FastAPI + Pydantic          HTTP API、OpenAPI
  ORM           SQLAlchemy 2.x              PostgreSQL
  Migration     Alembic                     数据库迁移
  Queue         Celery + Redis              异步任务
  Frontend      Vue 3 + TypeScript + Vite   Web UI
  UI            Element Plus                组件
  Charts        ECharts                     统计图
  Metadata DB   PostgreSQL                  用户、项目、任务、配置
  Event Store   ClickHouse                  标准化事件、聚合
  Search        OpenSearch                  全文检索
  Raw Storage   Linux filesystem            原始日志、报告
  Proxy         Nginx                       统一入口
  Deployment    Docker Compose              单机部署

版本应在项目启动时选择兼容的稳定版本并锁定，不允许使用浮动 `latest`
镜像作为生产默认值。

## 3. 逻辑架构

``` text
Browser
  |
  v
Nginx
  |-------------------- static Vue assets
  |
  v
FastAPI
  |-- Authentication / RBAC
  |-- Projects / Data Sources
  |-- Upload / Search API
  |-- Task API
  |-- AI / Report API
  |-- SSE or WebSocket
  |
  +---- PostgreSQL (metadata and task truth)
  +---- Redis (Celery broker/cache)
  |
  v
Celery Workers
  |-- Ingestion pipeline
  |-- Parsing and normalization
  |-- Detection and clustering
  |-- Correlation and incidents
  |-- AI orchestration
  |-- Report generation
  |
  +---- ClickHouse (events)
  +---- OpenSearch (search index)
  +---- Raw file storage

Scheduler
  |-- Directory polling
  |-- retention jobs
  |-- periodic analysis
  |-- cleanup and health jobs
```

## 4. Python 包结构建议

``` text
backend/
  app/
    main.py
    core/
      config.py
      logging.py
      security.py
      permissions.py
      errors.py
    api/
      v1/
        auth.py
        users.py
        projects.py
        data_sources.py
        uploads.py
        tasks.py
        logs.py
        anomalies.py
        incidents.py
        ai.py
        reports.py
        settings.py
    models/
    schemas/
    db/
      postgres.py
      clickhouse.py
      opensearch.py
      migrations/
    services/
      auth/
      projects/
      ingestion/
      search/
      analysis/
      incidents/
      reports/
    ingestion/
      readers/
      archive/
      file_identity.py
      checkpoints.py
      pipeline.py
    parsers/
      base.py
      registry.py
      json_parser.py
      csv_parser.py
      syslog_parser.py
      nginx_parser.py
      apache_parser.py
      multiline.py
      autodetect.py
    normalization/
      event.py
      timestamp.py
      encoding.py
    detection/
      rules/
      template_mining/
      statistics/
    clustering/
    correlation/
    ai/
      providers/
      redaction/
      context_builder.py
      schemas.py
      orchestrator.py
      prompts/
    storage/
      raw_files.py
      clickhouse_events.py
      opensearch_index.py
    tasks/
      celery_app.py
      ingestion_tasks.py
      analysis_tasks.py
      report_tasks.py
    reports/
    scheduler/
    tests/
```

模块化单体不代表所有代码都要做成独立服务；以上是代码职责边界。

## 5. 导入流水线

``` text
Source
 -> Validate permission and quota
 -> Store immutable raw file
 -> Create ingestion task
 -> Stream reader
 -> Decode and split lines
 -> Multiline assembler
 -> Parser selection
 -> Normalize event
 -> Batch buffer
 -> ClickHouse batch insert
 -> OpenSearch indexing (policy-controlled)
 -> Persist checkpoint
 -> Detection / clustering
 -> Incident correlation
 -> Optional AI
```

### 5.1 Checkpoint 一致性

Checkpoint 只在一个批次的必要持久化动作成功后推进。由于 ClickHouse 与
OpenSearch 不提供跨库事务，采用至少一次处理 + 幂等键：

-   PostgreSQL 记录批次状态与 offset。
-   ClickHouse 使用稳定事件 ID，设计去重/版本策略。
-   OpenSearch 使用稳定 `_id` upsert。
-   重试时允许重复投递，但最终查询不能出现不可控重复。
-   对无法原子提交的中间状态，提供 reconciliation 任务。

### 5.2 事件 ID

事件 ID 可由稳定输入生成，例如：
`hash(source_id + file_identity + file_generation + byte_start + byte_end + parser_version)`

不能使用每次运行随机 UUID 作为唯一幂等依据。

## 6. 大文件与实时读取

-   二进制读取，块大小配置。
-   不允许 `read()` 全文件。
-   增量 decoder 处理跨块多字节字符。
-   缓存未完成行直到下个块。
-   限制单行最大字节数。
-   多行堆栈有起始模式、最大字节和最大行数。
-   解析和写入采用有界队列。
-   ClickHouse/OpenSearch 变慢时背压。
-   文件偏移与文件 generation 分开管理。
-   轮转识别 inode/设备号（平台可用时）+ 文件指纹。
-   copy-truncate 通过文件大小回退、内容指纹和策略处理。
-   压缩文件按流解压；归档安全限制。
-   实时目录扫描必须限制到管理员登记的根目录。

## 7. 查询架构

-   PostgreSQL 查询项目、数据源、任务和元数据。
-   ClickHouse 查询时间范围、字段过滤、统计聚合。
-   OpenSearch 承担全文查询。
-   搜索服务统一 API，不让前端直接依赖底层数据库。
-   查询条件必须包含 project scope、时间范围、limit。
-   搜索语法由服务端解析成安全查询 DSL；禁止把用户字符串直接拼成
    SQL/DSL。
-   查询支持游标/稳定排序，限制最大时间跨度和结果数。
-   OpenSearch
    索引可按项目/时间策略分片；分片数量需经容量测试确定，避免过度分片。

## 8. 可观测性

必须提供： - API 请求耗时、错误率。 - Celery
队列深度、任务等待时间、成功/失败/重试数。 -
每个导入任务的读取字节、解析行数、写入行数、丢弃/解析失败数。 -
ClickHouse/OpenSearch 写入延迟和失败。 - AI
请求数、Token、耗时、失败和成本估算。 -
原始存储、数据库和索引磁盘占用。 - Worker RSS、CPU。 - 健康检查和
readiness 检查。

日志中禁止输出凭据和未经脱敏的原始日志正文。

## 9. 容量与性能目标

初始基准环境：8 vCPU、32GB
RAM、SSD。目标不是保证值，需在此类明确环境上实测：

-   单文件 10GB 完整导入。
-   单导入任务 RSS 目标不超过 1GB（不含外部存储容器）。
-   3--5 个并行导入任务。
-   20,000 行/秒目标解析吞吐。
-   常用查询 P95 3 秒。
-   实时新增日志可见延迟 5 秒。
-   记录 CPU、RSS、磁盘吞吐、写入批次、查询范围和数据分布。

若压测未达标，应提供实测数据、瓶颈和优化计划，不得伪造通过。
