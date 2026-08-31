#!/bin/bash
# 一键启动开发环境（orchestration + frontend）。
#
# 用法:
#   scripts/start_dev.sh            # 启动全部
#   scripts/start_dev.sh backend    # 只起后端
#   scripts/start_dev.sh frontend   # 只起前端
#
# orchestration API @ http://localhost:8002
# Next.js     dev  @ http://localhost:3000

set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

TARGET="${1:-all}"

start_backend() {
    echo "[start_dev] Starting orchestration API (:8002)..."
    uv run uvicorn orchestration.api.main:app --reload --host 0.0.0.0 --port 8002 &
    echo "[start_dev] orchestration PID=$!"
}

start_frontend() {
    echo "[start_dev] Starting frontend (next dev :3000)..."
    (cd frontend && npm run dev) &
    echo "[start_dev] frontend PID=$!"
}

case "$TARGET" in
    backend)
        start_backend
        wait
        ;;
    frontend)
        start_frontend
        wait
        ;;
    all)
        start_backend
        start_frontend
        echo ""
        echo "========================================"
        echo "  orchestration API: http://localhost:8002"
        echo "  Next.js dev:       http://localhost:3000"
        echo "  API docs:          http://localhost:8002/docs"
        echo "========================================"
        echo ""
        echo "按 Ctrl+C 停止全部服务"
        wait
        ;;
    *)
        echo "用法: $0 [all|backend|frontend]"
        exit 1
        ;;
esac
