"""Point d'entrée FastAPI du PoC — AgroBot.

Lancement :
    uvicorn app.main:app --reload
Démo (accueil) : /  → /demo  ·  Docs : /api
"""

import logging
import threading
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.openapi.docs import (
    get_swagger_ui_html,
    get_swagger_ui_oauth2_redirect_html,
)
from fastapi.responses import HTMLResponse, RedirectResponse

from app.config import settings
from app.observability.trace import DemoTraceMiddleware
from app.routes import chat, demo, health, prix, trace, webhook

logger = logging.getLogger("app.main")


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Seed automatique si la base est vide (Render / premier démarrage)."""
    try:
        from sqlalchemy import func, select

        from app.db.models import Base, Commune
        from app.db.session import SessionLocal, engine

        Base.metadata.create_all(bind=engine)
        with SessionLocal() as s:
            nb = s.scalar(select(func.count()).select_from(Commune)) or 0
            if nb == 0:
                from app.db.seed import seed

                compteurs = seed(s)
                logger.info("Seed initial : %s", compteurs)
            else:
                logger.info("Base déjà amorcée (%s communes)", nb)
    except Exception:  # noqa: BLE001 — ne bloque jamais le démarrage
        logger.exception("Seed au démarrage échoué (on continue)")
    if settings.ai_prechauffer and settings.ai_service_url:
        # Chargement des modèles en tâche de fond (jusqu'à ~10 min)
        from app.services import ia_client

        threading.Thread(
            target=ia_client.prechauffer, daemon=True, name="prechauffer-ia"
        ).start()
        logger.info("Préchauffage du service IA demandé (%s)", settings.ai_service_url)
    try:
        yield
    finally:
        from app.observability.http import close_http_client
        from app.services import ia_client

        close_http_client()
        ia_client.fermer_client()


# Ordre + libellés des sections dans /docs
TAGS_META = [
    {
        "name": "demo",
        "description": (
            "🎤 **Démo vocale** — ouvrir `/demo` pour parler comme sur WhatsApp."
        ),
    },
    {
        "name": "simulation",
        "description": (
            "💬 Tester l'assistant sans WhatsApp : texte (`/chat`) "
            "ou note vocale (`/chat/voice`)."
        ),
    },
    {
        "name": "prix",
        "description": "📊 Consultation REST des prix (base datée + source).",
    },
    {
        "name": "whatsapp",
        "description": "📱 Webhooks WhatsApp (Meta Cloud API / Twilio).",
    },
    {
        "name": "sante",
        "description": "🩺 Monitoring — `GET /health`.",
    },
]

_CSS_AGROBOT = """
<style>
  .swagger-ui .topbar { display:none; }
  .swagger-ui .info .title { color:#15803d !important; font-weight:700; }
  .swagger-ui .info .description strong,
  .swagger-ui .info .description em { color:#16a34a; }
  .swagger-ui .btn.primary,
  .swagger-ui .opblock.opblock-post .opblock-summary-method {
    background:#16a34a !important; border-color:#15803d !important;
  }
  .swagger-ui .opblock.opblock-get .opblock-summary-method { background:#0ea5e9 !important; }
  .swagger-ui .opblock-tag { color:#15803d !important; font-weight:600; }
  .swagger-ui section.models { border-color:#bbf7d0; }
  body::before {
    content:"AgroBot  -  demo : /  |  texte : POST /chat  |  prix : GET /prix";
    display:block; background:#15803d; color:#fff; padding:.6rem 1rem;
    font:600 14px system-ui,sans-serif; text-align:center;
    position:sticky; top:0; z-index:9999;
  }
</style>
"""

app = FastAPI(
    title="AgroBot",
    version="0.4.0",
    summary="Assistant agricole Bénin — prix des vivriers, sans prix inventé.",
    lifespan=lifespan,
    telemetry={"tracing": False, "metrics": False, "logs": False},
    description=(
        "## 🌽 Assistant agricole pour producteurs béninois\n\n"
        "| Étape | Détail |\n|---|---|\n"
        "| Entrée | WhatsApp texte/voix — ou démo `/demo` |\n"
        "| Extraction | Mots-clés + Gemini (anti-hallucination) |\n"
        "| Prix | **Base uniquement** — daté, sourcé (`DONNEES_TEST` / `AGROFLUX`) |\n"
        "| Localisation | Haversine → marché le plus proche |\n\n"
        "**Démo rapide** : [ouvrir `/`](/) · "
        'ou POST `/chat` `{"message": "prix soja Bohicon"}`\n\n'
        "---\n"
        "Sources : seed CSV + référentiel [AgroFlux](https://agrofluxdata.com) "
        "(CC BY 4.0)."
    ),
    openapi_tags=TAGS_META,
    docs_url=None,  # remplacé par la version brandée ci-dessous
    redoc_url=None,
    swagger_ui_parameters={
        "deepLinking": True,
        "displayRequestDuration": True,
        "filter": True,
        "docExpansion": "list",
        "tagsSorter": "alpha",
        "operationsSorter": "alpha",
        "persistAuthorization": True,
        "tryItOutEnabled": True,
        "defaultModelsExpandDepth": 1,
    },
)

app.add_middleware(DemoTraceMiddleware)
app.include_router(demo.router)
app.include_router(chat.router)
app.include_router(trace.router)
app.include_router(prix.router)
app.include_router(webhook.router)
app.include_router(health.router)


@app.get("/", include_in_schema=False)
async def racine() -> RedirectResponse:
    """Accueil = démo conversation (expérience producteur)."""
    return RedirectResponse(url="/demo", status_code=307)


@app.get("/api", include_in_schema=False)
async def swagger_ui_branded() -> HTMLResponse:
    """Swagger UI vert AgroBot + bandeau raccourcis (docs de l'API)."""
    brut = get_swagger_ui_html(
        openapi_url=app.openapi_url,
        title=f"{app.title} — Docs",
        oauth2_redirect_url=app.swagger_ui_oauth2_redirect_url,
        swagger_js_url="https://cdn.jsdelivr.net/npm/swagger-ui-dist@5/swagger-ui-bundle.js",
        swagger_css_url="https://cdn.jsdelivr.net/npm/swagger-ui-dist@5/swagger-ui.css",
        swagger_ui_parameters=app.swagger_ui_parameters,
    )
    corps = brut.body
    if isinstance(corps, str):
        corps = corps.encode("utf-8")
    favicon = b'<link rel="icon" href="/favicon.svg" type="image/svg+xml" />'
    corps = corps.replace(
        b"</head>", favicon + _CSS_AGROBOT.encode("utf-8") + b"</head>"
    )
    return HTMLResponse(content=corps)


@app.get("/docs", include_in_schema=False)
async def swagger_docs_redirige() -> RedirectResponse:
    """Ancien /docs → /api (compatibilité)."""
    return RedirectResponse(url="/api", status_code=307)


@app.get("/api/oauth2-redirect", include_in_schema=False)
async def swagger_ui_redirect() -> HTMLResponse:
    return get_swagger_ui_oauth2_redirect_html()
