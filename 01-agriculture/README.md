# Session 01 · Agriculture · Assistant agricole WhatsApp (Bénin)

## Le cas d'usage en une phrase

Pour des producteurs au Bénin qui cherchent le meilleur prix de leurs vivriers
(soja, riz, piment, maïs), notre solution répond **sur WhatsApp** (texte ou
note vocale) au prix du jour par commune, ce qui leur permet de **négocier
mieux sans se déplacer**.

## Le problème de départ

Les prix des marchés varient d'un jour à l'autre et d'une commune à l'autre.
Sans comparatif fiable et à jour, le producteur vend trop vite ou trop cher,
et perd du revenu.

## Ce que fait la solution

1. **API REST** — `GET /prix?produit=soja&commune=Bohicon` : comparatif date + source.
2. **Démo WhatsApp-like** — `GET /demo` : chat texte/voix, sélecteur
   FR/fon, GPS, historique des prix et 5 marchés les plus proches après partage
   de position.
3. **Canaux** — webhook Meta WhatsApp Cloud API (texte + audio) + repli Twilio sandbox.
4. **Orchestrateur multilingue** — STT → extraction → prix en base → TTS, chaque maillon dégrade proprement.

L'adaptateur français se trouve dans `app/i18n/fr.py` (messages, reconnaissance
locale, rendu des comparatifs et phrasage vocal). L'extraction, la consultation
des prix et les règles métier restent partagées entre les langues.

**Règle absolue : aucune donnée de prix n'est inventée.** Tous les prix viennent
de la base, avec leur date et leur source (`DONNEES_TEST` ou `AGROFLUX`). Une
recherche de prix exige un produit et une commune identifiés dans la demande :
si l'un manque, AgroBot le demande et conserve le contexte uniquement pour cette
réponse de précision. La GPS sert à calculer la proximité, pas à choisir
silencieusement une commune. Le LLM ne complète pas les champs absents.
Pour plusieurs produits reconnus, AgroBot demande séparément la commune de
chacun, puis regroupe les comparatifs trouvés dans une réponse texte et vocale.
Si une commune est explicitement donnée avec la liste de produits, elle
s'applique à chacun. Si une commune différente est écrite après chaque
produit, les paires sont associées dans l'ordre du message.

## Lancer le projet

```bash
cd 01-agriculture
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

cp .env.example .env   # renseigner les clés (voir ci-dessous)

# Importer les données de test
python -m app.db.seed

# Lancer l'API
uvicorn app.main:app --reload

# Démo navigateur
# → http://127.0.0.1:8000/demo

# Tests
python -m pytest -v
```

### Variables d'environnement (.env)

| Variable | Rôle | Requis pour |
|---|---|---|
| `WHATSAPP_TOKEN`, `WHATSAPP_PHONE_NUMBER_ID` | Meta Cloud API (prioritaire) | Envoi réel WhatsApp |
| `WHATSAPP_VERIFY_TOKEN`, `WHATSAPP_APP_SECRET` | Vérification webhook Meta | Recette |
| `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN` | Sandbox Twilio (repli) | Canal de secours |
| `GEMINI_API_KEY` | Phrases complexes + langue | Mode `auto`/`llm` |
| `HF_TOKEN` | STT, détection de langue, TTS (Inference API) | Notes vocales en français ou fon |
| `EXTRACTION_MODE` | `auto` (déf.) \| `mots-cles` \| `llm` | Choix du mode |
| `AGROFLUX_API_KEY` | Clé gratuite AgroFlux (`/api/access`) | Import des prix réels |
| `AGROFLUX_BASE_URL` | `https://agrofluxdata.com` (défaut) | Scraping / API |
| `DATABASE_URL` | SQLite local ou Supabase pooler (port 6543) | Persistance |
| `TRACE_TOKEN` | Secret HTTP Basic (utilisateur `trace`) | Page de traces `/trace` |
| `TRACE_RETENTION_DAYS` | Durée de conservation (7 par défaut) | Traces |
| `TRACE_LOG_CONTENT` | `false` par défaut; texte tronqué à 80 caractères si activé | Confidentialité |
| `GEMINI_RPM_MAX` | Seuil d'alerte par minute (15 par défaut; 0 désactive) | Quotas observés |
| `HF_REQ_JOUR_MAX` | Seuil d'alerte par jour (1000 par défaut; 0 désactive) | Quotas observés |

Sans clé, tout fonctionne en dégradation douce : mots-clés français, texte
seulement, canal console (réponses dans les logs).

## Données qui quittent l'application

- **Hugging Face Inference API** : les notes vocales sont envoyées à Whisper
  (ASR); le texte non reconnu localement comme français ou fon peut être envoyé
  au classifieur de langue; le texte de réponse est envoyé à MMS-TTS pour
  générer l'audio en fon. Toute langue non prise en charge retombe sur le
  français. Les étapes inutiles sont
  tracées comme ignorées.
- **Google Gemini** : reçoit l'audio uniquement si la transcription Hugging Face
  échoue. Il n'est pas utilisé pour compléter un produit ou une commune absent
  d'une demande de prix.
