#!/usr/bin/env bash
# LogMind 安装脚本（Linux，Docker Compose）。可重复执行；不覆盖已有数据。
set -euo pipefail

COMPOSE_DIR="$(cd "$(dirname "$0")/.." && pwd)"
ENV_FILE="${ENV_FILE:-/opt/logmind/.env}"

echo "== LogMind 安装 =="

# 1. 前置检查（SECURITY_DEPLOYMENT.md §4）
command -v docker >/dev/null || { echo "缺少 docker"; exit 1; }
docker compose version >/dev/null 2>&1 || { echo "缺少 docker compose 插件"; exit 1; }
CPU=$(nproc); MEM_KB=$(grep MemTotal /proc/meminfo | awk '{print $2}')
MEM_GB=$((MEM_KB / 1024 / 1024))
echo "CPU: ${CPU} vCPU, 内存: ${MEM_GB} GB（建议 ≥ 8 vCPU / 32GB，非保证值）"
AVAILABLE_MB=$(df -PM /var/lib | tail -1 | awk '{print $4}')
AVAILABLE_GB=$((AVAILABLE_MB / 1024))
echo "磁盘 /var/lib 可用: ${AVAILABLE_GB} GB（请按保留策略评估）"
[ "${AVAILABLE_GB}" -lt 20 ] && { echo "磁盘可用空间不足 20GB，拒绝安装"; exit 1; }

# 2. 生成 .env（已存在则保留）
if [ ! -f "${ENV_FILE}" ]; then
  mkdir -p "$(dirname "${ENV_FILE}")"
  SECRET=$(head -c 32 /dev/urandom | base64)
  PG_PASS=$(head -c 18 /dev/urandom | base64)
  CH_PASS=$(head -c 18 /dev/urandom | base64)
  OS_PASS=$(head -c 18 /dev/urandom | base64)
  cat > "${ENV_FILE}" <<EOF
LOGMIND_APP_ENV=prod
LOGMIND_SECRET_KEY=${SECRET}
LOGMIND_AI_CLOUD_ENABLED=false
POSTGRES_PASSWORD=${PG_PASS}
CLICKHOUSE_PASSWORD=${CH_PASS}
OPENSEARCH_PASSWORD=${OS_PASS}
LOGMIND_VERSION=latest
EOF
  chmod 600 "${ENV_FILE}"
  echo "已生成 ${ENV_FILE}（权限 600）"
else
  echo "使用已有 ${ENV_FILE}"
fi

# 3. 启动 + 迁移 + readiness
cd "${COMPOSE_DIR}"
docker compose --env-file "${ENV_FILE}" -f docker-compose.prod.yml up -d --build
echo "等待服务 healthy..."
for i in $(seq 1 60); do
  if docker compose --env-file "${ENV_FILE}" -f docker-compose.prod.yml ps | grep -q "healthy"; then
    break
  fi
  sleep 5
done
docker compose --env-file "${ENV_FILE}" -f docker-compose.prod.yml exec -T api alembic upgrade head

echo "== 安装完成 =="
echo "下一步：docker compose exec api uv run python -m app.cli bootstrap-admin"
echo "（或：docker compose exec api python -m app.cli bootstrap-admin）"
