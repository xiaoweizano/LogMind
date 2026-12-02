#!/usr/bin/env bash
# LogMind 诊断命令（doctor 前身，SECURITY_DEPLOYMENT.md §7）
set -euo pipefail
ENV_FILE="${ENV_FILE:-/opt/logmind/.env}"
COMPOSE_DIR="$(cd "$(dirname "$0")/.." && pwd)"

echo "== 服务状态 =="
docker compose --env-file "${ENV_FILE}" -f docker-compose.prod.yml ps

echo "== 依赖可达性 =="
docker compose --env-file "${ENV_FILE}" -f docker-compose.prod.yml exec -T api \
  python -m app.cli check || echo "存在不可达依赖（见上方输出）"

echo "== readiness =="
curl -s -o /dev/null -w "HTTP %{http_code}\n" http://localhost:8000/api/v1/health || true

echo "== 队列积压（queued 任务数） =="
docker compose --env-file "${ENV_FILE}" -f docker-compose.prod.yml exec -T postgres \
  psql -U logmind -d logmind -t -c "SELECT count(*) FROM ingestion_tasks WHERE status='queued';"

echo "== 磁盘水位 =="
docker compose --env-file "${ENV_FILE}" -f docker-compose.prod.yml exec -T postgres \
  df -h /var/lib/postgresql/data 2>/dev/null || true
docker compose --env-file "${ENV_FILE}" -f docker-compose.prod.yml exec -T clickhouse \
  df -h /var/lib/clickhouse 2>/dev/null || true