- **AgroFlux** : la synchronisation explicite récupère le référentiel public et,
  si une clé est configurée, les derniers prix. Aucun contenu de conversation
  n'est transmis; les messages de chat consultent les données déjà en base.
- **Meta WhatsApp et Twilio** : inactifs dans la démo `/demo`. Si un webhook est
  configuré ultérieurement, les services reçoivent les messages et médias
  nécessaires à la livraison/réponse.

Les traces n'enregistrent jamais les octets audio, clés, jetons ou URL complètes.
Le contenu texte est désactivé par défaut (`TRACE_LOG_CONTENT=false`); lorsqu'il
est activé, il est tronqué et les secrets, numéros et URL sont masqués.
`/demo?debug=1` affiche la chronologie technique; `/trace` requiert
`TRACE_TOKEN` via HTTP Basic (utilisateur `trace`).

### Exemple de requête REST

```bash
curl "http://127.0.0.1:8000/prix?produit=soja&commune=Bohicon"
curl "http://127.0.0.1:8000/prix?produit=riz&lat=6.63&lon=2.08"
```

## Déploiement Render

Fichiers : `render.yaml`, `scripts/start_render.sh`.
HTTPS automatique (micro + GPS navigateur OK) ; disque éphémérique → seed auto au boot.

```bash
# Depuis GitHub : New Web Service → root = 01-agriculture
# Build : pip install -r requirements.txt
# Start : uvicorn app.main:app --host 0.0.0.0 --port $PORT
```

## Brancher WhatsApp — Meta Cloud API

1. **Console Meta for Developers** → app *Business* → module *WhatsApp* → token + *phone number ID*.
2. **.env** : `WHATSAPP_TOKEN`, `WHATSAPP_PHONE_NUMBER_ID`, `WHATSAPP_VERIFY_TOKEN`, `WHATSAPP_APP_SECRET`, `WEBHOOK_BASE_URL`.
3. **ngrok** : `ngrok http 8000` puis `WEBHOOK_BASE_URL=https://...ngrok-free.app`.
4. **Meta → WhatsApp → Configuration** → webhook `https://NGROK/webhook/whatsapp`, jeton = `poc-verify`, s'abonner à `messages`.
5. **Tester** : *Try it* → texte, localisation ou note vocale.

Signatures Meta `X-Hub-Signature-256` et Twilio `X-Twilio-Signature` → **403** si invalide (testé).

## Source réelle : AgroFlux Bénin

Connecteur `app/services/agroflux.py` (licence CC BY 4.0, attribution
*AgroFlux Bénin - MAEP*).

```bash
# 1. Référentiel public sans clé : 10 produits + 229 marchés → data/
python -m app.services.agroflux

# 2. Avec AGROFLUX_API_KEY (gratuite sur /api/access) :
#    import en plus des derniers prix → source AGROFLUX
```

Règles : prix uniquement en base avec date + source ; produit/marché inconnu
du référentiel local → ignoré (jamais de création fantôme) ; re-run idempotent.
`python -m app.db.seed` ne dépend pas d'AgroFlux (CSV `DONNEES_TEST` seul).

## Base de données — migrations Alembic + Supabase

Schéma versionné dans `alembic/versions/` (4 tables : `produits`, `communes`,
`marches`, `releves_prix`).

```bash
.venv/bin/alembic current
.venv/bin/alembic upgrade head   # base vierge (Supabase pooler port 6543)
.venv/bin/python -m app.db.seed
```

> Supabase : utiliser l'**URL du pooler** (port **6543**), pas le port 5432.

Sur Render, saisir cette URL dans `DATABASE_URL` (Environment) : le
`render.yaml` déclare volontairement cette variable comme secrète (`sync: false`).
Le `.env` local n'est pas transmis à Render.

## Structure

```
app/                # code de la solution (contrôlé par Quality Guard)
  channels/         # base + meta (texte/audio) + twilio + console
  i18n/fr.py        # adaptateur français : messages et rendu des réponses
  i18n/messages.py  # catalogue commun, repli sur le français
  routes/           # prix, health, webhook, chat, demo
  services/         # prix, geoloc, comparatif, extraction, llm,
                    # traduction_voix, orchestrateur, agroflux
  db/               # models, session, seed
  static/demo.html  # démo WhatsApp-like
tests/              # tests pytest (contrôlés)
data/               # CSV de test (DONNEES_TEST) + référentiel AgroFlux
alembic/            # migrations
scripts/            # cron_sync_agroflux.sh, start_render.sh
prompts/            # réservé
docs/               # présentation, captures (non contrôlés)
```

**Enveloppe multilingue (orchestrateur) :**
audio → STT → vers FR → extraction → prix (base) → comparatif →
vers locale → TTS → envoi. Chaque maillon dégrade proprement (repli texte FR).

## Démo

[Lien vers la vidéo ou les captures, et la présentation de la plénière du 28 novembre 2026]

Dans la démo, la langue de réponse vocale suit la langue détectée (français ou
fon). Le bouton **Passer en français / Passer en fon** choisit explicitement la
langue des réponses suivantes et sert aussi d'indice pour transcrire les
prochaines notes vocales. Sans choix manuel, la détection reste automatique ;
une langue non prise en charge retombe sur le français. Le texte des réponses
reste en français.
