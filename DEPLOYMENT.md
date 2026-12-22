# Guide de Déploiement Production — Doxa Recrutement

Doxa Recrutement est conçu pour un déploiement production sur une plateforme Cloud managée (**Render**, **Railway**, **Fly.io**) avec PostgreSQL managé (`pgvector`), ou via Docker Compose (`docker-compose.prod.yml`).

> **Sécurité production** : aucun mode démo ni persona de test n'existe dans le code produit. Le premier compte administrateur est créé une seule fois via le CLI `bootstrap_admin`.

---

## 1. Prérequis

1. **PostgreSQL 17 avec extension `pgvector`** (Render Postgres, Railway Postgres + pgvector, Supabase, Neon ou Fly Postgres).
2. **Volume persistant** monté sur `/var/data/documents` pour le stockage privé des CV PDF (hors dossier public web).
3. **Serveur SMTP** de production (Brevo, Resend, Postmark, AWS SES ou SMTP d'entreprise) pour les emails candidats et la réinitialisation de mot de passe.
4. **Clé API LLM** compatible OpenAI (ex. AIGrid / OpenAI / OpenRouter).

---

## 2. Déploiement sur Render (1 clic via Blueprint)

1. Connectez ce dépôt GitHub dans **Render → Blueprints** (`render.yaml` est détecté automatiquement).
2. Renseignez les variables `sync: false` :
   - Sur `doxa-recrutement-api` : `CORS_ORIGINS`, `APP_PUBLIC_BASE_URL`, `SMTP_HOST`, `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_FROM_EMAIL`, `LLM_API_KEY`, `LLM_BASE_URL`.
   - Sur `doxa-recrutement-web` : `API_UPSTREAM` = URL interne ou HTTPS du service `doxa-recrutement-api`.
3. Les migrations Alembic (`alembic upgrade head`) s'exécutent automatiquement au démarrage grâce à `RUN_MIGRATIONS_ON_START=true`.
4. Créez le premier administrateur via le Shell Render du service API :
   ```bash
   ADMIN_EMAIL=admin@votre-entreprise.com \
   ADMIN_PASSWORD="UnMotDePasseTresRobuste2026!" \
   ADMIN_NOM="Admin" \
   ADMIN_PRENOM="Doxa" \
   python -m recrutement_api.bootstrap_admin
   ```

---

## 3. Déploiement sur Railway ou Fly.io

- **API (`apps/api/Dockerfile`)** :
  - `DATABASE_URL` : accepte nativement `postgres://...` et `postgresql://...` (conversion automatique vers `postgresql+psycopg://`).
  - `PORT` : injecté automatiquement par Railway / Fly.io.
  - `RUN_MIGRATIONS_ON_START=true` et volume monté sur `/var/data/documents`.
  - Healthcheck : `GET /api/health`.
- **Frontend (`apps/web/Dockerfile`)** :
  - `PORT` : injecté automatiquement par la plateforme.
  - `API_UPSTREAM` : URL du service API (ex. `http://api.railway.internal:8000` ou `https://api.votre-domaine.com`).
  - Nginx sert la SPA avec headers de sécurité (CSP, X-Frame-Options, nosniff), gzip et `client_max_body_size 15m` pour les CV PDF.

---

## 4. Validation locale de la stack de production

```bash
cp .env.example .env
# Renseigner JWT_SECRET (>= 32 caractères), POSTGRES_PASSWORD, SMTP_*, LLM_*, CORS_ORIGINS
docker compose -f docker-compose.prod.yml up --build -d
docker compose -f docker-compose.prod.yml exec api python -m recrutement_api.bootstrap_admin \
  --email admin@votre-entreprise.com --password "MotDePasseRobuste2026!"
```

---

## 5. Parcours production vérifiés

- **Connexion & Sécurité** : `/login`, `/forgot-password`, `/reset-password/:token`, changement de mot de passe dans le profil.
- **Administration** (rôles `admin` et `drh`) : panneau **Comptes & Organisation** (création comptes collaborateurs, départements, référentiel compétences, réinitialisation mot de passe, activation/désactivation).
- **Portail Carrières public** : `/carrieres` et `/carrieres/:offreId` (offres ouvertes + dépôt CV PDF auto-indexé dans le RAG + accusé de réception email).
- **Acquisition Recruteur** : ajout manuel de candidature + CV PDF (Cabinet, LinkedIn, Cooptation) avec auto-indexation RAG.
- **Chat IA & Historique** : conversations persistées dans PostgreSQL + rechargement complet depuis la barre latérale.
- **Pilotage & Exports** : panneau **Pilotage & KPI** + exports CSV sécurisés (candidatures & journal d'audit).
