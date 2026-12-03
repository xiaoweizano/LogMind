# LogMind V1 安全测试报告

> 对照 `docs/ACCEPTANCE.md` §5 安全验收逐项映射。所有"✅ 自动化"条目均有
> 对应 pytest 测试且全绿（最近回归：167 passed，2026-12-03）。
> 测试代码位置：`backend/app/tests/`（unit/integration）。

## 1. 验收项映射

| ACCEPTANCE §5 验收项 | 状态 | 覆盖测试 |
| --- | --- | --- |
| 路径穿越测试 | ✅ 自动化 | `test_uploads.py`（特殊文件名清洗）、`test_security_regression.py::test_safe_join_blocks_traversal`（含 CI 抓到的 Linux 平台 bug 修复） |
| Zip Slip 测试 | ✅ 自动化 | `test_uploads.py::test_zip_slip_rejected`（`../` 成员）、`test_zip_absolute_path_rejected`（绝对路径成员）；另有符号链接/加密成员拒绝逻辑 |
| Zip Bomb 测试 | ✅ 自动化 | `test_uploads.py::test_zip_bomb_ratio_rejected`（压缩比 200:1 上限）；另有解压总量/成员数/单成员大小限制 |
| 未授权 API 测试 | ✅ 自动化 | `test_projects_rbac.py::test_unauthenticated_requests_rejected`（401）、各资源路由匿名访问用例 |
| 跨项目 IDOR 测试 | ✅ 自动化 | `test_projects_rbac.py::test_cross_project_access_returns_404`（成员访问未授权项目一律 404，不泄露存在性）；`test_cross_project_upload_session_hidden` |
| CSRF/XSS 基础测试 | ✅ 自动化 | `test_auth_flow.py`：缺头/伪造头/篡改 cookie 签名均 403；XSS 防护依赖 Vue 模板转义 + API JSON（无 HTML 渲染用户输入） |
| 密钥不出现在前端/日志/错误响应 | ✅ 自动化 | `test_ai_api.py::test_provider_key_never_returned`（列表响应与原始文本均断言无密钥）；错误响应测试断言不泄露内部细节 |
| AI 脱敏和外发开关测试 | ✅ 自动化 | `test_ai.py`（脱敏语料 6 类、一致性替换）、`test_ai_api.py::test_run_blocked_when_project_policy_off`（全局关+项目未授权 → 零云端请求断言） |
| 自定义 Provider SSRF 防护测试 | ✅ 自动化 | `test_ai.py`：https 强制/私网 IP 拒绝/loopback 拒绝/端口限制/URL 凭据拒绝/本地 allowlist 正反用例；运行时双重校验（注册+调用） |
| 搜索 DSL 注入测试 | ✅ 自动化 | `test_query.py::test_parse_injection_shapes_are_plain_terms`（`OR 1=1; DROP` 一律作普通词）、未知字段 422、LIKE 通配符转义、全参数绑定（断言 SQL 中无明文值） |
| 报告下载权限测试 | ✅ 自动化 | `test_reports.py::test_report_delete_requires_project_admin`（viewer 403）、`test_security_regression.py::test_report_download_of_other_project_hidden`（越权 404） |

## 2. 认证与授权（超出 §5 基线的补充验证）

- 会话：服务端 session（SHA-256 摘要存储）+ HttpOnly/SameSite cookie（`test_auth_flow.py` 断言 cookie 标志）
- 登录限速：用户级锁定（3 次失败→429）+ IP 维度令牌桶（`test_login_ip_rate_limit`）
- 密码修改吊销全部会话（`test_password_change_revokes_all_sessions`）
- 禁用用户立即失效 + 登录拒绝（`test_disabled_user_cannot_login`）
- bootstrap 重复初始化拒绝（`test_bootstrap_admin_rejected_when_exists`）
- 审计覆盖：登录成功/失败/锁定、用户/项目/成员/规则/报告变更全部落审计并可查询

## 3. 输入安全（上传/解析链路）

- 10GB 级流式处理不整读内存（`test_pipeline.py` RSS 监控 + 模糊测试）
- 跨块 UTF-8 多字节不损坏（`test_encoding.py`）；GBK/BOM 识别
- 超长行截断标注；无法解析行保留 raw 不丢弃（`test_parsers.py::test_unknown_line_kept_raw`）
- hypothesis 模糊测试：任意字节解码/切分不抛错、内容不丢失

## 4. 交付边界（诚实声明）

| 项 | 状态 | 说明 |
| --- | --- | --- |
| 渗透级测试（第三方） | ⏳ 未做 | 建议发布前委托 |
| XSS 深度（DOM 型/CSP） | 🟡 基础 | Vue 转义覆盖存储型；CSP 头未配置（Nginx 层可加） |
| 速率限制（IP 维度） | ✅ 已做 | 登录与搜索均有进程内限速；多实例部署需迁 Redis |
| SSRF（DNS 重绑定） | 🟡 部分 | 注册+调用双重校验覆盖解析 IP；DNS 重绑定窗口（解析两次）未专门防护，可后续加 pin |
| 审计日志防篡改 | 🟡 基础 | 管理员可查不可改；未做链式哈希/只附加存储 |

## 5. 结论

ACCEPTANCE §5 所列 10 项安全验收全部有自动化测试覆盖且通过。
标记 🟡 的三项为深度加固候选，不阻塞 V1 RC，建议列入 V1.1 安全加固迭代。
