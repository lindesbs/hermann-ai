#!/usr/bin/env bash
# Startet das Entwicklungssystem: PostgreSQL + Redis (Podman/Docker), Migrationen, Backend (Auto-Reload),
# Worker und Frontend (Vite). Ctrl+C beendet Backend, Worker und Frontend; die Container laufen weiter
# (stoppen: podman compose --profile dev stop).
set -euo pipefail
cd "$(dirname "$0")"
compose=$(command -v podman >/dev/null && echo "podman compose" || echo "docker compose")

curl -sf http://127.0.0.1:11434/api/tags >/dev/null || echo "WARNUNG: Ollama nicht erreichbar (ollama serve)."
$compose --profile dev up -d postgres-dev redis-dev
for i in $(seq 60); do
  $compose --profile dev exec -T postgres-dev pg_isready -U hermann >/dev/null 2>&1 && break
  [ "$i" = 60 ] && { echo "PostgreSQL startet nicht – $compose --profile dev logs postgres-dev"; exit 1; }
  sleep 1
done

unset VIRTUAL_ENV; export PYTHONUNBUFFERED=1
(cd backend && uv sync -q && uv run alembic upgrade head)
(cd frontend && pnpm install --silent)

trap 'kill 0' EXIT
(cd backend && uv run uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload 2>&1 | sed -u 's/^/[backend] /') &
(cd backend && uv run hermann-worker 2>&1 | sed -u 's/^/[worker]  /') &
(cd frontend && pnpm dev 2>&1 | sed -u 's/^/[frontend] /') &
echo "Hermann: http://127.0.0.1:5173  (Token: cd backend && uv run hermann token create mein-pc)"
wait
