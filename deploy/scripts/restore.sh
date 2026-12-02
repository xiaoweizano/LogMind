#!/usr/bin/env bash
# LogMind 恢复脚本。用法：restore.sh <备份目录>
# 警告：会覆盖当前数据库与原始文件。执行前停止 api/worker/scheduler。
set -euo pipefail

BACKUP_DIR="${1:?用法: restore.sh <备份目录>}"
ENV_FILE="${ENV_FILE:-/opt/logmind/.env}"
COMPOSE_DIR="$(cd "$(dirname "$0")/.." && pwd)"
DATA_VOLUME="logmind_rawdata"

[ -f "${BACKUP_DIR}/postgres.sql.gz" ] || { echo "缺少 postgres.sql.gz"; exit 1; }
sha256sum -c "${BACKUP_DIR}/sha256sums.txt" || { echo "校验失败"; exit 1; }

echo "== 恢复自 ${BACKUP_DIR} =="
cd "${COMPOSE_DIR}"

# 1. 停应用（保留数据库）
docker compose --env-file "${ENV_FILE}" -f docker-compose.prod.yml \
  stop api worker scheduler

# 2. 恢复 PostgreSQL
docker compose --env-file "${ENV_FILE}" -f docker-compose.prod.yml exec -T postgres \
  psql -U logmind -d postgres -c "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname='logmind' AND pid <> pg_backend_pid();"
docker compose --env-file "${ENV_FILE}" -f docker-compose.prod.yml exec -T postgres \
  psql -U logmind -d logmind < <(gunzip -c "${BACKUP_DIR}/postgres.sql.gz") > /dev/null

# 3. 恢复原始文件
docker run --rm -v "${DATA_VOLUME}:/data" -v "${BACKUP_DIR}:/backup:ro" \
  alpine sh -c "rm -rf /data/* && tar xzf /backup/raw-files.tar.gz -C /data"

# 4. 重启
docker compose --env-file "${ENV_FILE}" -f docker-compose.prod.yml start api worker scheduler
sleep 10
curl -sf http://localhost:8000/api/v1/health >/dev/null && echo "readiness OK" || {
  echo "readiness 未通过，请检查 docker compose logs api"; exit 1;
}
echo "== 恢复完成 =="
echo "提示：OpenSearch 索引可从 ClickHouse 重建："
echo "  docker compose exec api python tools/reindex.py --project <uuid> --from <date> --to <date>"
