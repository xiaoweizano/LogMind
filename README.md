# LogMind

[English](README.md) | [简体中文](README.zh-CN.md)

An intelligent log analysis web platform for development, operations, and sysadmin teams. V1 deploys on a single Linux server with Docker Compose; the whole team works through the browser.

The pipeline: upload or continuously collect log files → unified parsing (JSON / JSONL / CSV / Nginx access / syslog / common text / multi-line stacks) → normalized storage in ClickHouse → full-text search → rule / clustering / statistical anomaly detection → incident correlation → AI-assisted root cause analysis (cloud disabled by default, masking + evidence constraints) → report export (HTML / PDF / JSON / CSV).

Deterministic rules and statistics never depend on AI; AI only advises — it never executes shell commands, never modifies your servers, and never auto-fixes production.

## Features

**File ingestion & continuous collection**

- Collection source types: allowlisted directory (optionally recursive), single-file tail (5s fast poll), and Docker `json-file` container logs (read-only host mount, with optional read-only `docker.sock` container discovery); watch start/stop takes effect in the scheduler
- Optional cross-batch multi-line continuation for continuously-written files (open stack blocks are checkpointed and resumed; off by default to avoid dangling events)
- Chunked resumable upload; single-file test target of 10 GB; safe archive extraction (`.zip` / `.tar.gz`) with member-count, per-file size, total-size, compression-ratio and path guards (Zip Slip / zip-bomb protection)
- Server-side allowlisted directory scan and continuous watch; append offsets are checkpointed and resume without duplicates after restart
- logrotate-aware: rename and copy-truncate rotation, compressed archives consumed exactly once, device:inode-based file identity prevents re-ingestion
- Task cancellation, idempotent retries, checkpoint resume; bounded queues produce backpressure when writes slow down

**Parsing & normalization**

- Auto-detection across JSON, JSONL, CSV, Nginx access, syslog, common text formats (log4j, Go, .NET) and multi-line Java stack traces
- UTF-8 / UTF-8 BOM / GBK encodings; overlong-line protection; human-forced parser override with automatic fallback
- Events are normalized (UTC timestamps preserved with original timezone/parse info) and written to daily-partitioned ClickHouse tables; raw files stay untouched as the evidence of record

**Search**

- Full-text search via OpenSearch with ClickHouse aggregation; query syntax: free words, `"exact phrases"`, field filters `level:` `service:` `host:` `logger:` `trace_id:` `span_id:` `parser_name:`
- Keyword highlighting in results (escape-then-wrap, XSS safe); one-click copy of event ID, raw line, and shareable query link — from both the result table and the detail drawer
- Cursor-based pagination (no duplicates, no misses), query length cap, per-request rate limiting and timeout; OpenSearch outages degrade gracefully (`os_skipped`) instead of failing the query
- All queries audited

**Anomaly detection**

- Rule engine with full CRUD (global rules managed by System Admin, per-project rules by Project Admin); pattern/severity changes bump the rule version so findings stay traceable
- Template clustering collapses repetitive lines into patterns
- Statistical spike detection over time buckets
- Incident correlation links related anomalies into problems, with sample-event drill-down

**AI-assisted analysis**

- Providers: Anthropic, OpenAI-compatible, custom OpenAI-compatible endpoints, and local Ollama — API keys live server-side (encrypted config or env) and are never returned to the browser
- Three-layer gating: global policy → project policy → per-request consent; cloud AI is off by default and admins control it per global/project policy
- Sensitive fields are masked before anything leaves the server; the send scope, provider, model, and data handling are disclosed up front
- Structured root-cause output separated into observations / hypotheses / unknowns / recommendations; every claim must cite real `event_id`s — fabricated evidence references are rejected
- Follow-up conversations with a bounded context window; SSRF guards on every outbound provider call (scheme/port/private-IP checks, redirects disabled)
- AI output can never trigger command execution, auto-remediation, or tool calls

**Anomaly notifications (webhooks)**

