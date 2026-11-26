#!/usr/bin/env bash
# Cron horaire : seed si base vide + sync AgroFlux (référentiel + prix si clé).
# Crontab (chaque heure) :
#   0 * * * * /chemin/vers/samedis_ia_groupe_5/01-agriculture/scripts/cron_sync_agroflux.sh >> /tmp/agroflux_cron.log 2>&1
set -euo pipefail

DIR="$(cd "$(dirname "$0")/.." && pwd)"
cd "$DIR"

PY="$DIR/.venv/bin/python"
LOG_PREFIX="[agroflux-cron $(date -Iseconds)]"

echo "$LOG_PREFIX démarrage"

# 1. Seed CSV si la base n'a aucun produit (premier run / Supabase vierge)
"$PY" - <<'PY'
from sqlalchemy import func, select
from app.db.models import Produit
from app.db.seed import seed
from app.db.session import SessionLocal

with SessionLocal() as s:
    n = s.scalar(select(func.count(Produit.id))) or 0
    if n == 0:
        print("base vide → seed CSV")
        print(seed(s))
    else:
        print(f"seed déjà en place ({n} produits)")
PY

# 2. Sync AgroFlux : référentiel (scraping) + prix (si AGROFLUX_API_KEY)
"$PY" -m app.services.agroflux

echo "$LOG_PREFIX terminé"
