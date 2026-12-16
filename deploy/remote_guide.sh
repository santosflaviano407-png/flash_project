#!/usr/bin/env bash
set -euo pipefail

# Exemplo de subida do backend FLASH atrás de proxy reverso HTTPS (ex.: Nginx / Caddy)
# Nunca exponha HTTP puro diretamente na internet em produção.
export FLASH_ENV="${FLASH_ENV:-production}"
export FLASH_HOST="${FLASH_HOST:-127.0.0.1}"
export FLASH_PORT="${FLASH_PORT:-8000}"

cd "$(dirname "$0")/.."
exec uvicorn api.server:app --host "$FLASH_HOST" --port "$FLASH_PORT" --workers 2