- Project-level channels for Slack, WeCom, DingTalk, Feishu, or a custom endpoint (HMAC-SHA256 signed)
- Notifies on newly created anomaly groups / incidents; a transactional outbox with a unique dedup key guarantees each event is delivered once
- Delivery state machine: exponential backoff retry, give-up cap, per-channel last-error surfaced in the UI; payloads carry summary + deep link only — never raw log bodies
- URLs go through the same SSRF guard as AI providers (https, port 80/443, private IPs rejected), signing secrets are encrypted at rest and never returned

**Export & dashboard**

- Search results exported as CSV / JSONL: the server pages through the cursor until a row cap (default 100k) and streams the file; CSV cells are formula-injection hardened
- Workbench panels customisable per user and project (persisted server-side): reorder/hide panels, pick widths, and add custom-query panels
- Workbench dashboard with a system health card (component status & latency, RSS, disk usage, queue depth, request error rate, 24h AI usage — System Admin only)
- Report snapshots exported as HTML / PDF / JSON / CSV, with server-side download permission checks
- Dedicated task list page for import/collection job status

**Platform & security**

- Multi-user RBAC: System Admin / User globally; Project Admin / Analyst / Viewer per project — every query and download is authorized server-side, project-scoped
- Session + CSRF protection, login lockout, per-IP rate limiting (Redis-backed, in-process fallback), password strength baseline, login audit with user-agent
- Full audit trail (time / action / result / resource / actor / IP) with a dedicated admin page and prefix filtering
- CSV formula-injection protection in exports; disk watermark protection; CSP / Permissions-Policy headers at Nginx
- Admin metrics endpoint (`/api/v1/admin/metrics`): request counts, error rates, latency buckets, task-state distribution, Celery queue depth, process RSS, data-disk usage, 24h AI usage — degraded fields are marked, not fatal
- Retention loop: OpenSearch ISM policy (hot → read-only → delete) derived from `event_retention_days`, ClickHouse partition-drop executor, audit/report cleanup — all scheduler-driven and idempotent

## Tech Stack

| Layer | Choice |
| --- | --- |
| Backend | Python 3.12 + FastAPI + Celery (API / Worker / Scheduler as separate processes, modular monolith) |
| Frontend | Vue 3 + TypeScript (strict) + Vite + Element Plus |
| Metadata | PostgreSQL 18 (users, projects, data sources, file metadata, tasks & checkpoints, rules, AI results, audit) |
| Events & stats | ClickHouse (daily-partitioned normalized events) |
| Full-text index | OpenSearch (rebuildable; never the only source of truth) |
| Queue / cache | Redis (Celery broker/backend, short-lived cache) |
| Entry | Nginx (static assets + reverse proxy, security headers) |
| Testing | pytest (195) + Vitest (44) + Playwright (13 E2E) |
| Deploy | Docker Compose (8 services) + Nginx |

## Development

Backend (Python 3.12 + uv, needs a reachable PostgreSQL):

```bash
cd backend
uv sync --default-index https://pypi.org/simple
uv run pytest                            # 195 tests, real-PG integration included
uv run uvicorn app.main:app --port 8000
uv run python -m app.cli bootstrap-admin # first-time admin bootstrap
```

Frontend (Node 22):

```bash
cd frontend
npm ci
npm run dev              # http://localhost:5173 (/api proxied to :8000)
npm run test             # vitest
npm run build            # type-check + bundle
```

Quality gates:

```bash
cd backend && uv run ruff check app tools && uv run mypy && uv run pytest
cd frontend && npm run lint && npm run typecheck && npm run test && npm run build
```

Tooling (`backend/tools/`): `gen_testdata.py` (reproducible test data up to 10 GB), `bench_throughput.py` / `bench_10gb.py` (throughput benchmarks), `reindex.py` (OpenSearch rebuild), `dev_seed.py` (labeled demo seed data), `ci_status.py`.

Brand assets (`frontend/public/`): `favicon.svg` and `brand-mark.svg` are the SVG sources; `favicon.ico`, the PNG favicons, `apple-touch-icon.png`, the PWA icons (`icons/`) and `site.webmanifest` are generated from them via `cd frontend && npm i --no-save sharp && node tools/generate-icons.mjs`. Theme colors live in `frontend/src/styles/main.css` (`--el-color-primary` and `--lm-*` tokens).

Operations scripts (`deploy/scripts/`): `install.sh`, `backup.sh`, `restore.sh`, `doctor.sh`.

