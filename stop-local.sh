#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT_DIR"

stop_pid_file() {
  local name="$1"
  local pid_file="$2"
  if [ -f "$pid_file" ]; then
    local pid
    pid="$(cat "$pid_file" 2>/dev/null || true)"
    if [[ "$pid" =~ ^[0-9]+$ ]] && kill -0 "$pid" 2>/dev/null; then
      echo "[Youning] 停止 ${name} (PID ${pid})..."
      pkill -P "$pid" 2>/dev/null || true
      kill "$pid" 2>/dev/null || true
      for _ in $(seq 1 15); do
        if ! kill -0 "$pid" 2>/dev/null; then
          break
        fi
        sleep 0.3
      done
    fi
    rm -f "$pid_file"
  fi
}

stop_pid_file "前端服务" ".run/frontend.pid"
stop_pid_file "Celery 记忆工作进程" ".run/celery.pid"
stop_pid_file "后端服务" ".run/backend.pid"

echo "[Youning] 停止 Docker 依赖容器（数据卷会完整保留在 .local/volumes/）..."
docker compose stop

echo "[Youning] 所有本地服务已安全停止。"
