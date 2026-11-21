# Contribuer au projet

Bienvenue ! Ce guide explique **comment participer au projet, que vous codiez ou non**.
Présentation, recherche, rédaction, tests de la démo, idées : toutes les contributions comptent.

> **Pas à l'aise avec GitHub ?** Les sections 1 à 5 et 8 à 9 suffisent.
> Les sections 6 et 7 concernent celles et ceux qui écrivent du code.

---

## Sommaire

1. [Les mots à connaître](#les-mots-à-connaître)
2. [Signaler un problème ou proposer une idée (issue)](#signaler-un-problème-ou-proposer-une-idée-issue)
3. [Modifier un fichier depuis le navigateur](#modifier-un-fichier-depuis-le-navigateur)
4. [Relire la proposition d'un·e coéquipier·e](#relire-la-proposition-dune-coéquipiere)
5. [Le rôle du lead dev](#le-rôle-du-lead-dev)
6. [Travailler en local avec Git](#travailler-en-local-avec-git)
7. [Vérifier la qualité avant d'ouvrir une pull request](#vérifier-la-qualité-avant-douvrir-une-pull-request)
8. [Les règles d'or](#les-règles-dor)
9. [Besoin d'aide ?](#besoin-daide-)

---

## Les mots à connaître

| Mot | En clair |
|---|---|
| **Dépôt** (*repository*) | Le dossier partagé du projet, hébergé sur GitHub. |
| **`main`** | La version officielle du projet. On ne la modifie **jamais directement**. |
| **Branche** | Une copie de travail, à part, pour faire ses changements sans gêner les autres. |
| **Commit** | Un enregistrement de vos changements, avec un court message qui dit ce que vous avez fait. |
| **Issue** | Un ticket : un problème signalé, une idée, une tâche à faire ou une question. |
| **Pull request** (PR) | Une demande pour intégrer vos changements dans `main`. |
| **Review** (relecture) | La relecture d'une pull request par quelqu'un d'autre que l'auteur·e. |
| **Merge** | L'intégration d'une pull request dans `main`. Seul·e le lead dev le fait. |
| **Lead dev** | La personne responsable de `main` : elle valide et intègre les pull requests (voir [son rôle](#le-rôle-du-lead-dev)). |
| **CI** (Quality Guard) | Le contrôle qualité automatique qui tourne sur `main` à chaque merge. |
| **Session** | Un dossier `NN-filiere` (ex. `01-agriculture`) : un cas d'usage par session. |

Le parcours d'un changement, du début à la fin :

```
 Issue          Branche           Pull request        Relecture          Merge dans main       CI
(le besoin) → (le travail)  →  (la proposition) → (un·e collègue)  →  (par le lead dev)  →  (Quality Guard)
```

---

## Signaler un problème ou proposer une idée (issue)

Avant de commencer un travail, **créez une issue** : toute l'équipe sait ainsi qui fait quoi.

1. Ouvrez l'onglet **Issues** du dépôt, puis cliquez sur **New issue**.
2. Choisissez le modèle qui correspond :
   - **Signaler un problème** : quelque chose ne marche pas comme prévu.
   - **Proposer une idée** : une nouvelle fonctionnalité ou une amélioration.
   - **Tâche** : un travail à faire (présentation, recherche, rédaction, démo…).
   - **Question** : vous ne comprenez pas quelque chose, vous hésitez.
3. Remplissez le formulaire. Les champs sont expliqués, il n'y a pas de mauvaise réponse.
4. Cliquez sur **Create**.

Avant d'en créer une, jetez un œil à la liste des issues ouvertes : la vôtre existe peut-être déjà.
Si c'est le cas, ajoutez simplement un commentaire dessus.

**Vous prenez une issue en charge ?** Dans la colonne de droite, cliquez sur **Assignees** et ajoutez-vous.

---

## Modifier un fichier depuis le navigateur

Pas besoin d'installer quoi que ce soit pour corriger un README, compléter la documentation
ou ajouter un fichier dans `docs/`.

1. Sur GitHub, ouvrez le fichier à modifier.
2. Cliquez sur l'icône crayon (**Edit this file**) en haut à droite.
3. Faites vos modifications. L'onglet **Preview** montre le rendu final.
4. Cliquez sur **Commit changes…**.
5. Dans la fenêtre qui s'ouvre :
   - écrivez un message court qui décrit le changement (ex. *« Ajoute le persona au README agriculture »*) ;
   - cochez **Create a new branch for this commit and start a pull request** ;
   - cliquez sur **Propose changes**.
6. Sur la page suivante, remplissez le modèle de pull request.
   Dans la colonne de droite, ajoutez le lead dev dans **Reviewers**, puis cliquez sur **Create pull request**.

Pour **ajouter** un fichier (image, PDF, présentation) : ouvrez le dossier voulu, puis
**Add file › Upload files**, et suivez les mêmes étapes à partir du point 5.

> **Attention :** ne cochez jamais **Commit directly to the `main` branch**.

Votre travail est terminé : le lead dev s'occupe de la suite. S'il laisse un commentaire,
répondez-y ou corrigez dans la même pull request (en modifiant à nouveau le fichier sur votre branche).

---

## Relire la proposition d'un·e coéquipier·e

Toute pull request doit être relue avant d'être intégrée. Le lead dev relit toujours ;
d'autres membres de l'équipe peuvent aussi donner leur avis. Vous n'avez pas besoin de coder
pour relire : vérifier qu'un texte est clair ou qu'une démo fonctionne est tout aussi utile.

1. Onglet **Pull requests**, ouvrez celle à relire.
2. Lisez la description : elle dit ce qui change et pourquoi.
3. Onglet **Files changed** : les lignes en vert sont ajoutées, en rouge supprimées.
   Cliquez sur le **+** à côté d'une ligne pour laisser un commentaire.
4. Cliquez sur **Review changes** (ou **Submit review**) et choisissez :
   - **Comment** : une remarque, sans avis tranché ;
   - **Approve** : c'est bon pour vous ;
   - **Request changes** : quelque chose doit être corrigé avant l'intégration.

Ne cliquez pas sur **Merge** : c'est le rôle du lead dev.

Restez bienveillant·e : on commente le travail, jamais la personne. Une question
(*« Pourquoi ce choix ? »*) passe souvent mieux qu'une affirmation.

---

## Le rôle du lead dev

Le lead dev **gère la branche `main`**, celle sur laquelle tourne la CI (Quality Guard).
C'est donc lui  qui **gère les pull requests** : rien n'entre dans `main` sans son feu vert.
Son nom figure dans le tableau *L'équipe* du [README](README.md).

### Ce que le lead dev fait

1. **Relit chaque pull request** : le modèle est rempli, le changement correspond à l'issue,
   la PR ne traite qu'un sujet, aucun secret ni donnée personnelle n'est ajouté.
2. **Vérifie la qualité avant le merge.** La CI ne tourne qu'*après* le merge, sur `main` :
   pour une PR qui touche du code, le lead dev s'assure que Quality Guard passe en local
   (voir [Vérifier la qualité](#vérifier-la-qualité-avant-douvrir-une-pull-request)).
3. **Demande des corrections si besoin**, avec des commentaires clairs et bienveillants.
4. **Merge la pull request** dans `main`, de préférence avec **Squash and merge**
   (un seul commit propre par PR), puis supprime la branche.
5. **Surveille la CI après chaque merge** (onglet **Actions**). En cas de ❌ sur `main`,
   il  corrige ou fait corriger en priorité, avant de merger autre chose.
6. **Pose le tag de fin de session** sur la version présentée en plénière
   (`agriculture-v1.0`, `education-v1.0`…).

### Ce que l'équipe fait pour l'aider

- Ouvrir des pull requests **petites** et **bien décrites**.
- Ajouter le lead dev dans **Reviewers** à l'ouverture de la PR.
- Répondre à ses commentaires dans la PR, sans en ouvrir une nouvelle.
- Pour une PR de code : lancer Quality Guard en local avant de la proposer.

### Réglages conseillés sur GitHub (à faire par le lead dev)

Dans **Settings › Branches** (ou **Settings › Rules › Rulesets**), protéger `main` :

- interdire les push directs : passage obligatoire par une pull request ;
- exiger au moins une approbation avant le merge ;
- restreindre le merge au lead dev.

Si le lead dev est absent, il  désigne une personne pour le ou la remplacer.

---

## Travailler en local avec Git

### Une fois au départ

```bash
git clone https://github.com/iSheero-AI/samedis_ia_groupe_5.git
cd samedis_ia_groupe_5
```

### À chaque nouveau travail

```bash
# 1. Partir de la dernière version de main
git switch main
git pull

# 2. Créer sa branche
git switch -c feat/01-detection-maladies

# 3. Travailler, puis enregistrer ses changements
git add <fichiers>
git commit -m "feat(01): ajoute la détection des maladies du maïs"

# 4. Envoyer sa branche sur GitHub
git push -u origin feat/01-detection-maladies
```

GitHub affiche alors un bouton **Compare & pull request** : cliquez dessus, remplissez le modèle
et ajoutez le lead dev dans **Reviewers**.

### Nommer sa branche

Format : `type/NN-description-courte`, en minuscules, sans accent ni espace.

| Type | Quand l'utiliser | Exemple |
|---|---|---|
| `feat` | Nouvelle fonctionnalité | `feat/01-chatbot` |
| `fix` | Correction d'un problème | `fix/01-erreur-import-csv` |
| `docs` | Documentation, README, présentation | `docs/01-slides-pleniere` |
| `test` | Ajout ou correction de tests | `test/01-tests-api` |
| `refactor` | Réorganisation du code sans changer ce qu'il fait | `refactor/01-decoupe-modules` |
| `chore` | Maintenance : dépendances, configuration | `chore/01-maj-dependances` |

### Écrire ses messages de commit

Format : `type(NN): ce que fait le commit`, à l'impératif présent, en une ligne.

```
feat(01): ajoute la prédiction du rendement
fix(01): corrige le calcul des surfaces en hectares
docs(01): complète la section « Lancer le projet »
```

Un commit = un changement cohérent. Plusieurs petits commits valent mieux qu'un énorme.

### Où ranger les fichiers d'une session

```
NN-filiere/
├── README.md       le cas d'usage
├── src/            le code de la solution
├── tests/          les tests (pytest)
├── notebooks/      les explorations (non contrôlées)
├── docs/           présentation, captures (non contrôlés)
└── requirements.txt (ou pyproject.toml + uv.lock / poetry.lock, ou Pipfile.lock)
```

Pour démarrer une nouvelle session, suivez la section *Démarrer une nouvelle session* du [README](README.md).

---

## Vérifier la qualité avant d'ouvrir une pull request

Après chaque merge dans `main`, **Quality Guard** contrôle automatiquement le code des sessions modifiées
(détails dans [`.github/quality_guard/README.md`](.github/quality_guard/README.md)).
Comme ce contrôle n'a lieu qu'une fois le code dans `main`, lancez les mêmes vérifications
sur votre machine **avant** d'ouvrir la PR, pour éviter un ❌ après coup :

```bash
pip install -r .github/quality_guard/requirements.txt
cd 01-agriculture && black . && cd ..
python .github/quality_guard/qg.py 01-agriculture
```

Les contrôles **obligatoires** (ils donnent un ❌) :

| Contrôle | Ce qu'il vérifie | Pour corriger |
|---|---|---|
| **black** | Le code est bien formaté | `black .` dans le dossier de la session |
| **pytest** | Les tests passent | `pytest -x` |
| **bandit** | Pas de faille de sécurité dans le code | corriger la ligne indiquée |
| **pip-audit** | Pas de faille connue dans les dépendances | monter la version indiquée |

Les avertissements ⚠️ (docstrings, typage, complexité, couverture de tests, imports triés)
sont des objectifs, pas des obligations.

Facultatif mais pratique, pour formater et vérifier la sécurité à chaque commit :

```bash
pip install pre-commit
pre-commit install -c .github/quality_guard/pre-commit-config.yaml
```

---

## Les règles d'or

1. **On ne travaille jamais directement sur `main`.** Toujours une branche, puis une pull request.
2. **Seul·e le lead dev merge dans `main`**, après relecture de la pull request.
3. **Une pull request = un sujet.** Plus elle est petite, plus elle est relue vite.
4. **Un ❌ sur `main` se corrige en priorité**, avant de merger autre chose.
5. **Aucun secret dans le dépôt** : clés d'API, mots de passe et jetons vont dans un fichier `.env`, qui n'est jamais envoyé sur GitHub.
6. **Pas de données personnelles ou confidentielles** dans le dépôt (noms, téléphones, données clients…).
7. **On ne touche pas à `.github/quality_guard/` ni à `.github/workflows/`** : c'est l'outillage commun à tous les groupes.
8. **Les sessions terminées ne bougent plus** : leur version présentée est figée par un tag (`agriculture-v1.0`…).
9. **On reste bienveillant·e**, dans les issues comme dans les relectures.

---

## Besoin d'aide ?

- Une question sur le projet ou sur GitHub : ouvrez une issue **Question**, ou demandez sur le canal de l'équipe.
- Une question sur une pull request ou sur `main` : demandez au lead dev.
- Bloqué·e depuis plus de 30 minutes : demandez de l'aide, c'est normal et ça fait gagner du temps à tout le monde.
- Une question d'organisation ou de méthode : voyez avec votre mentor.