CI (GitHub Actions): backend (real-PG service container), frontend, integration (full compose stack + migrations + readiness check + runtime smoke).

Documentation:

| Doc | Contents |
| --- | --- |
| `docs/PRODUCT_SPEC.md` | Product spec and frozen scope |
| `docs/ARCHITECTURE.md` | Architecture and import pipeline |
| `docs/DATA_MODEL.md` | Data model and storage design |
| `docs/API_AI_SPEC.md` | API and AI provider / masking / evidence constraints |
| `docs/SECURITY_DEPLOYMENT.md` | Security baseline and deployment requirements |
| `docs/ACCEPTANCE.md` | Acceptance criteria |
| `docs/OPERATIONS.md` / `docs/USER_GUIDE.md` | Operations manual / user guide |
| `docs/adr/` | Architecture decision records |
| `tasks/IMPLEMENTATION_STATUS.md` | Implementation status and release-gate checklist |

## Where Data Lives

| Store | Contents |
| --- | --- |
| Raw files | Original logs on the host's persistent volume (`LOGMIND_DATA_DIR`, `/var/lib/logmind` in production) — never modified, the evidence of record |
| PostgreSQL | Users, roles, projects, data sources, file metadata, task state and checkpoints, rules, AI results, audit log |
| ClickHouse | Normalized log events (daily partitions) and aggregations — the primary event store |
| OpenSearch | Full-text index, rebuildable from ClickHouse at any time |
| Redis | Celery broker/result backend and short-lived cache — never the sole source of truth |
| Frontend image | Built SPA assets + Nginx as the unified entry |

Ingest checkpoints only advance after the corresponding batch is durably persisted, so interrupted imports resume without duplicates or loss.

## Known Limitations

- V1 is single-node by frozen decision: no Kubernetes, no clustering. Per-IP login rate limiting is in-process and only moves to Redis in multi-instance setups.
- Directory collection watches local directories on the server itself; there is no remote agent.
- Cross-store operations (PostgreSQL + ClickHouse + OpenSearch) have no distributed transaction; consistency comes from idempotent writes plus reconciliation jobs, not ACID.
- A batch that ends mid-stack-trace is indistinguishable from a complete line at EOF; the default flushes at EOF to avoid events hanging forever (explicit continuation primitives exist for known-continuous streams).
- AI masking is heuristic, not perfect. Review the disclosed send scope before enabling cloud providers for sensitive projects; use local Ollama when in doubt.
- Measured throughput (28k events/s, single-process pipeline benchmark) and the 20k lines/s full-chain target are hardware- and dataset-specific — not unconditional guarantees. The 10 GB single-file, 3–5 concurrent-import, search-P95 and collection-latency full-chain benchmarks still require a dedicated hardware run.
- Element Plus is imported globally; the main chunk exceeds 500 kB. On-demand imports are a listed optimization.

## Disclaimer

- Logs routinely contain secrets, credentials, and personal data. You are responsible for what you collect, who can access it, and where it is stored. Do not ingest logs you are not authorized to process.
- Once a cloud AI provider is enabled and a request is consented, the disclosed, masked evidence subset does leave your server for that provider. How the provider stores and uses it is outside this project's control. Evaluate provider trust yourself, or keep AI local.
- AI output is advisory only and may be wrong. Conclusions are separated into facts, hypotheses, and unknowns and must cite verifiable event IDs, but the interpretation is not professional advice. Verify before acting — LogMind never executes remediation on its own.
- Performance figures in this README were measured on specific hardware and datasets; they are not performance guarantees.
- The software is provided "as is", without warranty of any kind. Keep backups of your data; the authors are not liable for data loss or security incidents arising from use of the software. Full terms in GPL-3.0 below.

## Acknowledgements

Built on FastAPI, Celery, SQLAlchemy, Alembic, clickhouse-connect, opensearch-py, Vue, Vite, Element Plus, Playwright, and the ecosystems of PostgreSQL, ClickHouse, OpenSearch, and Redis. All credit belongs to the respective authors; dependencies are distributed under their original licenses.

## License

GPL-3.0, see [LICENSE](LICENSE).
