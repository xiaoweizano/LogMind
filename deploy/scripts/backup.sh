#!/usr/bin/env bash
# LogMind 备份脚本：PostgreSQL + 原始文件 + 配置（ClickHouse/OpenSearch 按重建策略）
# 用法：backup.sh [输出目录]   默认 /var/backups/logmind/<date>/
set -euo pipefail

ENV_FILE="${ENV_FILE:-/opt/logmind/.env}"
COMPOSE_DIR="$(cd "$(dirname "$0")/.." && pwd)"
OUT="${1:-/var/backups/logmind/$(date +%Y%m%d-%H%M%S)}"
DATA_VOLUME="logmind_rawdata"

mkdir -p "${OUT}"

echo "== 备份到 ${OUT} =="

# 1. PostgreSQL（控制面唯一事实）
docker compose --env-file "${ENV_FILE}" -f docker-compose.prod.yml \
  exec -T postgres pg_dump -U logmind logmind | gzip > "${OUT}/postgres.sql.gz"

# 2. 原始日志（容器卷 → tar）
docker run --rm -v "${DATA_VOLUME}:/data:ro" -v "${OUT}:/backup" \
  alpine tar czf /backup/raw-files.tar.gz -C /data .
[ -s "${OUT}/raw-files.tar.gz" ] || { echo "原始文件备份为空"; exit 1; }

# 3. 配置（不含 secrets 明文之外的内容；.env 单独安全存放）
cp -a "${ENV_FILE}" "${OUT}/env.backup"
chmod 600 "${OUT}/env.backup"

# 4. 校验
sha256sum "${OUT}"/* > "${OUT}/sha256sums.txt"
echo "== 备份完成 =="
echo "恢复材料：postgres.sql.gz / raw-files.tar.gz / env.backup"
echo "注意：加密密钥（LOGMIND_SECRET_KEY）在 env.backup 中，必须离线安全保存；"
echo "丢失将导致 AI 密钥与 CSRF 签名不可恢复。"
echo "恢复步骤见 docs/OPERATIONS.md §恢复。"
