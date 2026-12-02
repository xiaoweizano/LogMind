# LogMind V1 数据模型与存储设计

## 1. 数据分层

### PostgreSQL：控制面和元数据

存储： - users - roles / permissions - workspaces（V1
可每个部署有一个默认 workspace，但保留实体） - projects /
project_members - data_sources - log_files / file_generations -
ingestion_tasks / task_batches / checkpoints - parser_configs -
detection_rules / rule_versions - anomaly_groups - incidents /
incident_events - ai_provider_configs（只存密文或密钥引用） -
ai_analyses / ai_usage - reports - audit_logs - retention_policies

### ClickHouse：事件数据

保存标准化日志事件及可用于分析的字段。建议按事件时间分区，按
project_id、时间、source_id 等常用查询维度设计排序键。最终 DDL
必须通过真实查询模式和基准测试验证。

建议字段： - event_id String - project_id UUID/String - source_id
UUID/String - file_id UUID/String - file_generation String - byte_start
UInt64 - byte_end UInt64 - line_start UInt64 - line_end UInt64 -
event_time DateTime64(3, 'UTC') - ingest_time DateTime64(3, 'UTC') -
level LowCardinality(String) - service LowCardinality(String) - host
LowCardinality(String) - logger String - thread String - process_id
String - trace_id String - span_id String - message String -
exception_type String - exception_text String - parser_name
LowCardinality(String) - parser_version String - parse_status
LowCardinality(String) - raw_preview
String（有长度上限；原文仍以原始文件为准） - attributes Map(String,
String)

避免把高基数字段全部设为 LowCardinality。对超大 raw/message
字段需评估存储成本。

### OpenSearch：可重建搜索索引

索引只保存搜索需要的字段和必要的原文片段。必须有： - 明确
mapping，避免动态字段无限膨胀。 - project_id 权限过滤。 -
时间字段标准化。 - 字段长度限制。 - 生命周期/删除策略。 - 从 ClickHouse
或原始文件重建索引的工具。

### 文件系统：原始日志和导出文件

``` text
/data/logmind/
  raw/{workspace_id}/{project_id}/{file_id}/...
  staging/{upload_id}/...
  reports/{project_id}/{report_id}/...
  backups/...
  temp/...
```

路径由服务端生成，不使用用户文件名直接拼接为路径。用户文件名只作为元数据展示。目录权限最小化，禁止
Web 服务器直接列目录。

## 2. 主要表字段建议

### users

-   id
-   email（唯一）
-   display_name
-   password_hash
-   status
-   created_at / updated_at / last_login_at

### projects

-   id
-   workspace_id
-   name
-   description
-   created_by
-   status
-   created_at / updated_at

### project_members

-   project_id
-   user_id
-   role_id
-   added_at
-   unique(project_id, user_id)

### data_sources

-   id
-   project_id
-   name
-   source_type（upload/directory）
-   config_json（不存秘密明文）
-   status
-   created_by
-   created_at / updated_at

### log_files

-   id
-   project_id
-   source_id
-   original_name
-   storage_key
-   size_bytes
-   sha256
-   detected_format
-   encoding
-   status
-   created_at

### file_generations

-   id
-   log_file_id
-   identity_key
-   device_id
-   inode
-   size_bytes
-   mtime_ns
-   generation
-   status

### ingestion_tasks

-   id
-   project_id
-   source_id
-   log_file_id
-   status（queued/running/paused/cancel_requested/cancelled/succeeded/partial/failed）
-   bytes_total
-   bytes_processed
-   events_parsed
-   events_written
-   parse_errors
-   current_stage
-   error_code / error_message
-   started_at / finished_at
-   created_by
-   created_at / updated_at

### task_checkpoints

-   id
-   task_id
-   file_generation_id
-   committed_offset
-   committed_batch_id
-   updated_at

### anomaly_groups

-   id
-   project_id
-   source_id
-   fingerprint
-   title
-   severity
-   first_seen_at / last_seen_at
-   occurrence_count
-   detector_type
-   detector_version
-   status

### incidents

-   id
-   project_id
-   title
-   severity
-   status（open/acknowledged/resolved/ignored）
-   first_seen_at / last_seen_at
-   summary
-   created_at / updated_at

### incident_events

-   incident_id
-   anomaly_group_id
-   relation_type
-   relation_reason
-   confidence_label
-   created_at

### ai_analyses

-   id
-   project_id
-   incident_id（nullable）
-   analysis_type
-   provider
-   model
-   prompt_version
-   redaction_policy_version
-   evidence_event_ids_json
-   result_json
-   status
-   token_input / token_output
-   estimated_cost
-   created_by
-   created_at

### audit_logs

-   id
-   actor_user_id
-   project_id（nullable）
-   action
-   resource_type / resource_id
-   outcome
-   ip_address
-   metadata_json（禁止存秘密）
-   created_at

## 3. 数据保留与删除

-   原始日志、ClickHouse 事件、OpenSearch 索引和报告分别定义保留策略。
-   默认保留期由管理员配置，不在代码中写死。
-   删除项目时先执行权限校验和二次确认，记录审计，再进入异步删除工作流。
-   删除工作流需有状态、重试、失败告警。
-   OpenSearch 索引可重建，但删除请求必须同步处理索引。
-   备份需明确包含 PostgreSQL、配置、原始文件；ClickHouse/OpenSearch
    可按策略备份或重建。
-   提供恢复演练文档。
