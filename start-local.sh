#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT_DIR"

if [ ! -f ".env" ]; then
  echo "[Youning] 缺少 .env 文件，请先执行：cp .env.example .env 并填写配置。" >&2
  exit 1
fi

set -a
# shellcheck disable=SC1091
source ".env"
set +a

BACKEND_HOST="${BACKEND_HOST:-127.0.0.1}"
BACKEND_PORT="${BACKEND_PORT:-5050}"
FRONTEND_PORT="${FRONTEND_PORT:-5175}"
NEO4J_ENABLED="${NEO4J_ENABLED:-false}"
NEO4J_HTTP_PORT="${NEO4J_HTTP_PORT:-7475}"

mkdir -p .run/logs

if [[ "${NEO4J_ENABLED,,}" =~ ^(1|true|yes|on)$ ]]; then
  echo "[Youning] 1/6 启动 PostgreSQL(pgvector)、Redis 与 Neo4j 容器..."
  docker compose up -d
else
  echo "[Youning] 1/6 启动 PostgreSQL(pgvector) 与 Redis 容器（Neo4j 已关闭）..."
  docker compose up -d postgres redis
fi

echo "[Youning] 等待 PostgreSQL 就绪..."
for _ in $(seq 1 30); do
  if docker exec youning-postgres pg_isready -U "${DB_USERNAME:-youning}" -d "${DB_DATABASE:-youning}" >/dev/null 2>&1; then
    break
  fi
  sleep 1
done

echo "[Youning] 2/6 应用数据库迁移并初始化 Youning 角色与策略卡..."
(
  cd "$ROOT_DIR/backend"
  "$ROOT_DIR/.venv/bin/flask" --app app db upgrade
  "$ROOT_DIR/.venv/bin/flask" --app app seed-personas
  "$ROOT_DIR/.venv/bin/flask" --app app seed-knowledge-cards
)

is_running() {
  local pid_file="$1"
  if [ -f "$pid_file" ]; then
    local pid
    pid="$(cat "$pid_file" 2>/dev/null || true)"
    if [[ "$pid" =~ ^[0-9]+$ ]] && kill -0 "$pid" 2>/dev/null; then
      return 0
    fi
    rm -f "$pid_file"
  fi
  return 1
}

if is_running ".run/backend.pid"; then
  echo "[Youning] 3/6 后端服务已在运行 (PID $(cat .run/backend.pid))，跳过启动。"
else
  echo "[Youning] 3/6 启动 Flask 后端 API (Gunicorn gthread -> ${BACKEND_HOST}:${BACKEND_PORT})..."
  (
    cd "$ROOT_DIR/backend"
    "$ROOT_DIR/.venv/bin/gunicorn" \
      --daemon \
      --pid "$ROOT_DIR/.run/backend.pid" \
      --bind "${BACKEND_HOST}:${BACKEND_PORT}" \
      --worker-class gthread \
      --workers 2 \
      --threads 4 \
      --timeout 120 \
      --access-logfile "$ROOT_DIR/.run/logs/backend-access.log" \
      --error-logfile "$ROOT_DIR/.run/logs/backend-error.log" \
      "app:app"
  )
fi

if is_running ".run/celery.pid"; then
  echo "[Youning] 4/6 Celery 记忆工作进程已在运行 (PID $(cat .run/celery.pid))，跳过启动。"
else
  echo "[Youning] 4/6 启动 Celery 异步记忆工作进程 (threads x2)..."
  (
    cd "$ROOT_DIR/backend"
    setsid "$ROOT_DIR/.venv/bin/celery" -A app.celery worker \
      --loglevel=info \
      --pool=threads \
      --concurrency=2 \
      </dev/null >"$ROOT_DIR/.run/logs/celery.log" 2>&1 &
    echo $! > "$ROOT_DIR/.run/celery.pid"
  )
fi

if is_running ".run/frontend.pid"; then
  echo "[Youning] 5/6 前端服务已在运行 (PID $(cat .run/frontend.pid))，跳过启动。"
else
  echo "[Youning] 5/6 启动 React 前端开发服务 (Vite -> 127.0.0.1:${FRONTEND_PORT})..."
  (
    cd "$ROOT_DIR/frontend"
    VITE_API_TARGET="http://${BACKEND_HOST}:${BACKEND_PORT}" \
    FRONTEND_PORT="${FRONTEND_PORT}" \
    setsid "$ROOT_DIR/frontend/node_modules/.bin/vite" --host 127.0.0.1 --port "${FRONTEND_PORT}" \
      </dev/null >"$ROOT_DIR/.run/logs/frontend.log" 2>&1 &
    echo $! > "$ROOT_DIR/.run/frontend.pid"
  )
fi

echo "[Youning] 6/6 检查服务健康状态..."
for _ in $(seq 1 20); do
  if curl -fsS "http://${BACKEND_HOST}:${BACKEND_PORT}/api/v1/health" >/dev/null 2>&1; then
    break
  fi
  sleep 0.5
done

echo ""
echo "============================================================"
echo "  Youning 已就绪！"
echo "  前端访问地址: http://127.0.0.1:${FRONTEND_PORT}"
echo "  后端健康检查: http://${BACKEND_HOST}:${BACKEND_PORT}/api/v1/health"
if [[ "${NEO4J_ENABLED,,}" =~ ^(1|true|yes|on)$ ]]; then
  echo "  Neo4j 浏览器: http://127.0.0.1:${NEO4J_HTTP_PORT}"
fi
echo "  Celery 日志:  ${ROOT_DIR}/.run/logs/celery.log"
echo "  日志文件目录: ${ROOT_DIR}/.run/logs/"
echo "============================================================"
