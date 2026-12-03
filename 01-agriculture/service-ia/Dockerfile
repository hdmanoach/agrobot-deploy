# Service IA AgroBot — voix + traduction locales (port 7860)
# Build : docker build -t agrobot-service-ia ./service-ia
# Les modèles (~9 Go) sont téléchargés AU BUILD ; l'exécution est offline.

FROM python:3.11-slim

ENV PYTHONUNBUFFERED=1 \
    HF_HOME=/models \
    OMP_NUM_THREADS=1 \
    MKL_NUM_THREADS=1

# ffmpeg : décodage entrée (ogg/opus WhatsApp) + encodage sortie OGG
RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Dépendances : torch CPU d'abord (wheels ~200 Mo, pas de CUDA)
COPY requirements.txt .
RUN pip install --no-cache-dir torch --index-url https://download.pytorch.org/whl/cpu \
    && pip install --no-cache-dir -r requirements.txt

# Couche modèles isolée : elle ne dépend QUE de ces 2 fichiers, jamais du
# reste du code — un changement applicatif ne re-télécharge plus les ~9 Go.
COPY config.py telecharger_modeles.py ./
RUN python telecharger_modeles.py

# TTS Piper fr_FR (~63 Mo) : couche dédiée, invalidée seule
COPY config.py telecharger_piper.py ./
RUN python telecharger_piper.py

# Offline à l'exécution : tout est dans /models
ENV TRANSFORMERS_OFFLINE=1 \
    HF_HUB_OFFLINE=1

# Utilisateur + propriété des modèles ICI (couche modèles = faite une fois,
# puis cachée) : les rebuilds de code ne refont plus chown -R sur ~9 Go.
RUN useradd -m -u 1000 agrobot \
    && chown -R agrobot:agrobot /models

# Code applicatif (rebuilds rapides ci-dessous)
COPY . .
RUN chown -R agrobot:agrobot /app
USER agrobot

EXPOSE 7860

# 1 worker obligatoire : la sémaphore de concurrence est par processus
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "7860", "--workers", "1"]
