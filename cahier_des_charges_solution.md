# Cahier des Charges de la Solution — Doxa Recrutement (TC XIII)

> **Contexte d'exécution** : Hackathon Training Camp XIII · **1 journée restante (~10h utiles)** · Équipe de **8 personnes** (2 UI/UX *à la main sur Figma*, 2 Frontend + 2 Backend + 2 IA Agentique *assistés par agents IA*).
> **Sources de référence** : `Training Camp XIII - Cahier des charges (FR).pdf` (p.1–12), `Training Camp XIII - Annexe (FR).pdf` (p.1–7), et décisions issues du brainstorm d'équipe.
> **Stack retenue** : Backend **FastAPI + SQLModel + PostgreSQL/pgvector** (`apps/api/`) · Frontend **React 19 + Vite + TanStack Query + React Router** (`apps/web/`) · IA Agentique **LangChain + LangGraph** · Notifications Email **SMTP + Mailpit (Docker)**.
> **Compagnon technique IA** : voir [architecture_agentic_ai.md](file:///C:/Users/hana9/.gemini/antigravity/brain/3f1aefec-7fc4-472d-ae38-13ef0362fee9/architecture_agentic_ai.md) pour le détail des choix Chatbot vs Workflow vs Agent, les diagrammes et le catalogue exact des tools.

---

## 1. Contexte Doxa & Cartographie des Problèmes (Audit Annexe → Solutions)

L'audit interne de Doxa décrit quatre dysfonctionnements majeurs : **informations dispersées**, **décisions mal documentées**, **coordination difficile entre équipes**, et **accès aux données confidentielles des candidats mal contrôlés**.

| Persona (Annexe) | Difficulté constatée dans le témoignage | Réponse directe dans notre solution | Priorité |
| :--- | :--- | :--- | :---: |
| **Nassim** — Responsable Commercial (p.3, 3 chargés de clientèle : 2 Oran, 1 Tlemcen) | Confusion entre demande *retournée pour précision* et demande *refusée* ; CRM formable vs expérience ; obligé d'appeler la RH pour suivre ; pense que son accord seul clôture le recrutement. | Statuts distincts `PRECISION_DEMANDEE` vs `REFUSEE` avec questions ciblées ; critères typés `INDISPENSABLE` vs `FORMABLE` et classés par priorité décroissante ; tableau de suivi temps réel ; **double validation obligatoire** DRH + Manager avant clôture. | **P0** |
| **Inès** — Recruteuse interne (p.4, 8 recrutements simultanés, 300 CV Data Analyst) | Fichiers Excel multiples ; recherche par mots-clés piégée par des *formations de 2 jours* (Power BI) au lieu de vrais projets bancaires ; motifs de rejet notés « quand elle a le temps » ; grilles d'évaluation hétérogènes difficiles à comparer. | Cockpit centralisé multi-offres ; **RAG sourcé sur CV** (citations exactes prouvant projet réel vs formation courte) ; **motif obligatoire** à chaque candidature écartée ; **grille d'évaluation structurée et versionnée** commune aux évaluateurs. | **P0** |
| **Samira** — DRH (p.5) | Besoin de vérifier la nécessité du recrutement ; insiste sur *maîtrisé dès l'arrivée vs formable* ; deux candidats évalués sur des critères différents suite à une modification de fiche en cours de campagne ; impossible de reconstituer un recrutement 6 mois après. | Validation préalable DRH avec motif ; **versioning immuable** (`v1`, `v2`…) de la fiche de poste et de la grille dès validation ; lien figé `grille_version_id` sur chaque évaluation + alerte si version divergente ; **journal d'audit immuable** (Timeline 6 mois+). | **P0** |
| **Mehdi** — Évaluateur opérationnel (p.6) | Désaccord avec le manager car ils n'évaluaient pas les mêmes compétences ; urgence client (5 entretiens annulés l'après-midi, 2 candidats venus pour rien) ; accès persistant aux CV d'une campagne de l'année passée. | Grille commune avec compétences explicitement assignées à Mehdi ; **chatbot IA de reprogrammation** + emails immédiats d'annulation/report ; **cloisonnement documentaire strict** (accès CV limité aux candidats assignés **et** pendant la fenêtre active uniquement, révocation automatique après soumission/clôture). | **P0** |
| **Sarah** — Candidate (p.7, 2 offres : Marketing Digital & Communication) | Quiproquo suite à sa demande de report au jeudi matin (rappelée comme absente) ; convocation sans précision du type d'entretien (RH, test, manager) empêchant sa préparation ; aucune nouvelle de la 2ᵉ candidature. | Espace Candidat **multi-candidatures** avec statut indépendant par offre ; fiche d'entretien complète (type, durée, lieu/lien, consignes de préparation) ; actions **Confirmer / Demander un report** ; **notifications email automatiques** synchronisées avec le vrai créneau. | **P0** |
| **Évaluateur interne** (CDC p.5 & p.11) | Doit désigner les bons évaluateurs selon les compétences, planifier sans conflit, gérer les désistements et préparer les évaluateurs opérationnels. | **Agent d'orchestration LangGraph** (compétences → évaluateurs → disponibilités → alternatives → validation humaine → génération de questions ciblées) + vue planning unifiée avec détection de conflits. | **P0** |

> [!IMPORTANT]
> **Rappel strict du hors périmètre (CDC p.7)** : Les CV sont déjà disponibles et associés aux offres. La **diffusion externe des offres** (publication LinkedIn/jobboards) et la **collecte publique des candidatures** sont **hors périmètre**. En revanche, la *proposition et validation interne de la stratégie de diffusion* (étape 4) reste bien modélisée dans le processus.

---

## 2. Périmètre Fonctionnel : 9 Étapes, Machine à États & 6 Espaces

### 2.1 Les 9 étapes du recrutement (CDC p.3–4)

