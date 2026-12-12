# AgroBot — analyse du projet et base de pitch

**Objet :** synthèse du fonctionnement, des atouts, des limites et de la latence
du PoC AgroBot, avec un prompt réutilisable pour préparer une présentation.

## 1. Synthèse

AgroBot est un assistant agricole destiné aux producteurs de vivriers au Bénin.
Il permet de demander, par texte ou par note vocale, les prix enregistrés pour
un produit et un marché/une commune, puis d’obtenir un comparatif daté et sourcé.
La démo reproduit une conversation WhatsApp ; l’application inclut aussi des
routes pour les webhooks WhatsApp Meta et Twilio.

La valeur du projet est dans l’accès simple à une information de marché locale,
la recherche géographique et la réponse vocale. L’IA sert surtout à comprendre
et traiter la langue : **elle ne calcule ni ne génère les prix**. Ceux-ci viennent
de la base, et une donnée absente doit produire une réponse honnête plutôt qu’un
chiffre inventé.

**Niveau de maturité à annoncer :** prototype fonctionnel démontrable, pas
encore un service de prix en production validé sur le terrain. Le dépôt contient
des relevés de démonstration ; la collecte et l’actualisation de prix réels
dépendent d’une synchronisation AgroFlux configurée et de sa clé API.

## 2. Fonctionnement de bout en bout

### Demande par texte

1. Le producteur écrit une demande (par exemple « prix du soja à Bohicon »).
2. L’orchestrateur détecte la langue et extrait le produit et le lieu d’abord
   par correspondance avec les produits et communes connus en base.
3. Si le produit ou la commune manque, l’assistant pose une question et garde
   temporairement l’autre champ pour compléter cette demande. Une nouvelle
   demande de prix doit préciser à nouveau sa commune ; le GPS ne la choisit pas
   à sa place.
4. Le service prix consulte les relevés en base pour la commune demandée et
   retourne uniquement les données disponibles.
5. Le comparatif présente le prix, l’unité, le marché, la date et la source ;
   il signale les relevés de plus de sept jours.
6. La réponse est écrite en français. Une réponse vocale est ajoutée si le
   service vocal et le canal le permettent.

### Demande vocale

Le parcours ajoute la transcription (STT), la détection/traduction de langue,
puis la synthèse vocale (TTS). Le service IA séparé peut exécuter STT, traduction
et TTS localement. Sans ce service, l’application tente des services externes
(Hugging Face et, pour certains replis, Gemini). Si l’audio ou la traduction
n’est pas disponible, le texte reste le repli privilégié.

### Architecture utile à expliquer

- **API FastAPI** : démo web, chat, prix, santé et webhooks (`app/routes/`).
- **Orchestrateur métier** : langue, extraction, recherche, comparatif et envoi
  (`app/services/orchestrateur.py`).
- **Données** : SQLite en local, PostgreSQL/Supabase configurable ; seed de
  démonstration et connecteur AgroFlux.
- **Voix** : service IA optionnel indépendant, protégé par clé, avec modèles
  locaux, cache TTL et limitation de concurrence.
- **Observabilité** : trace des étapes, durée, service appelé, erreurs et
  tentatives ; le contenu texte est désactivé dans les traces par défaut.

## 3. Atouts à mettre en avant

1. **Réponse utile et contextualisée** : produit, marché/commune, prix et
   position peuvent être combinés ; la démo sait aussi chercher les marchés
   proches d’une position GPS.
2. **Confiance sur les chiffres** : prix issus de la base seulement, date et
   source visibles, aucune valeur fabriquée par le modèle.
3. **Accessibilité** : parcours conversationnel inspiré de WhatsApp, texte et
   voix en français et fon ; les autres langues retombent sur le français.
4. **IA au bon endroit** : les champs produit et commune sont reconnus à partir
   des éléments connus en base ; Gemini ne choisit pas de valeur manquante et ne
   décide jamais du prix.
5. **Architecture résiliente** : le service IA local est optionnel ; des replis
   sont prévus et les fonctions métier principales restent séparées.
6. **Traçabilité et tests** : étapes et latences peuvent être inspectées ; les
   deux suites automatisées passent actuellement (voir § 7).
