#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")"

if [ ! -f .env ]; then
  cp .env.example .env
  echo "[Preet] Created .env from .env.example"
fi

if [ ! -d .venv ]; then
  if command -v uv >/dev/null 2>&1; then
    uv venv .venv
    uv pip install --python .venv/bin/python -e ".[dev]"
  else
    python3 -m venv .venv
    .venv/bin/pip install --upgrade pip
    .venv/bin/pip install -e ".[dev]"
  fi
fi

mkdir -p data/briefings
echo "[Preet] Starting server on http://${APP_HOST:-0.0.0.0}:${APP_PORT:-8000} ..."
exec .venv/bin/preet-server
