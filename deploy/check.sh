#!/usr/bin/env bash
set -Eeuo pipefail
cd "$(dirname "$0")/.."
echo "== Compose 状态 =="
docker compose ps
echo "== 最近日志 =="
docker compose logs --tail=100