7. **Possibilité d’évolution** : le connecteur AgroFlux sait importer un
   référentiel et des prix lorsque l’accès est configuré.

## 4. Latence : ce que l’on sait et ce qui reste à mesurer

### Sources plausibles de latence

| Parcours / étape | Cause possible | Conséquence |
|---|---|---|
| Premier appel vocal | Les modèles peuvent être chargés à la demande ou préchauffés en arrière-plan selon la configuration. Leur taille et leur consommation mémoire doivent être mesurées pour l’image actuelle. | Première réponse plus lente que les suivantes, pression mémoire au démarrage. |
| Voix en langue locale | STT, traduction vers le français, éventuelle traduction de sortie et TTS sont des étapes successives. | Le temps total peut cumuler plusieurs calculs et appels réseau. |
| Service IA distant | En déploiement Render, le service local peut être joint via un tunnel cloudflared ; sinon il y a repli vers des API externes. | Réseau, indisponibilité du tunnel, quotas ou démarrage à froid peuvent rallonger le parcours. |
| Concurrence | Le service IA limite par défaut les calculs lourds à un seul appel simultané et attend jusqu’à 20 secondes une place. | Protection contre la saturation mémoire, mais attente ou réponse 503 sous charge. |
| Reprises et replis | Le client service IA a des retries et un disjoncteur ; les replis externes peuvent ajouter d’autres appels. | Une panne peut rendre la réponse plus lente avant le repli. |
| Traces | Chaque événement est aussi persisté de façon synchrone en base. | Coût additionnel possible sur les demandes comportant beaucoup d’étapes ; à mesurer avant optimisation. |

### Optimisations déjà présentes dans le code

- Chargement paresseux et préchauffage optionnel des modèles.
- Cache disque TTL d’une heure pour les réponses du service IA.
- Piper utilisé en priorité pour la synthèse française ; le commentaire de
  configuration annonce environ 0,5 s pour Piper contre environ 9 s pour MMS
  français. Le commentaire de `docker-compose.yml` rapporte aussi une baisse
  indicative du TTS fon d’environ 14 à 5 s après réglage des threads CPU.
- Réglage des threads CPU, appels concurrents bornés, délais, retries et
  disjoncteur.
- Extraction déterministe avant appel LLM ; les demandes simples peuvent éviter
  Gemini.

**Prudence sur les chiffres :** les durées ci-dessus proviennent de commentaires
de configuration et ne constituent pas un benchmark reproductible du parcours
complet. Les fichiers de rapports JUnit ne mesurent pas la latence d’inférence.
Le script `scripts/evaluer_service.py` mesure les durées de ses appels, mais
aucun résultat de campagne réelle n’est livré avec ce dépôt.

### Mesure recommandée avant une affirmation de performance

Faire plusieurs séries sur la même machine et le même réseau, en séparant :

- texte simple, texte nécessitant Gemini, audio français et audio fon ;
- premier appel à froid, puis appels à chaud et appels servis par cache ;
- latence totale et durées par étape via `/trace` ;
- médiane et p95, taux d’échec/repli, taille des fichiers audio et concurrence.

Noter la date, la configuration, le mode local/externe et l’état du tunnel.
Ne pas transformer un temps d’un modèle isolé en promesse de temps de réponse
utilisateur.

## 5. Limites et risques à présenter honnêtement

- **Prix de démonstration et fraîcheur :** le seed contient 12 relevés `DONNEES_TEST`
  pour quatre produits ; dans les CSV livrés, le plus récent date du
  **18 novembre 2026**. Au **4 décembre 2026**, il dépasse déjà le seuil
  d’avertissement de sept jours. Le référentiel AgroFlux local contient
  10 produits et 229 marchés, mais ce référentiel seul n’est pas un flux de prix.
- **Actualisation non garantie :** le script de synchronisation existe et peut
  être planifié, mais la configuration Render fournie ne déclare pas de tâche
  cron. Ne pas dire « prix en temps réel » ni « mis à jour chaque heure » sans
  vérifier une clé AgroFlux, une exécution planifiée et les dates réellement
  importées.
