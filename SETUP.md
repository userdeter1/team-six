# Installation locale

Guide pas à pas pour lancer le projet sur un poste de développement (Windows, macOS ou Linux).

## 1. Prérequis

| Outil | Version | Vérifier |
|---|---|---|
| Git | 2.40 ou plus | `git --version` |
| Docker Desktop (ou Docker Engine + Compose) | Compose v2 | `docker compose version` |
| Python | 3.12 | `python --version` (uv peut l'installer pour vous) |
| uv | 0.10 ou plus | `uv --version` ([installation](https://docs.astral.sh/uv/getting-started/installation/)) |
| Node.js | 24 (voir `.nvmrc`) | `node --version` |
| npm | 11 | `npm --version` |

## 2. Récupérer le code

```sh
git clone https://github.com/Tc-hackathon/team-six.git
cd team-six
```

## 3. Variables d'environnement

Un seul fichier `.env` à la racine, partagé par Docker Compose et l'API. Il n'est jamais versionné.

```sh
cp .env.example .env
```

Remplacez ensuite `change-me` par un mot de passe de votre choix, **aux deux endroits** (`POSTGRES_PASSWORD` et dans `DATABASE_URL`). Pour en générer un :

```sh
python -c "import secrets; print(secrets.token_urlsafe(24))"
```

| Variable | Rôle | Valeur locale |
|---|---|---|
| `APP_ENV` | `development`, `test` ou `production` (la documentation interactive est coupée en production) | `development` |
| `LOG_LEVEL` | `DEBUG`, `INFO`, `WARNING` ou `ERROR` | `INFO` |
| `POSTGRES_USER` | Utilisateur PostgreSQL créé par Docker | `doxa` |
| `POSTGRES_PASSWORD` | Son mot de passe | à générer |
| `POSTGRES_DB` | Nom de la base | `doxa_recrutement` |
| `POSTGRES_PORT` | Port exposé sur votre machine | `5432` (changez-le s'il est déjà pris, et dans `DATABASE_URL`) |
| `DATABASE_URL` | URL utilisée par l'API et Alembic | reprend les quatre valeurs ci-dessus |
| `JWT_SECRET` | Clé secrète HS256 pour signer les JWT d'accès (≥ 32 caractères, obligatoire en production ; générée par processus si vide en dev/test) | à générer avec `secrets.token_urlsafe(48)` |
| `JWT_ALGORITHM` | Algorithme de signature JWT | `HS256` |
| `JWT_ACCESS_TOKEN_EXPIRE_MINUTES` | Durée de vie du JWT d'accès en minutes (max 60) | `15` |
| `JWT_REFRESH_TOKEN_EXPIRE_DAYS` | Durée de vie du refresh token (cookie `HttpOnly`) en jours (max 30) | `7` |
| `COOKIE_SECURE` | Drapeau `Secure` sur le cookie `refresh_token` | `true` |
| `DEMO_MODE` | Active `/api/auth/demo-login` et `/api/auth/demo-personas` pour la démo jury (refusé en production) | `false` (`true` uniquement en démo locale) |
| `CORS_ORIGINS` | Liste d'origines CORS autorisées (séparées par des virgules, `*` interdit) | `http://localhost:5173` |
| `DOCUMENT_STORAGE_DIR` | Répertoire privé de stockage des CV/pièces (hors dossier public, noms UUID ; utilisé par BE-07 et le pipeline d'ingestion RAG AI-02) | vide (`<racine>/var/documents` par défaut) |
| `SMTP_HOST` | Hôte du serveur SMTP pour les notifications email (Mailpit en local) | `127.0.0.1` |
| `SMTP_PORT` | Port SMTP (Mailpit écoute sur `1025`, UI web sur `8025`) | `1025` |
| `SMTP_USER` | Identifiant SMTP (vide pour Mailpit local ; renseigné en production) | vide |
| `SMTP_PASSWORD` | Mot de passe SMTP (vide pour Mailpit local ; secret en production) | vide |
| `SMTP_USE_TLS` | Active `STARTTLS` sur la connexion SMTP (exclusif avec `SMTP_USE_SSL`) | `false` |
| `SMTP_USE_SSL` | Active SMTPS (TLS implicite, port 465) | `false` |
| `SMTP_FROM_EMAIL` | Adresse expéditrice des emails Doxa | `recrutement@doxa.local` |
| `SMTP_FROM_NAME` | Nom affiché de l'expéditeur | `Doxa Recrutement` |
| `SMTP_TIMEOUT_SECONDS` | Délai maximal d'envoi SMTP en secondes | `5` |
| `APP_PUBLIC_BASE_URL` | URL publique du portail utilisée pour les liens directs dans les emails candidat | `http://localhost:5173` |
| `LLM_PROVIDER` | Mode client LLM (`openai` ou `openai_compatible`) | `openai_compatible` |
| `LLM_API_KEY` | Clé API du fournisseur LLM retenu (non requise en CI/tests mockés) | clé personnelle dans `.env` |
| `LLM_BASE_URL` | URL de base pour fournisseur compatible OpenAI (OpenRouter, Groq, Gemini, Ollama) ; vide pour OpenAI direct | vide ou URL du fournisseur |
| `LLM_FAST_MODEL` | Modèle rapide (routeur A0, extraction) | `gpt-4o-mini` |
| `LLM_SMART_MODEL` | Modèle avancé (agents A3/A7, synthèse A8) | `gpt-4o` |
| `LLM_EMBEDDING_MODEL` | Modèle d'embeddings pour `pgvector` | `text-embedding-3-small` |
| `LLM_TEMPERATURE` | Température par défaut (déterminisme) | `0.0` |
| `LLM_TIMEOUT_SECONDS` | Délai maximal d'un appel LLM (secondes) | `30.0` |
| `LLM_MAX_RETRIES` | Nombre de relances réseau du client LLM | `1` |
| `ASSISTANT_CHECKPOINTER` | Backend du checkpointer LangGraph (`memory`) | `memory` |
| `VITE_DEMO_MODE` | Active le sélecteur « Changer de persona (Démo) » et le raccourci Mailpit côté front (`apps/web/.env`) | `false` (`true` uniquement en démo locale) |
| `VITE_MAILPIT_URL` | URL de l'interface Mailpit affichée dans le raccourci démo côté front | `http://localhost:8025` |

> **Confidentialité IA (zéro LangSmith)** : aucune trace n'est envoyée vers un service externe. Toutes les étapes d'exécution sont enregistrées localement dans la table PostgreSQL `ai_run_logs`.

## 4. Démarrer l'infrastructure

```sh
docker compose up -d --wait
```

- PostgreSQL 17 + pgvector écoute sur `localhost:5432`.
- Mailpit capture tous les emails : interface sur http://localhost:8025.

## 5. API

```sh
cd apps/api
uv sync                      # crée .venv et installe les dépendances verrouillées
uv run alembic upgrade head  # applique les migrations
uv run uvicorn recrutement_api.main:app --reload
```

- API : http://localhost:8000/api/health doit répondre `{"status":"ok","database":"ok"}`.
- Documentation interactive : http://localhost:8000/api/docs

### Jeu de données de démonstration (Annexe Doxa)

Pour charger les 6 personas de l'Annexe, les 5 dossiers de démonstration (dont les 18 CV PDF texte natifs Data Analyst, les 5 entretiens mardi avec Mehdi, la double candidature Option B de Sarah et la campagne historique clôturée il y a 6 mois) :

```sh
cd apps/api
uv run python -m recrutement_api.seed_demo --with-rag-index
```

Le script est **100 % idempotent** (relançable sans doublons). Pour régénérer les fichiers PDF natifs dans `apps/api/fixtures/demo_cvs/`, utilisez `--regenerate-pdfs` ou `uv run python fixtures/demo_cvs/generate_cvs.py`.

> **Sécurité** : les comptes ci-dessous et le mot de passe local (`DoxaDemo2026!`, surchargeable via `DEMO_SEED_PASSWORD`) sont **strictement réservés à l'environnement de développement / démonstration locale** (`seed_demo.py` refuse de s'exécuter si `APP_ENV=production`). Aucun secret de production ne figure dans le dépôt. En mode démo (`DEMO_MODE=true`), la connexion rapide `/api/auth/demo-login` fonctionne également pour les 6 personas principaux.

| Persona | Rôle | Email | Département | Scénario démo |
|---|---|---|---|---|
| **Nassim Manager** | `manager` | `nassim@doxa.dz` | Commercial | Demande Oran x2 / Tlemcen x1 (`PRECISION_DEMANDEE` ≠ refus) |
| **Samira DRH** | `drh` | `samira@doxa.dz` | Ressources Humaines | Validation critères/cabinet, arbitrage DRH, Timeline audit 6 mois |
| **Inès Recruteuse** | `recruteur` | `ines@doxa.dz` | Ressources Humaines | Offre Data Analyst (18 CV multi-canaux, RAG, pièges 2 jours) |
| **Karim Bensaid** | `evaluateur_interne` | `eval.interne@doxa.dz` | Ressources Humaines | Orchestration planning, conflits, reprogrammation après désistement |
| **Mehdi Khelil** | `evaluateur` | `mehdi@doxa.dz` | Tech & Data | 5 entretiens mardi (désistement) + preuve `403 Forbidden` (campagne 6 mois) |
| **Sarah Benmansour** | `candidat` | `sarah@example.com` | — | Double candidature Marketing/Comm + sélection plage Option B (jeudi 10h) |
| *Yasmine Boudjemaa* | `evaluateur` | `yasmine@doxa.dz` | Tech & Data | Évaluatrice Data disponible mardi après-midi (remplacement Mehdi) |
| *Amine Cherfaoui* | `evaluateur` | `amine@doxa.dz` | Tech & Data | Évaluateur Data partiellement libre mardi après-midi |
| *Nadia Messaoudi* | `evaluateur` | `nadia@doxa.dz` | Marketing & Communication | Évaluatrice assignée à l'entretien Communication de Sarah |
| *Tarek Belkacem* | `manager` | `tarek@doxa.dz` | Tech & Data | Manager demandeur Data Analyst & campagne historique S1 |
| *Sonia Meziane* | `manager` | `sonia.mgr@doxa.dz` | Marketing & Communication | Manager demandeuse Marketing Digital & Communication |

## 6. Front

Dans un second terminal :

```sh
cd apps/web
npm ci
npm run dev
```

Ouvrez http://localhost:5173 : la page affiche « API et base de données opérationnelles. ». Le serveur Vite relaie `/api` vers l'API sur le port 8000.

## 7. Tests et qualité

Les mêmes commandes tournent en CI sur chaque pull request.

```sh
# API (base démarrée)
cd apps/api
uv run ruff format --check . && uv run ruff check . && uv run mypy && uv run pytest

# Front
cd apps/web
npm run format:check && npm run lint && npm run typecheck && npm test && npm run build
```

Pour corriger le formatage : `uv run ruff format .` et `npm run format`.

## 8. Migrations

```sh
cd apps/api
uv run alembic revision --autogenerate -m "ajoute la table demande"   # après avoir modifié un models.py
uv run alembic upgrade head
uv run alembic downgrade -1   # vérifier que le retour arrière fonctionne
```

Relisez toujours le fichier généré. Si la CI signale plusieurs têtes de migration après un rebase, faites pointer `down_revision` de votre migration sur la nouvelle tête de `main`.

## 9. Images de production (facultatif)

```sh
docker build -t recrutement-api apps/api
docker build -t recrutement-web apps/web
```

- L'API lit `DATABASE_URL` ; les migrations se lancent avec `docker run --rm -e DATABASE_URL=... recrutement-api alembic upgrade head`.
- Le front (nginx, port 8080) relaie `/api` vers `API_UPSTREAM` (par défaut `http://api:8000`).

## Problèmes fréquents

| Symptôme | Cause probable | Correction |
|---|---|---|
| `/api/health` répond 503 | PostgreSQL arrêté ou mauvais mot de passe | `docker compose ps`, vérifier `DATABASE_URL` |
| `port is already allocated` au démarrage de Compose | Un autre PostgreSQL utilise 5432 | Changer `POSTGRES_PORT` et le port de `DATABASE_URL` |
| `Field required: database_url` | `.env` absent | Étape 3 |
| Le front affiche « API injoignable. » | L'API n'est pas lancée sur le port 8000 | Étape 5 |
