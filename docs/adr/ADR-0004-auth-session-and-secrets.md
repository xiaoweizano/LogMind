# ADR-0004 认证、会话与密钥管理

- 状态：Accepted（2026-12-02 用户确认）
- 日期：2026-12-02
- 背景：API_AI_SPEC.md §1 要求"服务端 session 或安全的短时 access token +
  refresh 机制；优先采用 HttpOnly、Secure（HTTPS）Cookie"；SECURITY_DEPLOYMENT.md
  §1 要求 Argon2id、CSRF、禁止默认 admin/admin、密钥加密存储。

## 决定

### 密码

- `argon2-cffi` 实现 Argon2id；参数使用库默认安全值并集中配置。

### 会话（服务端 session，不使用 JWT）

- 登录成功生成不透明随机 token（`secrets.token_urlsafe(32)`）。
- PostgreSQL `sessions` 表存储 token 的 HMAC-SHA256 摘要（不存原值）、
  user_id、创建/过期/最后活跃时间、IP 摘要。
- Cookie：`HttpOnly; Secure; SameSite=Lax; Path=/`，携带 session token。
- 滑动过期 + 绝对过期上限；修改密码/登出使该用户全部会话失效。
- 理由：满足"会话失效"与撤销要求，无 JWT 黑名单复杂度，无新增依赖。

### CSRF

- Cookie 认证下的状态变更请求要求 `X-CSRF-Token` 头与 session 绑定的
  随机 token 匹配（double-submit + 服务端校验）；SameSite=Lax 兜底。
- 前端在登录后通过 `GET /auth/me` 获取 CSRF token。

### 管理员初始化

- `uv run python -m app.cli bootstrap-admin`：交互式或经一次性环境变量
  `LOGMIND_BOOTSTRAP_SECRET` 创建首个 System Admin；不提供任何默认账号。
- 容器部署时通过 `docker compose exec api ...` 执行。

### 登录限速与审计

- 登录失败按用户名 + 来源 IP 限速：PG 计数兜底，Redis 计数可用时优先；
  超限锁定一段时间并写审计。
- 登录、登出、密码修改、权限变更全部写 `audit_logs`。

### AI Provider 密钥存储

- 服务端 `LOGMIND_SECRET_KEY`（.env，权限 600，不入库不入前端）派生
  Fernet 密钥；`ai_provider_configs.api_key` 加密后落库，或引用环境变量。
- 任何 API、日志、错误响应不回传密钥明文。

## 备选方案（已放弃）

- JWT access + refresh token：撤销/黑名单复杂度高，session 模型更贴合
  规格中"会话失效"要求；放弃。
- 把 CSRF 依赖 SameSite 单项防护：不满足规格"CSRF 防护适用于 Cookie
  认证的状态变更请求"的显式要求；放弃。
