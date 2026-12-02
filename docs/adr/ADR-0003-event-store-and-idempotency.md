# ADR-0003 事件存储、索引与幂等写入

- 状态：Accepted（2026-12-02 用户确认；表引擎与去重参数以 Phase 5/6 实测数据复核后定稿）
- 日期：2026-12-02
- 背景：ARCHITECTURE.md §5.1 要求跨 ClickHouse/OpenSearch 无事务双写时采用
  至少一次投递 + 幂等键。本 ADR 落实具体机制。

## 1. 事件 ID（幂等键）

- `event_id = sha256(source_id + file_generation_id + byte_start + byte_end + parser_version)`，
  存为 `FixedString(64)` 十六进制。
- 同一原始字节范围在同一 parser_version 下重投产生相同 event_id，
  重试/重放天然幂等（ARCHITECTURE.md §5.2 的要求）。

## 2. ClickHouse

```sql
CREATE TABLE events (
  event_id        FixedString(64),
  project_id      UUID,
  source_id       UUID,
  file_id         UUID,
  file_generation UUID,
  byte_start      UInt64,  byte_end  UInt64,
  line_start      UInt64,  line_end  UInt64,
  event_time      DateTime64(3, 'UTC'),
  ingest_time     DateTime64(3, 'UTC'),
  level           LowCardinality(String),
  service         LowCardinality(String),
  host            LowCardinality(String),
  logger String, thread String, process_id String,
  trace_id String, span_id String,
  message String,
  exception_type String, exception_text String,
  parser_name LowCardinality(String),
  parser_version LowCardinality(String),
  parse_status LowCardinality(String),
  raw_preview String,            -- 上限（初值 4 KiB），原文以原始文件为准
  attributes Map(String, String)
) ENGINE = ReplacingMergeTree(ingest_time)
PARTITION BY toYYYYMM(event_time)
ORDER BY (project_id, event_time, source_id, event_id);
```

- 引擎选 `ReplacingMergeTree(ingest_time)`：单机非 Replicated 表没有
  `insert_deduplicate`，至少一次重投只能依赖后台合并去重 + 查询层去重。
- 查询层封装统一加 `FINAL` 或 `event_id` 去重子查询，禁止业务 SQL 直连；
  Phase 6 基准测试对比两种方式的 P95 后定稿。
- 分区按月；保留策略通过 `ALTER TABLE ... DROP PARTITION` 实现。
- **写入会话显式 `async_insert=0`**（26.3+ 服务端默认开启）：保证批次写入
  可同步确认、checkpoint 可推进（ADR-0001 兼容性要点）。
- `message`/`raw_preview` 长度上限与截断标记在 Phase 4 定稿，Phase 11 容量
  实测后调整。

## 3. OpenSearch

- 索引模板 `logmind-events-{yyyy.MM}` + 写/读 alias；显式 mapping
  （`dynamic: strict`），字段为搜索所需子集 + `raw_preview` 截断片段。
- `_id = event_id`：upsert 语义天然幂等。
- `project_id` 为 keyword 必过滤字段；ISM 策略管理保留与删除。
- 索引可从 ClickHouse（或原始文件）重建；重建工具位于 `backend/tools/`，
  Phase 6 交付。OpenSearch 不可用时按项目策略降级为仅 ClickHouse 写入，
  待补偿批次记录在 PostgreSQL。

## 4. Checkpoint 与对账

- PostgreSQL `task_batches` 为唯一事实来源，状态机：
  `pending → ch_committed → os_committed（或 os_skipped） → committed`。
- 文件 offset 仅在批次 `committed` 后推进到 `task_checkpoints`。
- 重试/恢复：从最后 committed offset 重读，重放批次靠 event_id 幂等。
- Scheduler 运行 reconciliation 任务：对比 `task_batches` 与 ClickHouse
  按 batch 标记的计数，补偿 `os_skipped` 批次与异常悬挂批次。
- 重放需要 batch 可重入：批次内事件缓存重读自原始文件（不依赖内存），
  因此批次边界必须记录 byte range。

## 5. Redis

- 仅作 Celery broker/result backend（result 设 TTL）与短期缓存；
  任务真相在 PostgreSQL（REDIS 重启后任务状态不丢失，见 ACCEPTANCE §4）。

## 6. PostgreSQL

- 表清单遵循 DATA_MODEL.md；新增 `sessions`（会话，见 ADR-0004）。
- Alembic 全量管理迁移；`audit_logs` V1 为单表 + 定期归档任务。
- 所有表带 `project_id` 的（除全局表）建立索引；查询上限与超时由
  services/search 层强制。

## 备选方案（已放弃）

- MergeTree + 查询时 `GROUP BY event_id`：查询去重成本高于合并去重，
  且无版本列语义；放弃。
- OpenSearch 作为主存储、ClickHouse 只做统计：违反存储原则
  （索引必须可重建，不能成为唯一数据来源）；违反冻结架构，放弃。
