#!/usr/bin/env bash
# Démarrage Render (aussi utilisable en local).
set -euo pipefail

PORT="${PORT:-8000}"
HOST="${HOST:-0.0.0.0}"

echo "AgroBot → http://${HOST}:${PORT}/  (démo)  ·  /api (docs)"

# SQLite éphémérique : seed si vide (fait aussi via lifespan, double sécurité)
if [ -n "${DATABASE_URL:-}" ] && [[ "${DATABASE_URL}" == sqlite* ]]; then
  python -m app.db.seed || true
fi

exec uvicorn app.main:app --host "${HOST}" --port "${PORT}" --workers 1
