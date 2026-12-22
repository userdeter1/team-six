# Contribuer

Règles communes aux 8 membres de l'équipe et à leurs agents IA.

## Cycle d'une phase

```mermaid
flowchart TD
  S[spec.md + plan.md] --> B[Branche phase/NN-slug depuis main]
  B --> I[Implémentation dans son module]
  I --> T[Tests, lint, types en local]
  T --> P[Push + pull request]
  P --> CI{CI OK ?}
  CI -->|non| I
  CI -->|oui| R{1 revue approuvée ?}
  R -->|changements demandés| I
  R -->|oui| M[Squash merge sur main]
  M --> U[Cocher la phase dans plan.md]
```

1. Lire la phase dans `plan.md` et les sections du `spec.md` qu'elle cite.
2. Créer la branche depuis un `main` à jour : `git switch -c phase/05-demande-complete`.
3. Vérifier qu'aucune autre branche ouverte ne touche les mêmes fichiers (`gh pr list`). Si c'est le cas, se coordonner avant de commencer.
4. Pousser la branche dès le premier commit.
5. Ouvrir la PR avec le modèle fourni. Elle se fusionne en **squash**, après **une revue approuvée** et la **CI verte**. On ne fusionne pas sa propre PR.

## Commits

- Une ligne, préfixe conventionnel : `feat:`, `fix:`, `chore:`, `docs:`, `test:`, `refactor:`, `ci:`.
- Pas de corps de message : le détail va dans la description de la PR.
- Jamais de `git push --force` sur une branche poussée ou sur `main`. Après le début de la revue, on fusionne `main` dans sa branche au lieu de rebaser.

## Conventions de l'API (`apps/api`)

Chaque module vit dans `src/recrutement_api/modules/<module>/` :

| Fichier | Contenu | Règle |
|---|---|---|
| `router.py` | Endpoints FastAPI | Mince : valide l'entrée, appelle le service, renvoie un schéma |
| `service.py` | Règles métier (RG-xx) | Toute la logique ; testée directement |
| `models.py` | Tables SQLModel | Découvert automatiquement par Alembic |
| `schemas.py` | Contrats d'entrée et de sortie | Jamais un modèle de table exposé tel quel (pas d'assignation de masse) |

- Un module n'importe jamais le `models.py` d'un autre module : il appelle son service. Les clés étrangères se déclarent par nom de table (`foreign_key="demande.id"`).
- Le module `health` sert d'exemple complet.
- Les erreurs non gérées remontent au gestionnaire global (`core/errors.py`) : réponse 500 générique, un seul log avec la pile. Pas de `try/except` qui avale une erreur.
- Toute liste est paginée (taille maximale 100) et chaque clé étrangère est indexée.
- Les tests tournent sur la vraie base PostgreSQL. On ne simule que les services tiers (LLM, SMTP).
- Un test par règle de gestion, nommé d'après elle : `test_rg_01_demande_sans_critere_indispensable_refusee`.

## Conventions du front (`apps/web`)

- Un dossier par domaine dans `src/modules/<module>/`, exposé par son `index.ts`. ESLint interdit d'importer l'intérieur d'un autre module.
- Les appels réseau passent par `shared/api/http.ts`, qui valide chaque réponse avec un schéma zod.
- Les données serveur passent par TanStack Query, jamais par un état global maison.
- Le module `health` sert d'exemple complet, test compris.

## Variables d'environnement

Une nouvelle variable s'ajoute **dans la même PR** à `.env.example`, à `SETUP.md`, et est **annoncée dans la description de la PR** pour que chacun mette à jour son `.env`. Aucun secret dans le code ni dans les commits.

## Agents IA

Les règles de travail des agents (cycle par phases, arrêts obligatoires, preuves) sont partagées dans `.claude/skills/` : `project-bootstrap`, `phase-collaboration`, `phase-recovery` et `phase-final`. Elles viennent du dépôt [ai-agent-rules](https://github.com/walidozich/ai-agent-rules) (licence MIT, voir `.claude/skills/LICENSE-ai-agent-rules`). Le fichier de règles globales `CLAUDE.md` reste personnel et n'est pas versionné : chacun le copie depuis ce dépôt.
