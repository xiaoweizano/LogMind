# LogMind V1 API 与 AI 设计规格

## 1. API 规范

-   Base path：`/api/v1`
-   JSON API 使用 Pydantic schema。
-   认证：服务端 session 或安全的短时 access token + refresh
    机制；优先采用 HttpOnly、Secure（HTTPS）Cookie，避免将长期 Token 存
    localStorage。
-   所有项目资源 API 执行服务端 RBAC。
-   统一错误结构：

``` json
{
  "error": {
    "code": "RESOURCE_NOT_FOUND",
    "message": "Requested resource was not found",
    "request_id": "..."
  }
}
```

-   所有列表接口有分页和最大 limit。
-   所有时间使用 ISO 8601 UTC。
-   OpenAPI 文档需与实现同步。

## 2. API 范围

### Authentication

-   `POST /auth/login`
-   `POST /auth/logout`
-   `POST /auth/refresh`（若采用 refresh token）
-   `GET /auth/me`
-   `POST /auth/password/change`

### Users and projects

-   `GET/POST /users`
-   `GET/PATCH /users/{id}`
-   `GET/POST /projects`
-   `GET/PATCH/DELETE /projects/{id}`
-   `GET/POST/DELETE /projects/{id}/members`

### Sources and uploads

-   `GET/POST /projects/{id}/sources`
-   `GET/PATCH/DELETE /sources/{id}`
-   `POST /projects/{id}/uploads/init`
-   `PUT /uploads/{upload_id}/parts/{part_number}`
-   `POST /uploads/{upload_id}/complete`
-   `GET /uploads/{upload_id}`
-   `POST /sources/{id}/scan`
-   `POST /sources/{id}/watch/start`
-   `POST /sources/{id}/watch/stop`

### Tasks

-   `GET /projects/{id}/tasks`
-   `GET /tasks/{id}`
-   `POST /tasks/{id}/cancel`
-   `POST /tasks/{id}/retry`
-   `GET /tasks/{id}/events`（SSE）

### Logs and analysis

-   `POST /projects/{id}/logs/search`
-   `GET /events/{event_id}`
-   `GET /events/{event_id}/context`
-   `GET /projects/{id}/anomaly-groups`
-   `GET /anomaly-groups/{id}`
-   `GET /projects/{id}/incidents`
-   `GET /incidents/{id}`
-   `POST /incidents/{id}/acknowledge`
-   `POST /incidents/{id}/resolve`
-   `POST /incidents/{id}/ignore`
-   `GET /incidents/{id}/timeline`

### AI

-   `GET/PUT /admin/ai/providers`
-   `GET/PUT /projects/{id}/ai-policy`
-   `POST /projects/{id}/ai-analyses`
-   `GET /ai-analyses/{id}`
-   `POST /ai-analyses/{id}/chat`
-   `GET /ai-analyses/{id}/usage`

### Reports

-   `POST /projects/{id}/reports`
-   `GET /projects/{id}/reports`
-   `GET /reports/{id}`
-   `GET /reports/{id}/download`
-   `DELETE /reports/{id}`

以上为 API 设计范围；具体方法和请求体在实现时写入
OpenAPI，不得为了赶进度省略权限校验。

## 3. 搜索查询

前端可提供： - 过滤器构建器。 -
简单查询语法：`level:ERROR service:payment "connection timeout"`。 -
时间范围、主机、数据源、Trace ID。

服务端将查询语法解析成安全 AST，再转换为 ClickHouse/OpenSearch
DSL。禁止字符串拼接 SQL/DSL。限制： - 必须有 project scope。 -
默认必须有时间范围；管理员可配置最大时间跨度。 - 最大返回数。 -
查询超时。 - 正则复杂度/危险模式保护。 - 查询审计和速率限制。

## 4. AI Provider 接口

统一抽象：

``` python
class AIProvider(Protocol):
    async def generate(
        self,
        *,
        messages: list[dict[str, str]],
        model: str,
        max_tokens: int,
        timeout_seconds: float,
    ) -> ProviderResponse: ...
```

Provider 能力需声明： - 支持的 API 类型。 - 模型名称。 -
上下文长度（如已知）。 - JSON/structured output 能力。 -
是否本地部署。 - 超时和最大输出 Token。 - 用量信息是否可返回。

Provider 实现： - Anthropic Messages API。 - OpenAI-compatible Chat
Completions。 - Ollama OpenAI-compatible
endpoint（需测试具体兼容性）。 - 自定义 endpoint
仅允许管理员配置；禁止用户输入任意 URL 造成 SSRF。

## 5. AI 数据策略

默认： - 脱敏开启。 - 云端 AI 关闭，直到管理员配置 Provider
并明确启用。 - 本地 Provider 可配置为不出网。 -
项目策略不得覆盖系统级禁用外发的限制。 -
每次云端调用前，记录项目、Provider、模型、证据范围、脱敏策略版本和用户/自动触发来源。 -
UI 显示本次调用会发送脱敏后的哪些字段/证据摘要。 -
禁止传输完整原始文件。 - 不记录完整 prompt 中的敏感正文到普通应用日志。

脱敏至少支持： - 密码、password、passwd。 - API key、access
token、refresh token。 - Authorization header、Bearer token。 -
常见数据库 URL 凭据。 - 邮箱、手机号、IP 等可配置策略。 -
用户自定义正则规则。 -
保留可用于关联的稳定替换标识（同一秘密可在一次分析中一致替换），但不能保留原值。

脱敏需有测试集，避免只依赖一个正则表达式。

## 6. 上下文构建

AI Context Builder 接收： - 项目和时间范围。 - Incident / anomaly
group。 - 真实事件 ID。 - 事件前后窗口。 - 聚类模板和计数。 - 关联 Trace
ID / service / host。 - 规则检测结果。 - 用户问题。

输出： - 去重证据。 - 按相关性和时间排序的片段。 - Token 预算。 -
证据索引表。 - 被省略内容摘要。

上下文应限制最大事件数、最大字符数和 Token
数。不能将所有匹配日志直接发送给模型。

## 7. AI 输出 Schema

``` json
{
  "summary": "string",
  "observations": [
    {
      "statement": "string",
      "evidence_refs": ["event_id"]
    }
  ],
  "hypotheses": [
    {
      "statement": "string",
      "confidence": "low|medium|high",
      "reasoning": "string",
      "evidence_refs": ["event_id"]
    }
  ],
  "alternative_causes": ["string"],
  "unknowns": ["string"],
  "recommendations": [
    {
      "action": "string",
      "reason": "string",
      "risk": "low|medium|high"
    }
  ]
}
```

模型 confidence 是定性判断，不宣传为经过校准的概率。服务端必须验证
schema 和证据引用。无效证据引用不得显示为真实引用。

## 8. AI 故障处理

-   超时、429、5xx、网络错误有分类。
-   指数退避并加入随机抖动；设置最大重试次数。
-   用户可取消。
-   Provider 故障不阻塞导入/规则检测。
-   JSON 输出校验失败可做一次受限修复请求；仍失败则标记失败。
-   保存分析状态、错误码、模型、用量和提示词版本。
-   不在错误信息中暴露密钥或完整敏感请求。
