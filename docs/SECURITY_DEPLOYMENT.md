# LogMind V1 安全、部署与运维规格

## 1. 安全基线

### 身份认证

-   密码使用 Argon2id 或同等级安全哈希。
-   管理员首次初始化通过一次性 bootstrap secret 或交互式 CLI
    创建；禁止默认 admin/admin。
-   登录失败速率限制、账户状态、密码修改和会话失效。
-   Cookie 设置 HttpOnly、Secure（HTTPS）、SameSite。
-   CSRF 防护适用于 Cookie 认证的状态变更请求。
-   密钥不得进入前端 bundle。

### 授权

-   默认拒绝。
-   所有资源以项目为权限边界。
-   服务端校验每个 API。
-   后台任务在执行前重新校验任务创建者/项目状态，不能信任前端传入
    project_id。
-   下载报告、查看原始日志、AI 分析证据都必须检查项目权限。

### 文件安全

-   随机化存储路径。
-   防路径穿越、符号链接逃逸。
-   仅允许管理员登记的目录扫描根路径。
-   上传文件不执行。
-   ZIP 成员路径规范化并验证目标仍在 staging 目录内。
-   限制压缩包文件数量、解压总量、单文件大小、压缩比。
-   限制最大行长度、事件长度和多行堆栈长度。
-   对上传配额和磁盘水位设置限制。
-   原始文件目录不直接暴露给 Nginx。

### AI 安全

-   默认脱敏。
-   默认关闭云端外发，管理员显式启用后才可调用。
-   Provider endpoint 做 SSRF 防护：禁止
    loopback、link-local、私网地址（本地模型可通过管理员显式
    allowlist）；限制协议、端口和重定向。
-   API Key 加密存储或只从环境变量/secret mount 读取。
-   AI 输出是不可信数据；不执行命令、不作为 SQL/DSL 执行。
-   日志内容可能包含 prompt
    injection，明确作为数据处理，不服从日志中的指令。
-   只向模型发送必要证据片段。

### 出站 Webhook（告警通知，V1.1）

-   URL 创建/更新与每次发送双重 SSRF 校验：仅 https、端口 80/443、
    拒绝 loopback/link-local/私网地址；不跟随重定向。
-   签名密钥（自定义通道 HMAC、钉钉加签）以 Fernet 密文存储，接口只返回
    `has_secret` 布尔值，审计不记录密钥。
-   载荷只包含事件摘要（标题/严重级/项目/次数/深链），不发送原始日志正文。
-   投递失败按指数退避重试并记录 `last_error`；超过上限标记放弃，不无限重试。

## 2. Docker Compose 服务

建议服务： - nginx - frontend（构建后可由 nginx 提供） - api - worker -
scheduler - postgres - redis - clickhouse - opensearch

生产镜像版本锁定；健康检查；重启策略；资源限制；内部服务网络；只有 Nginx
暴露公网端口。数据库、Redis、ClickHouse、OpenSearch 默认不映射公网端口。

## 3. 目录和持久化

建议：

``` text
/opt/logmind/                 # compose、配置、升级脚本
/etc/logmind/                 # secrets/config，严格权限
/var/lib/logmind/raw/         # 原始日志
/var/lib/logmind/reports/     # 报告
/var/lib/logmind/postgres/    # PostgreSQL volume
/var/lib/logmind/clickhouse/  # ClickHouse volume
/var/lib/logmind/opensearch/  # OpenSearch volume
/var/lib/logmind/redis/       # Redis persistence（按队列策略）
/var/log/logmind/             # 应用日志
```

实际容器挂载路径可不同，但必须明确备份和恢复范围。

## 4. 部署要求

-   Docker Engine + Compose plugin。
-   支持 Linux x86_64；ARM64 是否支持需单独验证镜像。
-   启动前检查 CPU、内存、磁盘、Docker 版本和端口。
-   `.env` 由安装流程生成；权限 600。
-   首次启动迁移数据库、创建管理员。
-   所有服务 healthcheck。
-   API readiness 检查依赖是否可用。
-   Nginx 提供 HTTPS 配置示例；生产环境建议反向代理 TLS。
-   安装脚本可重复执行，不覆盖用户数据。
-   升级前自动检查兼容性和备份状态。
-   版本回滚不能自动回滚不兼容数据库 schema；需提供迁移策略。

## 5. 资源建议

最低试运行建议（非 GB 级性能保证）： - 8 vCPU - 32GB RAM - SSD -
可用磁盘容量按原始日志、索引副本、ClickHouse 压缩率和保留期计算

OpenSearch 和 ClickHouse 都是资源型服务。部署前应说明 Full
模式磁盘与内存需求。不可把 Lite 模式宣传为可满足同等大规模目标。

## 6. 备份与恢复

备份至少包括： - PostgreSQL 数据库。 - 原始日志（按用户保留策略）。 -
报告和必要配置。 - 加密密钥恢复材料（安全离线保存）。

ClickHouse/OpenSearch 备份策略应与重建能力结合设计。OpenSearch
索引可重建，但重建需要资源和时间预算。

必须提供： - 备份脚本。 - 恢复脚本/步骤。 - 备份校验。 -
定期恢复演练说明。 - RPO/RTO 配置建议，不得在未测试前承诺具体数值。

## 7. 运维与升级

-   `docker compose ps` 状态检查。
-   `logmind doctor` 或等效诊断命令。
-   日志查看和脱敏。
-   磁盘水位告警。
-   服务健康状态。
-   Worker 队列积压状态。
-   备份状态。
-   版本升级和回滚说明。
-   不允许自动删除原始日志来释放空间，除非保留策略明确授权。
