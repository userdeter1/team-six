# Doxa Recrutement

Plateforme de digitalisation du processus de recrutement de Doxa (Training Camp XIII, équipe six) : du besoin exprimé par le manager jusqu'à la décision finale, dans une interface centrée sur un chat avec des assistants IA.

- **Installer et lancer le projet :** [SETUP.md](SETUP.md)
- **Contribuer (branches, PR, conventions des modules) :** [CONTRIBUTING.md](CONTRIBUTING.md)
- **Spécification (source de vérité) :** [spec.md](spec.md)
- **Phases et avancement :** [plan.md](plan.md)

## Architecture

Monorepo, monolithe modulaire : une API découpée en modules métier et un front dont les modules reprennent le même découpage.

```mermaid
flowchart LR
  U[Navigateur] -->|/api| W[apps/web<br/>React + Vite + TypeScript]
  W -->|HTTP JSON| A[apps/api<br/>FastAPI]
  A --> M[Modules métier<br/>demandes, offres, candidatures...]
  A --> AS[Module assistant<br/>LangGraph]
  M --> DB[(PostgreSQL 17<br/>+ pgvector)]
  AS --> DB
  AS --> LLM[Fournisseur LLM]
  A --> SMTP[SMTP<br/>Mailpit en local]
```

### Modules de l'API

```mermaid
flowchart TB
  subgraph core[core : socle technique]
    C1[config] --- C2[db] --- C3[errors] --- C4[security]
  end
  subgraph modules[modules : un dossier par domaine]
    H[health] --- AU[auth] --- O[organisation]
    D[demandes] --- OF[offres] --- CA[candidatures]
    DO[documents] --- EN[entretiens] --- EV[evaluations]
    DE[decisions] --- N[notifications] --- AD[audit]
    AS[assistant]
  end
  main[main.py<br/>create_app] --> core
  main --> modules
```

Chaque module contient `router.py` (HTTP), `service.py` (règles métier), `models.py` (tables) et `schemas.py` (contrats). Les routeurs sont déjà déclarés dans `modules/__init__.py` : ajouter un endpoint ne touche que le dossier de son module.

### Processus métier

```mermaid
flowchart LR
  E1[1. Demande] --> E2[2. Examen DRH] --> E3[3. Offre] --> E4[4. Diffusion]
  E4 --> E5[5. Candidatures] --> E6[6. Présélection] --> E7[7. Évaluation]
  E7 --> E8[8. Synthèse] --> E9[9. Décision<br/>DRH + manager]
```

### Intégration et livraison continues

```mermaid
flowchart LR
  PR[Pull request] --> CI{CI}
  CI --> API[API : ruff, mypy,<br/>migrations, pytest, audit]
  CI --> WEB[Web : prettier, eslint,<br/>tsc, vitest, build, audit]
  CI --> IMG[Build des images Docker]
  API & WEB & IMG --> OK[CI OK]
  OK -->|revue + squash merge| MAIN[main]
  MAIN --> CI2{CI sur main} -->|verte| CD[CD : images publiées sur GHCR]
```

## Structure du dépôt

```text
apps/
  api/                 API FastAPI (uv)
    src/recrutement_api/
      core/            configuration, base, erreurs, en-têtes de sécurité
      modules/         un package par domaine métier
    migrations/        migrations Alembic
    tests/             tests pytest sur une vraie base PostgreSQL
  web/                 front React + Vite (npm)
    src/app/           coquille, routeur, frontière d'erreur
    src/modules/       un dossier par domaine, exposé par son index.ts
    src/shared/        client HTTP et utilitaires communs
.github/workflows/     ci.yml (vérifications) et cd.yml (publication des images)
docker-compose.yml     PostgreSQL + pgvector, Mailpit
```

## Commandes utiles

| Où | Commande | Effet |
|---|---|---|
| racine | `docker compose up -d` | Démarre PostgreSQL et Mailpit |
| `apps/api` | `uv run uvicorn recrutement_api.main:app --reload` | API sur http://localhost:8000 (docs : `/api/docs`) |
| `apps/api` | `uv run pytest` | Tests de l'API |
| `apps/web` | `npm run dev` | Front sur http://localhost:5173 |
| `apps/web` | `npm test` | Tests du front |

## Avancement

Phase 00 (amorçage du dépôt) en revue. Voir [plan.md](plan.md).
