# Service IA AgroBot — voix + traduction locales

Service **indépendant** (FastAPI, port 7860) qui exécute les modèles de voix
et de traduction **en local**, hors du cloud :

| Rôle | Modèle | Révision (pinée) |
|---|---|---|
| STT (transcription) | `facebook/mms-1b-all` + adapters `fra`/`fon` | `3d33597e…` |
| Traduction fr ↔ fon | `finanfa-tech/nllb-fr-fon-v1` (CTranslate2 int8) | `c152a815…` |
| TTS français | Piper `fr_FR-siwis-medium` (prioritaire), MMS en repli | — |
| TTS fon | `facebook/mms-tts-fon` | `b2ea765a…` |

Les modèles listés sont sous licence **CC-BY-NC-4.0** (usage non commercial —
PoC). Les modèles sont téléchargés au build ; dimensionner la RAM selon les
modèles effectivement chargés.

## Architecture (Option B)

```
producteur ──WhatsApp──> API AgroBot (Render)
                            │  HTTP + X-API-Key
                            ▼
                   tunnel cloudflared  ──>  service-ia (cette machine, :7860)
                                                   │
                                                   ▼  offline (HF_HUB_OFFLINE)
                                            /models (Docker volume)
```

- L'API appelle ce service via `app/services/ia_client.py`
  (retries 502/503/504, disjoncteur 60 s, **repli local HF/Gemini** en cas
  d'échec — le service n'est jamais bloquant).
- Sans `AI_SERVICE_URL`, l'API ignore le service (comportement d'origine).

## Lancement

### Docker (recommandé)

```bash
export SERVICE_IA_CLE=$(python3 -c "import secrets; print(secrets.token_urlsafe(32))")
docker build -t agrobot-service-ia ./service-ia     # ~15 min (télécharge les modèles)
docker run -d --name service-ia -p 7860:7860 \
  -e SERVICE_IA_CLE="$SERVICE_IA_CLE" agrobot-service-ia
```

Depuis la racine `01-agriculture/`, `docker compose up --build` lance
**l'API + le service** ensemble (voir `docker-compose.yml`).

### Tunnel (rendre le service atteignable par Render)

```bash
cloudflared tunnel --url http://localhost:7860
# → https://xxxx-xxxx.trycloudflare.com
```

Côté API (Render + local) :

```bash
AI_SERVICE_URL=https://xxxx-xxxx.trycloudflare.com
AI_SERVICE_KEY=$SERVICE_IA_CLE        # même valeur que SERVICE_IA_CLE
```

### Développement (sans Docker)

```bash
cd service-ia
python -m venv venv && venv/bin/pip install -r requirements.txt
venv/bin/python telecharger_modeles.py        # modèles français/fon, une seule fois
SERVICE_IA_CLE=dev venv/bin/uvicorn main:app --port 7860
```

## Endpoints

Tout sauf `GET /health` exige l'en-tête `X-API-Key`.

| Méthode | Chemin | Corps / params | Réponse |
|---|---|---|---|
| GET | `/health` | `?prechauffer=1` (clé requise) | `{statut, modeles_chargees, …}` |
| POST | `/admin/prechauffer` | — | `{statut, charges, modeles_chargees}` |
| POST | `/voix/entree` | multipart `fichier` + `langue?`, `vers_fr?` | `{texte, langue, langue_source, traduit_vers_fr}` |
| POST | `/texte/traduire` | `{texte, src, tgt}` | `{texte}` |
| POST | `/voix/sortie` | `{texte, langue, src}` | `{audio_base64, mime:"audio/ogg", langue, texte_dit}` |

Langues prises en charge : français et fon. Les langues non prises en charge
retombent sur le français pour la détection. Limites : audio ≤ 2 Mo et ≤ 30 s ;
texte ≤ 4 000 caractères.
Les marqueurs `{produit}/{marche}/{prix}/{date}` doivent passer la traduction
**une occurrence exactement** (sinon `422 traduction invalide`).

```bash
curl -s localhost:7860/health
curl -s -X POST localhost:7860/texte/traduire \
  -H "X-API-Key: $SERVICE_IA_CLE" -H 'Content-Type: application/json' \
  -d '{"texte":"prix du soja","src":"fr","tgt":"fon"}'
curl -s -X POST localhost:7860/voix/sortie \
  -H "X-API-Key: $SERVICE_IA_CLE" -H 'Content-Type: application/json' \
  -d '{"texte":"Olin soja la 450 francs.","langue":"fon","src":"fon"}'
```

## Variables d'environnement

| Var | Défaut | Rôle |
|---|---|---|
| `SERVICE_IA_CLE` | **requis** | Clé API (fail-closed : sans clé, tout est refusé) |
| `AI_MAX_CONCURRENT` | `1` | Appels simultanés (RAM) |
| `AI_ATTENTE_S` | `20` | Attente max d'une place dans la file |
| `REQUETES_PAR_MINUTE` | `60` | Rate-limit par client |
| `CACHE_TTL_S` | `3600` | Cache des réponses |
| `TAILLE_MAX_OCTETS` | `2097152` | Audio d'entrée max |
| `DUREE_MAX_S` | `30` | Durée audio max (ffprobe) |
| `PRECHAUFFER_DEMARRAGE` | `false` | Charge les modèles au démarrage |

## Sécurité & observabilité

- Clé API comparée en temps constant (`securite.py`) ; rate-limit fenêtre
  glissante ; logs JSON **sans contenu** (ni transcription, ni clé).
- Les appels de l'API sont tracés sous les étapes `IA_VOIX_ENTREE`,
  `IA_TRADUIRE`, `IA_VOIX_SORTIE`, `IA_PRECHAUFFAGE` (page `/trace`).
- Bandit `B615` : toutes les révisions Hugging Face sont pinées.

## Évaluation

```bash
SERVICE_IA_CLE=... python scripts/evaluer_service.py --url http://localhost:7860
# optionnel : --audio note.ogg  (sinon aller-retour TTS→STT mesuré)
```

Santé + 4 traductions + 3 synthèses (OGG vérifié) + 1 transcription ;
exit 0 si tout passe.

## Tests

```bash
cd service-ia && ../venv/bin/python -m pytest tests/ -q   # 37 tests, offline
```
