#!/usr/bin/env bash
# Sichert DB (Gespräche, Memory, Tokens) und Schlüsseldatei. Ziel: ./backups/<datum>/
set -euo pipefail
dir="$(dirname "$0")/../backups/$(date +%F_%H%M)"
mkdir -p "$dir"
podman compose -f "$(dirname "$0")/../docker-compose.yml" --profile dev exec -T postgres-dev pg_dump -U hermann -Fc hermann > "$dir/hermann.dump"
[ -f "${HERMANN_DATA_DIR:-$HOME/.local/share/hermann}/secret.key" ] && cp "${HERMANN_DATA_DIR:-$HOME/.local/share/hermann}/secret.key" "$dir/"
echo "Backup: $dir"