| # | Étape | Acteur principal | Entrées | Sorties / Transition | Règles métier & Audit |
| :---: | :--- | :--- | :--- | :--- | :--- |
| **1** | Expression du besoin | Manager demandeur | Motif (départ / hausse / création), nb postes, lieux, missions, **critères département pondérés** (`INDISPENSABLE` / `FORMABLE` + rang décroissant) | Demande `EN_EXAMEN_DRH` | Champs obligatoires validés ; horodatage + auteur enregistrés dans `audit_logs`. |
| **2** | Examen et lancement | DRH | Demande soumise | `PRECISION_DEMANDEE` (retour manager avec questions), `REFUSEE` (motif obligatoire), ou `VALIDEE` (fiche `v1` figée) | Distinction explicite **retour ≠ refus**. La validation fige la version `v1` des critères. |
| **3** | Définition du profil | Recruteur interne | Demande validée (`v1`) | Offre d'emploi interne structurée (intitulé, missions, lieu, conditions, exigences héritées) | Liée à `fiche_version_id`. Aucune modification silencieuse de la grille sans créer `v2`. |
| **4** | Stratégie de recherche, canaux & cabinet | Recruteur interne + DRH | Offre rédigée (`v1`) | Canaux retenus (`DIFFUSION_INTERNE`, `PLATEFORME_EMPLOI`, `RESEAUX_PROFESSIONNELS`, `CABINET_SPECIALISE`) → validés par DRH ou retournés en `REVISION_STRATEGIE_DEMANDEE` → statut `OUVERTE_PRESELECTION` | Si `CABINET_SPECIALISE` est choisi : nom/type cabinet, motif de pénurie, délai/budget indicatif obligatoires. Publication externe hors périmètre (CDC p.7). |
| **5** | Réception des candidatures | Recruteur interne (CV seedés) | Dossiers associés à l'offre (CV PDF + lettre/diplômes) | Dossiers classés par offre avec métadonnée **`canal_source`** (`INTERNE` / `PLATEFORME` / `RESEAU_PRO` / `CABINET`) + **indexation RAG `pgvector`** | Extraction texte PDF + chunking + embedding liés à `offre_id`, `candidature_id` et `canal_source`. |
| **6** | Présélection | Recruteur interne (+ avis Manager optionnel) | Dossiers reçus + critères pondérés `v1` | `PRESELECTIONNEE` (passe à l'évaluation) ou `ECARTEE` | **Motif obligatoire** pour écarter une candidature. Appui **RAG sourcé** (preuves citées). |
| **7** | Évaluation des candidats | Évaluateur interne, Candidat, Évaluateurs opérationnels | Candidatures présélectionnées, grille `v1`, disponibilités | Créneaux confirmés ou choisis **parmi les plages proposées par le système** (**Email seul** + lien portail, **zéro saisie libre**), grilles remplies | **Accès CV révoqué** dès évaluation soumise ou campagne close. Chaque grille enregistre `grille_version_id`. |
| **8** | Synthèse des évaluations | Recruteur interne | Grilles remplies, résultats tests, remarques | Dossier comparatif transmis à la DRH et au Manager (`EN_DECISION_FINALE`) | Agrégation normalisée sur les critères de la même version ; signalement si versions différentes. |
| **9** | Décision finale | **DRH + Manager** (gouvernance complète + arbitrage DRH) | Dossier de synthèse + avis motivés (`RETENIR`, `NE_RETENIR_PERSONNE`, `COMPLEMENT_DEMANDE`) | **Cas 1** : double accord aligné (`DOUBLE_VALIDATION`) → clôture. **Cas 2** : désaccord (`DESACCORD_A_ARBITRER`) → la DRH choisit : complément, révision d'avis (historisée), ou décision seule DRH. **Cas 3** : décision seule DRH dès l'origine (`DRH_UNILATERAL_OVERRIDE`). | Aucun avis initial n'est écrasé (conservé dans `audit_logs`). **Motif d'arbitrage obligatoire** en cas de décision unilatérale DRH. Email de décision envoyé au candidat ; révocation finale des accès évaluateurs. |

### 2.2 Machine à états (statuts sans ambiguïté)

```mermaid
flowchart LR
    A["BROUILLON"] --> B["EN_EXAMEN_DRH"]
    B -->|"Precisions requises"| C["PRECISION_DEMANDEE"]
    C -->|"Manager complete"| B
    B -->|"Refus + motif"| R["REFUSEE (definitive)"]
    B -->|"Accord DRH (fige v1)"| D["OFFRE_EN_PREPARATION"]
    D --> E["STRATEGIE_A_VALIDER"]
    E -->|"DRH demande revision"| E2["REVISION_STRATEGIE_DEMANDEE"]
    E2 -->|"Recruteur ajuste canaux / cabinet"| E
    E -->|"DRH valide strategie"| F["OUVERTE_PRESELECTION"]
    F --> G["EN_EVALUATION"]
    G --> H["EN_SYNTHESE"]
    H --> I["EN_DECISION_FINALE"]
    I -->|"Avis divergents"| DIS["DESACCORD_A_ARBITRER"]
    DIS -->|"Revision avis (DRH ou Manager)"| I
    DIS -->|"Complement requis (DRH)"| G
    DIS -->|"Decision seule DRH + motif"| J["CLOTUREE_RETENUE"]
    DIS -->|"Decision seule DRH + motif"| K["CLOTUREE_SANS_SUITE"]
    I -->|"DRH demande complement"| G
    I -->|"Double accord ou decision seule DRH"| J
    I -->|"Double accord ou decision seule DRH"| K
```

> **Statuts distincts côté Candidature** (par offre, permettant à Sarah de suivre ses 2 candidatures séparément) : `RECUE` → `EN_ANALYSE` → `PRESELECTIONNEE` / `ECARTEE (motif)` → `ENTRETIEN_PLANIFIE` / `REPORT_A_TRAITER` / `REPROGRAMME` → `EVALUEE` → `EN_DECISION` → `RETENUE` / `NON_RETENUE`.

**Détail de l'Étape 4 — Canaux & Cabinet Spécialisé** :
- Le Recruteur sélectionne un ou plusieurs canaux (`DIFFUSION_INTERNE`, `PLATEFORME_EMPLOI`, `RESEAUX_PROFESSIONNELS`, `CABINET_SPECIALISE`) avec justification.
- Si `CABINET_SPECIALISE` est sélectionné (profil rare/pénurique, Annexe Inès p.4), un bloc conditionnel exige : *type/nom du cabinet*, *justification de la pénurie*, et *délai/budget indicatif*.
- La DRH valide ou renvoie en `REVISION_STRATEGIE_DEMANDEE` (ex. *privilégier interne + réseaux professionnels avant d'engager un cabinet*).
- Chaque candidature reçue conserve sa provenance `canal_source` pour mesurer l'efficacité des canaux et tracer le recours au cabinet dans l'audit.

**Détail de l'Étape 9 — Gouvernance de la Décision Finale** :
- Chaque décideur (DRH et Manager) soumet son avis motivé (`RETENIR`, `NE_RETENIR_PERSONNE`, `COMPLEMENT_DEMANDE`).
- **Cas 1 (`DOUBLE_VALIDATION`)** : DRH et Manager sont alignés → clôture immédiate par la DRH.
- **Cas 2 (`DESACCORD_A_ARBITRER`)** : en cas d'avis divergents, **la DRH** décide de la marche à suivre : (a) demander un complément d'évaluation, (b) permettre à l'un des deux acteurs de **changer d'avis** avec motif (l'avis initial reste intact dans `audit_logs`), ou (c) trancher unilatéralement (`DRH_UNILATERAL_OVERRIDE` + motif obligatoire).
- **Cas 3 (`DRH_UNILATERAL_OVERRIDE` direct)** : la DRH peut enregistrer une décision finale seule (ex. blocage budgétaire/conformité) avec **motif d'arbitrage obligatoire** distinctement taggé dans l'audit.

### 2.3 Les 6 Espaces distincts (CDC p.7)

| Espace | Rôle | Écrans principaux (MVP 1 journée) | Accès IA |
| :--- | :--- | :--- | :--- |
| **1. Manager** | Responsable demandeur (ex. Nassim) | Formulaire demande + **ordonnanceur de critères pondérés par département** ; Suivi de mes demandes (alertes `PRECISION_DEMANDEE`) ; Vue candidats présélectionnés (avis rapide) ; Avis & révision d'avis en décision finale. | **P1 uniquement** : Workflow contextuel d'aide à la formulation (sans chat libre). |
| **2. DRH** | Directrice RH (ex. Samira) | File d'examen des demandes (Valider / Demander précisions / Refuser) ; Validation stratégie de diffusion (**canaux & cabinet spécialisé** / demande de révision) ; Tableau de décision finale (comparatif, **désaccord, révision d'avis, arbitrage / décision seule DRH**) ; **Timeline d'audit immuable** par recrutement. | **P1 uniquement** : Workflow contextuel de synthèse comparative & alertes divergences (sans chat libre). |
| **3. Recruteur interne** | Pilotage opérationnel (ex. Inès) | Cockpit multi-offres ; Fiche offre + **stratégie canaux & cabinet spécialisé** ; Liste candidatures (recherche, tri, filtres, **`canal_source`**, score critères, présélection avec motif obligatoire) ; Synthèse évaluations → envoi DRH. | **P0 — Assistant IA (Chat + RAG sourcé sur CV + actions de suivi)** ; **P1** : aide choix canaux/cabinet. |
| **4. Évaluateur interne** | Coordinateur évaluation | Liste candidats présélectionnés ; Annuaire évaluateurs (compétences + disponibilités) ; Planning entretiens (conflits, désistements, plages proposées & reports `REPORT_A_TRAITER`) ; Affectation des grilles/compétences à évaluer. | **P0 — Assistant IA (Chatbot reprogrammation + Workflow-Guided Agent orchestration planning & questions)**. |
| **5. Évaluateur opérationnel** | Expert technique/métier (ex. Mehdi) | « Mes entretiens à venir » (uniquement ceux qui lui sont assignés) ; Accès CV sécurisé (**pendant la fenêtre active uniquement**) ; **Questions d'entretien suggérées par l'IA** ; Grille d'évaluation versionnée. | **P0 — Assistant IA (RAG scoped sur ses candidats assignés + aide grille/questions)**. |
| **6. Candidat** | Postulant (ex. Sarah) | « Mes candidatures » (statut clair et indépendant par offre) ; « Mes entretiens » (type RH/Tech/Manager, durée, lieu/lien, consignes de préparation) ; **Confirmer le créneau** ou **Choisir parmi les plages proposées** (issues des dispos réelles de l'évaluateur — **aucune modification libre**) / « Aucune plage ne convient » ; Historique des emails reçus. | **Aucun assistant IA** (espace strictement transactionnel, notifications par **email seul**). |

### 2.4 Architecture UX : Navigation Bar Dynamique + Workspace Chat-Centric

Pour allier l'expérience moderne **Chat-Centric** décidée par l'équipe et les exigences strictes du CDC (p.9 *navigation dynamique, formulaires, recherche/tri/pagination* + p.11 #2 *actions déjà disponibles dans l'interface*), la plateforme repose sur **un seul shell maître** :

```mermaid
flowchart LR
    SH["Shell unique Doxa"] --> NB["Navigation Bar dynamique (filtree par role et etape)"]
    NB --> WS1["3 Roles IA (Recruteur, Eval. int., Eval. ope.): Accueil Chat-Centric + cartes interactives"]
    NB --> WS2["Vues metier classiques (tableaux filtrables, formulaires, planning, CV, grilles)"]
    NB --> WS3["Manager, DRH, Candidat: Vues metier directes (sans chat libre inutile)"]
```

- **Recruteur interne, Évaluateur interne, Évaluateur opérationnel** *(les 3 acteurs IA du CDC p.11)* : arrivent sur un **Workspace Chat-Centric** central (fil conversationnel enrichi de **cartes métier interactives** : citations CV cliquables, carte *Approval* `Confirmer / Refuser` pour planning ou reprogrammation, carte de questions d'entretien, actions rapides). La **Navigation Bar** permet en 1 clic de basculer vers toutes les **vues métier structurées** (tableaux avec recherche/filtre/tri/pagination, stratégie canaux/cabinet, planning, viewer CV, grille d'évaluation).
- **Manager, DRH, Candidat** : utilisent la même **Navigation Bar dynamique** ouvrant directement leurs **vues métier dédiées** (ordonnanceur de critères pondérés, validation/décision finale + désaccord + Timeline audit, portail Candidat léger avec sélecteur de plages proposées ; boutons Workflow IA P1 intégrés pour Manager/DRH si activés).
- **Gain énorme pour les 2 UI/UX (travail à la main sur Figma)** : un seul gabarit maître (`Navigation Bar + Workspace central`) à décliner proprement avec des composants réutilisables, au lieu de concevoir 6 architectures d'écrans disparates.

#### Moteur de rendu UI déclaratif : **JSON Renderer** (Chat-Centric)

Pour éviter les murs de texte brut et interdire tout rendu HTML généré par le LLM (risque XSS), le Workspace Chat-Centric s'appuie sur un **JSON Renderer déclaratif** à liste blanche fermée (`apps/web/src/modules/assistant/renderer/JsonUiRenderer.tsx`) :

- **Contrat API unique (`message` + `ui_blocks[]`)** : LangGraph retourne un texte concis accompagné d'une liste typée de blocs UI (`{ type, props }`), validés par **Pydantic** côté Backend et par **Zod** côté Frontend (pattern `@json-render/react` ou registre React typé léger, sans sur-ingénierie en 1 journée).
- **Catalogue fermé (7 composants autorisés)** :

| `type` du bloc JSON | Usage dans le fil Chat-Centric | Interactions / Props clés |
| :--- | :--- | :--- |
| `rag_results_card` | Résultats de recherche sourcée sur CV (Inès, Éval. opé.) | Liste candidats retenus + section *mentions faibles écartées* + **badges de citation cliquables** ouvrant le CV. |
| `approval_card` | Porte humaine `interrupt()` (reprogrammation / planning) | Résumé des changements + boutons interactifs **`Confirmer` / `Refuser`** déclenchant `POST /approve`. |
| `schedule_table_card` | Planning proposé par l'agent & alternatives de conflit | Tableau créneaux, évaluateurs retenus, **2 à 4 plages proposées au candidat**. |
| `interview_questions_card` | Guide d'entretien post-validation (Éval. opé.) | Questions groupées par compétence (`TECHNIQUE` / `RAISONNEMENT` / `MISE_EN_SITUATION`) + extrait CV source. |
| `channel_strategy_card` *(P1)* | Recommandation canaux & cabinet spécialisé (Étape 4) | Canaux suggérés, flag `use_cabinet`, justification sourcée + bouton *« Pré-remplir la stratégie »*. |
| `status_alert_card` | États d'arrêt ETIC (`NOT_FOUND`, `MISSING_PARAMETER`, `FORBIDDEN`, `ESCALATED`) | Bandeau coloré explicite + raison vérifiée + action recommandée (compléter, escalader). |
| `run_log_drawer` | Observabilité transparente du run (`ai_run_logs`) | Tiroir dépliable discret *« Étapes exécutées »* (appels d'outils, statuts, latence). |

- **Sécurité & fallback** : tout bloc `type` inconnu ou non conforme au schéma Zod est ignoré et remplacé proprement par un rendu texte échappé — **aucun HTML arbitraire ni code exécutable ne vient jamais du LLM**.

---

## 3. Spécifications des Fonctionnalités Clés (Brainstorm + Règles d'Audit + CDC)

### 3.1 P0.1 — Critères pondérés par département & Versioning immuable
*(Issue du brainstorm + témoignages Nassim p.3 & Samira p.5)*

1. **Catalogue par département** : Chaque département (`Commercial`, `Tech & Data`, `Marketing & Communication`, etc.) expose un catalogue de critères réutilisables (ex. *Langues FR/EN*, *Outils CRM*, *Expérience secteur bancaire*, *Power BI*, *Architecture logicielle*). Le manager peut en ajouter ou en éditer dans sa demande.
2. **Double qualification obligatoire** :
   - **Catégorie** : `INDISPENSABLE` (*Must-have*, requis dès l'arrivée) ou `FORMABLE` (*Nice-to-have*, acquérable en interne).
   - **Priorité décroissante** : Le manager ordonne ses critères du **plus important (rang 1)** au **moins important (rang N)** (flèches Monter/Descendre ou drag-and-drop).
3. **Conversion automatique en poids sur 100%** (transparente et éditable) :
   - Formule par défaut basée sur le rang décroissant (`N` critères, rang `r` de `1` à `N`) : poids initial proportionnel à `(N + 1 - r)`, normalisé à **100%** (avec ajustement manuel libre par le manager tant que la somme vaut 100%).
   - Règle d'audit : la **score-card** de présélection affiche séparément le sous-score *Indispensables* et le sous-score *Formables*, afin qu'un excellent profil manquant d'un outil formable (comme le meilleur commercial de Nassim) ne soit jamais éliminé à l'aveugle.
4. **Versioning immuable (`v1`, `v2`…)** :
   - Dès validation DRH, la fiche de poste et sa grille de critères sont figées en `version = 1` (`locked_at` non nul).
   - Toute modification ultérieure crée une nouvelle version `version = 2` (jamais d'écrasement).
   - Chaque `Evaluation` stocke `grille_version_id`. En synthèse (étape 8) et décision finale (étape 9), si deux candidats d'une même offre n'ont pas été évalués sur la même version, un **bandeau d'alerte d'audit** s'affiche explicitement pour Inès et Samira.

### 3.2 P0.2 — Cloisonnement documentaire strict (Moindre privilège)
*(Issue du brainstorm + témoignage Mehdi p.6)*

| Ressource | DRH | Manager | Recruteur | Évaluateur interne | Évaluateur opérationnel | Candidat |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| Demandes & fiches de poste | Toutes | Les siennes | Validées | Validées (en éval.) | Assignées (en éval.) | Offre postulée (résumé) |
| CV & pièces du dossier | Tous (lecture) | Présélectionnés de son équipe | Toutes offres actives | Présélectionnés | **Uniquement assignés ET fenêtre active** | Ses propres pièces |
| Chunks RAG (`pgvector`) | Non exposé chat | Non exposé chat | Offres actives | Présélectionnés | **Même filtre SQL strict que l'API CV** | Aucun |
| Grilles d'évaluation | Toutes | Candidats en décision | Synthèse de ses offres | Suivi complétude | **Uniquement sa propre grille** | Aucune |
| Journal d'audit | Complet | Ses demandes | Ses offres | Ses campagnes | Aucun | Historique de ses statuts |

**Règle de révocation automatique (anti-faille Mehdi)** : L'endpoint `GET /api/documents/{id}/download` et le retriever RAG vérifient en temps réel la condition :
- `evaluation_assignment.evaluator_id == current_user.id`
- ET `evaluation_assignment.status IN ('ASSIGNEE', 'EN_COURS')`
- ET `entretien.statut NOT IN ('ANNULE')`
- ET `campagne.statut NOT IN ('CLOTUREE_RETENUE', 'CLOTUREE_SANS_SUITE', 'REFUSEE')`.

Dès que Mehdi soumet son évaluation ou que la campagne est clôturée, l'accès HTTP renvoie `403 Forbidden` (avec trace dans `audit_logs`) et le RAG retourne zéro chunk pour ces anciens dossiers.

### 3.3 P0.3 — Système de Notifications Email Seul & Choix de Plages (Option B)
*(Issue du brainstorm + témoignages Sarah p.7 & Mehdi p.6 — **canal Candidat = Email seul**)*

> **Règle métier verrouillée (Option B — Zéro édition libre)** : Le candidat **n'a pas le droit de saisir ni de modifier librement un créneau**. Depuis le **portail Candidat** ou le **lien direct sécurisé dans l'email**, il peut uniquement : (1) **Confirmer** le créneau principal, (2) **Sélectionner une autre plage** parmi **2 à 4 créneaux libres** calculés automatiquement à partir des disponibilités réelles de l'évaluateur, ou (3) cliquer **« Aucune plage ne convient »** (statut `REPORT_A_TRAITER` qui alerte l'Évaluateur interne).

| Événement déclencheur | Destinataire | Contenu obligatoire de l'email |
| :--- | :--- | :--- |
| **Convocation entretien** | Candidat (+ copie évaluateur) | Titre offre, **type d'entretien** (RH / Technique / Manager / Test), durée, lieu ou lien visio, **consignes de préparation**, lien direct sécurisé vers le portail permettant de **Confirmer ou choisir une autre plage proposée**. |
| **Confirmation de créneau** | Candidat + Évaluateur | Récapitulatif date/heure unique validée (source de vérité unique). |
| **Changement de plage / Report traité** | Candidat + Évaluateur | Annulation explicite de l'ancien créneau (**plus jamais de quiproquo comme Sarah**) + confirmation de la nouvelle plage choisie. |
| **Désistement évaluateur / Urgence** | Candidats concernés + Évaluateur interne | Alerte immédiate d'annulation/report du créneau (évite aux candidats de se déplacer pour rien comme dans le cas de Mehdi) + **nouvelles plages proposées** calculées selon les dispos des évaluateurs de remplacement. |
| **Changement d'étape / Décision finale** | Candidat | Nom explicite de l'offre concernée (indispensable pour les multi-candidatures) + nouveau statut (présélectionné, non retenu, retenu). |

**Architecture technique** : Module `modules/notifications/` utilisant **SMTP standard** (`smtplib` / `aiosmtplib` asynchrone) branché sur **Mailpit** dans `docker-compose.yml` (UI web Mailpit sur `:8025` pour montrer au jury la réception réelle des emails en direct pendant la démo). En production, il suffit de changer les variables `.env` (`SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`) vers Resend / Gmail / Brevo. Chaque email envoyé est aussi journalisé dans la table `notifications` (idempotent, horodaté, statut `SENT` / `FAILED`).

### 3.4 P0.4 — Traçabilité & Journal d'audit immuable
*(Témoignages Samira p.5 & Inès p.4)*

- **Motif obligatoire** validé côté Backend (et affiché en champ requis côté Frontend) pour : `REFUSEE`, `PRECISION_DEMANDEE`, `REVISION_STRATEGIE_DEMANDEE`, `ECARTEE`, `COMPLEMENT_DEMANDE`, `CLOTUREE_SANS_SUITE`, `DRH_UNILATERAL_OVERRIDE`, `ANNULE` (entretien), ainsi que tout **changement d'avis** DRH ou Manager.
- **Historisation des avis en décision finale** : lorsqu'un acteur change d'avis après un désaccord, son avis précédent n'est jamais écrasé ; une nouvelle entrée est ajoutée avec `revision_number` et motif obligatoire.
- **Table `audit_logs`** (append-only : aucune route `PUT`/`DELETE`) enregistrant : `id`, `demande_id`, `entity_type`, `entity_id`, `action`, `actor_id`, `actor_role`, `old_status`, `new_status`, `decision_mode` (`DOUBLE_VALIDATION` / `DRH_UNILATERAL_OVERRIDE`), `motif`, `fiche_version_id`, `metadata_json`, `created_at`.
- **Vue DRH « Historique d'audit »** : Timeline chronologique filtrable permettant de reconstituer en 10 secondes n'importe quel recrutement vieux de 6 mois (qui a validé quoi, sur quelle version de fiche, pourquoi un candidat a été écarté, quel email a été envoyé, et quel run IA a été validé).

### 3.5 P0.5 — Implémentation des Exigences IA Agentique (CDC p.11)

Le CDC p.11 impose un **assistant IA** accompagnant le **Recruteur interne**, l'**Évaluateur interne** et les **Évaluateurs opérationnels**, respectant leurs rôles et droits d'accès, autour de **3 piliers obligatoires** (détaillés techniquement avec LangChain/LangGraph et diagrammes dans [architecture_agentic_ai.md](file:///C:/Users/hana9/.gemini/antigravity/brain/3f1aefec-7fc4-472d-ae38-13ef0362fee9/architecture_agentic_ai.md)) :

1. **Système RAG sourcé** (*Workflow déterministe LangGraph*) :
   - Interroge les CV et fiches de poste stockés dans `pgvector`, **pré-filtrés par permissions** selon le rôle de l'utilisateur connecté.
   - Retourne des réponses structurées (`status`, `reason`, `sources`) avec **citations exactes** (nom du fichier, page/chunk, extrait) et distingue explicitement *expérience projet réelle* vs *simple formation courte* (cas Data Analyst banque / Power BI d'Inès). Si aucun passage pertinent n'existe, l'assistant répond explicitement `NOT_FOUND` sans inventer.
2. **Chatbot d'automatisation d'actions existantes** (*Chatbot + Workflow LangGraph avec `interrupt()`*) :
   - Permet de déclencher en langage naturel des actions déjà présentes dans l'UI (ex. reprogrammer les entretiens après le désistement d'un évaluateur).
   - Collecte les informations manquantes (qui, date, offre), appelle les endpoints de lecture pour vérifier les disponibilités, affiche un **récapitulatif clair** et exige une **confirmation humaine explicite (`Approval`)** avant toute écriture en base ou envoi d'email.
3. **Orchestration agentique** (*Agent borné LangGraph + sous-workflow de génération de questions*) :
   - Sur demande de l'évaluateur interne (*« Organise les entretiens des candidats présélectionnés pour le poste Data Analyst »*), l'agent : (a) identifie les compétences `INDISPENSABLE` / `FORMABLE` de la grille active, (b) recherche les évaluateurs compétents, (c) consulte leurs disponibilités et détecte les conflits, (d) **adapte son plan et recherche une alternative** en cas d'indisponibilité (ou escalade avec le log complet si aucune solution n'existe), (e) soumet le planning à **validation humaine**, puis (f) une fois validé, crée les entretiens, notifie les candidats par email et génère pour chaque évaluateur opérationnel une liste de **questions d'entretien ciblées** selon son périmètre de compétences et le CV du candidat.

### 3.6 P1 — Pistes d'innovation bonus (CDC p.8 — Go/No-Go à H6.5)

> Les **pistes 2 et 3** du CDC p.8 sont déjà couvertes en **P0** par le RAG et l'orchestration/reprogrammation. Les pistes **1 et 4** sont des **valeurs ajoutées P1** activées uniquement si le socle P0 est vert à **H6.5** :

- **P1.1 — Piste 1 (Manager : « développeur polyvalent »)** : Bouton *« Structurer ma demande avec l'IA »* dans le formulaire Manager → transforme une phrase vague en proposition de missions + critères classés `INDISPENSABLE` vs `FORMABLE` + ordre de priorité suggéré. Le manager reste maître de modifier et valider.
- **P1.2 — Piste 4 (DRH : avis divergents Manager vs Évaluateur)** : Panneau *« Synthèse & points de vigilance »* dans la vue Décision Finale DRH → agrège toutes les grilles soumises + l'avis du manager, repère automatiquement les écarts (ex. note haute vs avis défavorable sur des compétences différentes comme Mehdi/Manager) et liste les points à vérifier avant décision.

---

## 4. Livrables & Plan de Travail par Binôme (8 personnes · Format 1 Journée / 10h)

### 4.1 Jalons de synchronisation inter-binômes

```mermaid
flowchart LR
    H0["H0 - Kickoff & Branches"] --> H15["H1.5 - Contrat OpenAPI + Schema DB figes"]
    H0 --> H2["H2 - Mini Design System Figma (UI/UX)"]
    H15 --> H4["H4 - Backend CRUD + Auth + Audit prets"]
    H2 --> H4F["H4 - UI 6 espaces cables aux API"]
    H15 --> H4A["H4 - RAG + Tools LangGraph prets"]
    H4 --> H6["H6 - Integration Front + Agentic + Mailpit"]
    H4F --> H6
    H4A --> H6
    H6 --> H65{"H6.5 - P0 Vert ?"}
    H65 -->|"Oui"| H75["H7.5 - Bonus P1 (Manager/DRH)"]
    H65 -->|"Non"| H75F["H7.5 - Stabilization P0"]
    H75 --> H8["H8 - Gel code + Seed Annexe + Dry Run"]
    H75F --> H8
    H8 --> H10["H10 - Repetition Demo & Soutenance"]
```

---

### 4.2 Binôme UI/UX (2 personnes — travail **à la main** sur Figma)

> [!TIP]
> **Protocole anti-goulot UI/UX** : Comme les 2 UI/UX travaillent manuellement pendant que les 6 développeurs avancent avec des agents IA, le Frontend **ne doit pas attendre** la fin de Figma. Les UI/UX livrent d'abord à **H2** un *Mini Design System + 2 écrans phares* ; le Frontend démarre dès **H0** sur les contrats API et applique les tokens/composants au fil de l'eau.

- **(1) Livrables obligatoires selon le Cahier des Charges (p.9)** :
  - Toutes les interfaces requises pour digitaliser les 9 étapes et les **6 espaces** organisés en pages/sections Figma distinctes.
  - **États d'interface complets et cas particuliers** : absence de résultats (*empty state*), chargement, erreur, **demande incomplète / retournée (`PRECISION_DEMANDEE`)**, **conflit de planning**, désistement évaluateur, modification/versioning de fiche, refus avec motif obligatoire.
  - **Prototype interactif Figma** parcourant le flux principal + les interactions entre acteurs + les fonctionnalités IA (RAG avec citations, carte de confirmation chatbot, proposition de planning + questions d'entretien).
  - Utilisation rigoureuse des **composants, instances, variantes et états** (Design System).
- **(2) Valeurs ajoutées gagnantes** :
  - *Composants visuels signatures* : **Shell maître `Navigation Bar + Workspace Chat-Centric`**, les **7 cartes exactes du catalogue JSON Renderer** (Preuve RAG citée, Carte *Approval* planning/reprogrammation, Tableau planning, Guide questions d'entretien, Alerte d'état, Tiroir log de run, Carte stratégie canaux P1 — avec variantes et états), Carte « Critères pondérés & Indispensable/Formable » (drag/ordre décroissant) et Timeline d'audit DRH visuelle.
  - Flow Figma interactif de la démo *« Sarah (report entretien) → Mehdi (désistement) → Inès (reprogrammation IA) »* identique au produit codé.
- **(3) Découpage & Planning (10h)** :
  - **UI/UX A (Design System & Espaces Décideurs/Candidat)** : H0–H2 Tokens (couleurs, typo, spacing, badges statuts), **Navigation Bar dynamique**, boutons, inputs, tableaux, cartes, modales → H2–H5 Espaces Manager (ordonnanceur critères + révision d'avis), DRH (stratégie canaux/cabinet, désaccord/arbitrage/décision seule + audit), Candidat (multi-candidatures + **sélecteur de plages proposées**, zéro saisie libre + lien email) → H5–H8 États vides/erreurs/conflits & polish.
  - **UI/UX B (Espaces Opérationnels & Expérience Chat-Centric)** : H0–H2 Wireframes des 2 écrans vitrines (**Workspace Chat-Centric + cartes IA** du Recruteur/Évaluateur interne, Planning Évaluateur interne) → H2–H5 Vues métier Recruteur, Évaluateur interne, Évaluateur opérationnel (grille + questions IA) → H5–H8 Prototypage interactif Figma + support visuel pour le pitch jury.

---

### 4.3 Binôme Frontend (2 personnes — avec agents IA)

- **(1) Livrables obligatoires selon le Cahier des Charges (p.9)** :
  - Développement modulaire des **6 espaces** (`apps/web/src/modules/...`) avec composants réutilisables fidèles aux tokens/composants Figma.
  - **Navigation, données et actions dynamiques** selon le rôle connecté et l'état exact du recrutement.
  - **Formulaires métier** avec validation (`zod` + React Hook Form ou natif structuré), champs conditionnels (ex. motif obligatoire si refus/écartement, questions ciblées si `PRECISION_DEMANDEE`), gestion des erreurs.
  - **Recherche, filtrage, tri et pagination** sur les listes d'offres, demandes et candidatures (scénario 300 CV).
  - Communication API (`@tanstack/react-query` + client HTTP existant), gestion d'état et invalidation/rafraîchissement automatique après chaque action.
  - **Interface responsive** + gestion propre des états *loading*, *error* et *empty state*.
- **(2) Valeurs ajoutées gagnantes** :
  - **Sélecteur de persona démo** discret (en mode dev/démo uniquement, via vrais tokens JWT) pour switcher instantanément entre *Nassim, Samira, Inès, Évaluateur interne, Mehdi, Sarah* devant le jury.
  - **Workspace Chat-Centric + JSON Renderer déclaratif (`JsonUiRenderer.tsx`)** : rendu dynamique et sécurisé (registre fermé + schémas **Zod**) des 7 blocs `ui_blocks[]` renvoyés par LangGraph (`rag_results_card`, `approval_card`, `schedule_table_card`, `interview_questions_card`, `channel_strategy_card`, `status_alert_card`, `run_log_drawer`) avec fallback texte sûr.
  - **Ordonnanceur interactif de critères** (rang décroissant + poids auto-calculés sur 100% + bascule `INDISPENSABLE` / `FORMABLE`).
  - Lien/aperçu rapide vers la boîte **Mailpit** pendant la soutenance.
- **(3) Découpage & Planning (10h)** :
  - **Frontend A (Socle, Manager, DRH, Candidat)** : H0–H1.5 Auth, AppShell (**Navigation Bar dynamique** RBAC), composants partagés, Design tokens → H1.5–H4 Espaces Manager (ordonnanceur critères + avis/révision), DRH (file validation, stratégie canaux/cabinet, décision finale avec désaccord/révision/arbitrage unilatéral DRH, Timeline audit) → H4–H6 Espace Candidat (multi-candidatures, fiche entretien, confirmation ou **sélecteur de plages proposées** sans saisie libre + lien email sécurisé) → H6–H8 Polish responsive + P1 (si Go).
  - **Frontend B (Recruteur, Évaluateurs & Workspace Chat-Centric)** : H0–H1.5 Tables génériques (filtre/tri/pagination), viewer document CV → H1.5–H4 Vues métier Recruteur (stratégie canaux & cabinet conditionnel, `canal_source`, présélection + motif obligatoire + scoring critères), Évaluateur interne (planning + conflits + `REPORT_A_TRAITER`), Évaluateur opérationnel (grille versionnée) → H4–H6 **Workspace Chat-Centric + `JsonUiRenderer.tsx` (Zod + 7 cartes du catalogue)** (streaming/états, citations RAG cliquables, cartes Approval `interrupt`, questions d'entretien, tiroir `run_log_drawer`) → H6–H8 Polish états vides/erreurs + P1 (si Go).

---

### 4.4 Binôme Backend (2 personnes — avec agents IA)

- **(1) Livrables obligatoires selon le Cahier des Charges (p.10)** :
  - **Modèle de données complet** reliant : `users`, `departments`, `criteria_catalog`, `demandes`, `fiche_versions` (immuables), `demande_criteria`, `offres`, `diffusion_strategies` (canaux multiples + détails cabinet spécialisé + `REVISION_STRATEGIE_DEMANDEE`), `candidatures` (avec `canal_source`), `documents`, `entretiens` (`proposed_slots`), `availability_slots`, `evaluation_assignments`, `evaluations` (liées à `grille_version_id`), `decisions` (avis Manager/DRH historisés, désaccord, `decision_mode`: `DOUBLE_VALIDATION` / `DRH_UNILATERAL_OVERRIDE`), `notifications`, `audit_logs`, `ai_run_logs`.
  - **Authentification JWT & contrôle d'accès strict (RBAC + ABAC)** sur chaque dossier, document et action (notamment la **révocation dynamique côté évaluateur opérationnel** et le **token signé** des liens email Candidat).
  - **Machine à états stricte** (transitions validées côté serveur, motif obligatoire sur refus/écartement/révision/arbitrage unilatéral DRH, distinction `PRECISION_DEMANDEE` ≠ `REFUSEE`, et **endpoint de plages proposées** interdisant toute saisie libre côté candidat).
  - **Stockage, recherche et consultation sécurisée des documents** (PDF + métadonnées).
  - **API REST documentées (OpenAPI)** pour les binômes Frontend **et** services métier propres appelés par les *tools* du binôme IA Agentique.
- **(2) Valeurs ajoutées gagnantes** :
  - **Service Email SMTP + Mailpit** dans `docker-compose.yml` déclenché automatiquement sur chaque événement d'entretien/statut + journalisé en base.
  - **Versioning immuable** automatique des fiches/grilles + détection automatique des évaluations faites sur des versions différentes.
  - **Calcul déterministe du score critères** (sous-score *Indispensables* / sous-score *Formables* / total pondéré) sans dépendance au LLM.
  - **Script de seed riche calqué sur l'Annexe** (prêt pour la démo jury dès H5).
- **(3) Découpage & Planning (10h)** :
  - **Backend A (Core, Auth, Demandes, Offres, Audit, Decisions)** : H0–H1.5 Modèles SQLModel + migrations Alembic + contrat OpenAPI figé (avec B et IA) → H1.5–H4 Modules `auth`, `organisation`, `demandes` (critères pondérés + versioning `v1`/`v2`), `offres`, `decisions` (double accord), `audit` (append-only) → H4–H6 Endpoints de synthèse & détection de divergences de version + tests → H6–H8 Seed complet Annexe + sécurité RBAC.
  - **Backend B (Candidatures, Documents, Entretiens, Évaluations, Mailpit)** : H0–H1.5 Ajout service **Mailpit** dans `docker-compose.yml` + modèles `candidatures`/`documents`/`entretiens`/`evaluations` → H1.5–H4 Modules `candidatures` (filtres/tri/pagination/score), `documents` (upload/serve sécurisé + révocation évaluateur), `entretiens` (créneaux, conflits, désistement, report), `evaluations` (grilles versionnées), `notifications` (SMTP Mailpit) → H4–H6 Couche `service.py` propre exposée au binôme IA Agentique → H6–H8 Tests d'intégration (dont 403 révocation Mehdi) + seed CV PDF réels.

---

### 4.5 Binôme IA Agentique (2 personnes — avec agents IA)

*(Détail complet, diagrammes Mermaid et mapping formation ETIC dans [architecture_agentic_ai.md](file:///C:/Users/hana9/.gemini/antigravity/brain/3f1aefec-7fc4-472d-ae38-13ef0362fee9/architecture_agentic_ai.md))*

- **(1) Livrables obligatoires selon le Cahier des Charges (p.11)** :
  - **Système RAG sourcé** (`pgvector` + pré-filtrage RBAC/ABAC + citations vérifiées + gestion explicite du cas vide).
  - **Chatbot d'automatisation d'actions** (collecte paramètres manquants + confirmation humaine `interrupt()` avant toute écriture/email, scénario désistement évaluateur).
  - **Orchestration agentique** (identification compétences → évaluateurs compétents → disponibilités → recherche d'alternatives en cas d'indisponibilité → validation humaine → génération de questions d'entretien pour l'évaluateur opérationnel).
  - Comportement et outils **strictement adaptés au rôle** (Recruteur interne, Évaluateur interne, Évaluateur opérationnel).
- **(2) Valeurs ajoutées gagnantes** :
  - **Garde-fous d'ingénierie issus des slides ETIC** : validation Pydantic + *content/grounding check* Python (vérifie que chaque ID/citation vient d'un outil réellement retourné), séparation `read` vs `act`, escalade avec **log complet** si aucune alternative n'existe.
  - **Contrat de réponse `ui_blocks[]` pour le JSON Renderer** : chaque graphe renvoie ses sorties Pydantic mappées sur les 7 types de cartes autorisés (zéro HTML généré par le LLM).
  - **Log de run observable** persisté en base (`ai_run_logs`) et affichable dans l'UI devant le jury pour prouver le sérieux de l'architecture.
  - **Suite de 6 tests d'évaluation (Eval Suite)** calqués sur les pièges de l'Annexe (Power BI 2 jours vs banque, recherche vide, accès refusé Mehdi, reprogrammation + Approval, indisponibilité → Escalation, questions post-validation).
  - **Bonus P1** (si Go à H6.5) : Workflow Aide Manager + Workflow Synthèse & Divergences DRH.
- **(3) Découpage & Planning (10h)** :
  - **IA A (RAG, Ingestion, Context & Sécurité)** : H0–H1.5 Contrats `AgentUserContext` + `schemas.py` + `guards.py` + `logging_service.py` → H1.5–H4 Ingestion PDF `pypdf` + chunking + embeddings `pgvector` (avec métadonnées RBAC) + `rag_workflow.py` (citations + content check + `NOT_FOUND`) → H4–H6 `router_graph.py` + `questions_workflow.py` + tests Eval Suite (Inès & Mehdi) → H6–H8 Integration UI + P1 (si Go).
  - **IA B (Tools, Chatbot Reprogrammation & Agent Orchestration)** : H0–H1.5 Définition `tools/read_tools.py` et `tools/act_tools.py` branchés sur les services Backend (mocks temporaires jusqu'à H4) → H1.5–H4 `reschedule_workflow.py` (Chatbot + `interrupt()` Approval) + `scheduling_agent.py` (Agent borné max 6 étapes + recherche alternatives + Escalation) → H4–H6 Checkpointer (`PostgresSaver` ou fallback propre), branchement réel sur les services Backend & Mailpit → H6–H8 Eval Suite complète + répétition démo live.

---

## 5. Jeu de Données de Démo (Seed calqué sur l'Annexe)

Pour maximiser l'impact devant le jury, le script de seed (`seed_demo.py`) charge dès H5 :

1. **Offre 1 — Chargé de Clientèle (Commercial · Oran x2 / Tlemcen x1)** — *Nassim* :
   - Demande en statut `PRECISION_DEMANDEE` (pour montrer que Nassim comprend que ce n'est *pas* un refus) + grille pondérée (`Maîtrise FR/EN` Indispensable rang 1, `Expérience commerciale` Formable/ajustable, `Outils CRM` Formable rang 3).
2. **Offre 2 — Analyste de Données (Tech & Data)** — *Inès* :
   - **15–20 CV PDF texte réalistes** incluant explicitement :
     - 3 candidats avec **vrais projets d'analyse de données dans le secteur bancaire + Power BI en production**,
     - 3 candidats pièges ayant seulement suivi une **« formation Power BI de 2 jours »** sans expérience bancaire,
     - plusieurs profils hors sujet (pour tester le cas `NOT_FOUND` du RAG).
   - **5 entretiens planifiés mardi après-midi avec Mehdi** (pour déclencher son *désistement d'urgence* en live) + 2 autres évaluateurs compétents (un disponible, un partiellement libre) pour démontrer le recalcul d'alternatives par l'agent.
3. **Offres 3 & 4 — Marketing Digital & Communication** — *Sarah* :
   - Double candidature de Sarah (statuts distincts : une *en cours d'évaluation*, une *en entretien avec demande de report au jeudi 10h* pour montrer le flux Candidat + email Mailpit clair).
4. **Dossier d'audit historique (clôturé il y a 6 mois)** — *Samira & Mehdi* :
   - Campagne `CLOTUREE_RETENUE` à laquelle Mehdi avait participé : sert à prouver devant le jury en direct que **Mehdi reçoit `403 Forbidden`** s'il tente d'ouvrir un ancien CV ou de l'interroger via le RAG, tandis que **Samira** reconstitue toute la timeline en 1 clic (incluant une `v1` vs `v2` de fiche de poste).

---

## 6. Décisions Actées & Arbitrages Ouverts

### 6.1 Décisions actées par l'équipe

| Décision | Choix validé | Détails d'application |
| :--- | :--- | :--- |
| **Architecture UI** | **Navigation Bar dynamique + Workspace Chat-Centric + JSON Renderer (whitelist Zod/React)** | Accueil chat-centric avec **JSON Renderer déclaratif** (7 blocs `ui_blocks[]` validés Pydantic/Zod, zéro HTML LLM) pour Recruteur, Évaluateur interne et Évaluateur opérationnel ; vues métier complètes accessibles via la Navigation Bar (conformité CDC p.9 & p.11 #2). |
| **Gouvernance Décision Finale (Étape 9)** | **Accord + Désaccord + Révision d'avis + Décision seule DRH** | La DRH arbitre tout désaccord (demande complément, révision d'avis historisée ou `DRH_UNILATERAL_OVERRIDE` avec motif obligatoire) et peut décider seule si nécessaire. |
| **Stratégie de recherche (Étape 4)** | **Canaux multiples + Cabinet spécialisé tracés** | Recruteur propose (`INTERNE`, `PLATEFORME`, `RESEAU_PRO`, `CABINET`), DRH valide ou demande révision (`REVISION_STRATEGIE_DEMANDEE`) ; chaque CV porte `canal_source`. |
| **Canal de notification Candidat** | **Email seul** (+ lien portail léger) | SMTP + Mailpit (Docker) en démo live ; zéro SMS/push. |
| **Gestion des créneaux Candidat** | **Option B — Plages proposées uniquement** | Le candidat confirme ou choisit parmi **2 à 4 plages libres** issues des disponibilités de l'évaluateur (via portail ou lien email) ; **interdiction totale d'édition libre** (fallback « Aucune plage ne convient » → `REPORT_A_TRAITER`). |
| **Checkpointer LangGraph (`interrupt`)** | **Option A — `MemorySaver`** *(à confirmer)* | Retenu pour la vélocité 1 journée (sans migration extra `langgraph-checkpoint-postgres`). Note : un redémarrage API efface les threads en cours ; ne pas redémarrer pendant la démo. |

### 6.2 Arbitrages techniques restants à confirmer

| Décision | Options envisagées | Recommandation Hackathon (1 jour) | Impact / Risque |
| :--- | :--- | :--- | :--- |
| **1. Authentification & mode démo** | A) Login JWT classique uniquement · B) Login JWT complet **+** barre discrète « Changer de persona (Démo) » appelant `/auth/demo-login` | **Option B** (protégée par `DEMO_MODE=true` dans `.env`) | Zéro perte de temps en soutenance tout en gardant un vrai JWT + RBAC strict. |
| **2. Score de présélection** | A) Note globale donnée par un LLM · B) **Formule déterministe** basée sur les critères pondérés du manager + preuves RAG citées séparément | **Option B** (aligné slides ETIC : *l'app décide, le LLM cite*) | Transparent, explicable, zéro biais opaque devant le jury. |
| **3. Fournisseur LLM & Embeddings** | A) Ollama local · B) API Cloud (OpenAI / Gemini / Groq) avec interface `get_llm()` centralisée | **Option B** (API Cloud rapide pour la démo + clé `.env` unique partagée ; modèle rapide type *mini/flash* pour routage, modèle plus capable pour orchestration) | Latence faible en démo live et qualité fiable de *tool calling*. |
| **4. Ingestion des CV** | A) OCR complet (Tesseract/Vision) · B) PDF texte natifs (`pypdf`) seedés proprement | **Option B** (`pypdf` + chunking par section) | Fiable à 100% en 1 journée ; pas de dépendance système lourde. |
| **5. Règle Go/No-Go pour Bonus P1** | A) Démarrer P1 en parallèle · B) **Gel strict jusqu'à H6.5** (P1 codé seulement si les 9 étapes + 3 piliers IA + Mailpit + Seed passent) | **Option B** | Garantit un P0 irréprochable plutôt que 5 fonctionnalités à moitié cassées. |

---

## 7. Scénario de Démo Jury (5 minutes — Fil rouge gagnant)

1. **Samira (DRH) & Nassim (Manager)** *(45 s)* : Demande Commerciale avec critères pondérés `INDISPENSABLE` / `FORMABLE` en ordre décroissant ; distinction `PRECISION_DEMANDEE` ≠ `REFUSEE` ; versioning immuable `v1` ; stratégie canaux + **cabinet spécialisé** validée par DRH.
2. **Inès (Recruteuse — RAG sourcé)** *(1 min)* : Question sur les CV Data Analyst *« projets bancaires + Power BI »* → citations exactes + provenance `canal_source`, **piège "formation 2 jours" écarté**, puis question hors sujet → `NOT_FOUND` honnête sans hallucination.
3. **Évaluateur interne (Workflow-Guided Agent + Approval)** *(1 min 15)* : Demande d'organiser les entretiens → le nœud agent détecte un conflit, trouve une alternative, demande **validation humaine**, envoie les **emails Mailpit** (visibles en direct avec **plages proposées**), puis génère les **questions ciblées** pour l'évaluateur.
4. **Mehdi (Désistement + Cloisonnement)** *(1 min)* : Chatbot de reprogrammation → `interrupt()` Approval → emails d'annulation/report immédiats → preuve `403 Forbidden` de Mehdi sur un ancien dossier (clôturé il y a 6 mois) et dans le RAG.
5. **Sarah (Candidate) & Samira (Désaccord / Arbitrage DRH + Audit)** *(1 min)* : Suivi multi-candidatures de Sarah + **Email seul** avec lien sécurisé permettant de **choisir parmi les plages proposées** (sans saisie libre) ; démonstration d'un **désaccord Manager vs DRH** résolu (révision d'avis ou décision seule DRH motivée) et affichage de la **Timeline d'audit complète**.