- **Pas de prévision de prix :** le bouton « Prévisions de vente » de la démo
  affiche un graphique de relevés historiques. Il n’entraîne pas de modèle de
  prévision et ne projette pas un prix futur.
- **Multilingue partiel :** l’analyse et la voix visent français et fon ;
  toute autre langue est ramenée au français. Les messages fixes côté serveur
  retombent également sur le français. Ne pas promettre une interface
  intégralement traduite.
- **Voix dépendante des ressources :** les modèles locaux sont lourds, en
  particulier en RAM, et la configuration de concurrence est volontairement
  basse. L’option IA locale est utile pour la maîtrise et le fonctionnement
  hors API externe, mais demande une machine et une exploitation adaptées.
- **Déploiement dépendant de services :** WhatsApp, AgroFlux, Gemini, Hugging
  Face, base distante et tunnel ne sont opérationnels que si les secrets et la
  configuration correspondants sont renseignés. Le code d’intégration présent
  ne prouve pas qu’un numéro WhatsApp ou un service public est actuellement
  connecté.
- **Données géographiques :** les coordonnées de marchés sont décrites dans le
  code comme approximatives et doivent être validées sur le terrain.
- **Usage commercial des modèles :** le README du service IA indique des
  licences CC-BY-NC-4.0 pour les modèles listés (usage non commercial). Tout
  passage à un usage commercial demande une vérification des licences et des
  droits des données.
- **État prototype :** contexte conversationnel et positions sont conservés en
  mémoire du processus ; ce n’est pas une persistance utilisateur robuste pour
  un déploiement multi-instance.

## 6. Proposition de narration pour le pitch

### Plan suggéré — 6 diapositives, environ 4 minutes

1. **Le problème concret** — un producteur doit comparer des prix qui varient
   selon le marché ; vérifier les faits terrain avant d’annoncer un impact.
2. **La promesse** — demander le prix d’un vivrier par message ou voix et obtenir
   un comparatif local, daté et sourcé.
3. **Une démonstration** — « prix du soja à Bohicon » ; montrer la réponse, sa
   date/source, puis la recherche de marchés proches ou le parcours vocal.
4. **Comment ça marche** — canal conversationnel → compréhension/traduction →
   base de prix → calcul géographique → réponse ; l’IA comprend, la base fournit
   le chiffre.
5. **Pourquoi c’est crédible** — aucun prix inventé, dates et sources visibles,
   repli texte, traces de diagnostic ; mentionner les tests automatisés sans les
   présenter comme une validation terrain.
6. **Ce qu’il faut pour passer au pilote** — valider et actualiser les prix,
   tester avec producteurs et langues locales, mesurer latence et qualité,
   sécuriser les licences et fiabiliser le déploiement.

### Proposition de formulation orale (à personnaliser)

> « Un producteur ne devrait pas avoir à se déplacer ou à appeler plusieurs
> marchés simplement pour se faire une idée du prix de ses vivriers. AgroBot
> propose un point d’accès conversationnel : on demande le prix d’un produit
> dans une commune, par texte ou par la voix, et l’assistant restitue les
> relevés disponibles avec leur date et leur source. L’intelligence artificielle
> aide à comprendre la demande et les langues ; le chiffre, lui, vient de la
> base de données — jamais du modèle. Aujourd’hui, nous avons un prototype
> démontrable. La prochaine étape est de valider la fraîcheur des données et
> l’expérience avec des producteurs, puis de mesurer la rapidité et la fiabilité
> en conditions réelles. »

## 7. Prompt prêt à copier pour générer la présentation

```text
Tu es un coach de pitch et un concepteur de présentations. À partir du dossier
AgroBot ci-dessous, prépare une présentation orale en français de 6 diapositives
pour environ 4 minutes. Le public est [jury / partenaires / producteurs /
financeurs : préciser]. Le but est [présenter le prototype / obtenir un pilote /
demander un partenariat : préciser].

Pour chaque diapositive, donne :
1. un titre-message (pas un simple thème) ;
2. 3 idées maximum, formulées brièvement ;
3. une suggestion de visuel ou de démonstration ;
4. des notes orales naturelles de 30 à 45 secondes ;
5. une transition vers la diapositive suivante.

Structure :
1. problème concret vécu par le producteur ;
2. proposition de valeur AgroBot ;
3. démonstration d’une demande de prix et d’une réponse ;
4. fonctionnement expliqué sans jargon ;
5. preuves, avantages et limites actuelles ;
6. prochaines étapes et demande finale claire.

Faits autorisés :
- AgroBot est un prototype d’assistant agricole pour les prix des vivriers au
  Bénin, avec une démo web inspirée de WhatsApp et des intégrations WhatsApp
  prévues/configurables.
- L’utilisateur peut demander un produit par commune ou position GPS, par texte
  ou voix.
- Le système extrait la demande, consulte une base de relevés, puis produit un
  comparatif avec date, source et unité. Les prix proviennent de la base ; le
  LLM n’invente pas les prix.
- Le traitement vocal et linguistique vise français et fon ; les langues non
  prises en charge retombent sur le français. La couverture n’est pas une
  traduction complète de tous les messages.
- Le dépôt contient des données de démonstration (12 relevés de prix, datés
  jusqu’au 18 novembre 2026) et un référentiel AgroFlux (10 produits, 229
  marchés). La synchronisation réelle dépend d’une clé et d’une configuration ;
  ne pas annoncer un flux temps réel.
- Le bouton « Prévisions de vente » affiche un graphique historique ; AgroBot
  ne prédit pas les prix futurs.
- Au 4 décembre 2026, 130 tests API et 91 tests du service IA passent dans
  l’environnement local. Ce sont des tests automatisés, pas une étude d’impact
  ni un test terrain.
- Le dépôt n’apporte pas de benchmark public de latence du parcours complet.
  Certains commentaires de configuration donnent des temps indicatifs de
  synthèse vocale ; ne les présente pas comme une garantie.
- Les modèles listés pour le service IA sont indiqués CC-BY-NC-4.0 ; ne pas
  présenter le prototype comme prêt pour un usage commercial sans validation
  des licences.

Règles impératives :
- N’invente aucun chiffre d’impact, nombre d’utilisateurs, économie, précision,
  disponibilité, prix courant ou performance.
- Sépare clairement ce qui fonctionne dans le prototype, ce qui dépend d’une
  configuration externe et ce qui reste à valider sur le terrain.
- N’appelle pas le graphique historique une prévision.
- Ne dis pas « temps réel » ou « disponible dans tout le Bénin ».
- Utilise un ton concret, positif mais crédible, accessible à un public non
  technique. Explique STT/TTS/LLM en mots simples ou évite ces acronymes.
- Termine par une demande précise : organiser un pilote avec un petit groupe de
  producteurs et des partenaires de collecte/validation des prix.

Après les diapositives, fournis :
- une phrase d’accroche de 10 secondes ;
- un pitch oral continu de 60 secondes ;
- une liste courte des données qu’il faut encore obtenir avant d’ajouter des
  chiffres d’impact ou une promesse de performance.
```

## 8. Vérifications effectuées

Commandes lancées depuis `01-agriculture/` :

- `./venv/bin/python -m pytest -q` — **137 tests passés** en 13,17 s.
- `cd service-ia && ../venv/bin/python -m pytest -q tests/` — **91 tests passés**
  en 2,96 s.

Ces tests valident le comportement automatisé du dépôt. Aucun benchmark de
latence de bout en bout ni essai terrain n’a été réalisé dans cette analyse.

## 9. Repères dans le dépôt

- Fonctionnement et configuration : `README.md`
- Orchestration métier : `app/services/orchestrateur.py`
- Prix et politique « pas de prix inventé » : `app/services/prix.py`,
  `app/services/comparatif.py`
- Client de service IA et replis : `app/services/ia_client.py`
- Service IA, cache et concurrence : `service-ia/README.md`,
  `service-ia/cache.py`, `service-ia/pool.py`
- Outil d’évaluation de latence : `scripts/evaluer_service.py`
- Données livrées : `data/releves_prix.csv`,
  `data/agroflux_produits.csv`, `data/agroflux_marches.csv`
