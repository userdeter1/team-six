# Spécification : plateforme de recrutement Doxa

Source de vérité du projet. Toute évolution passe par une pull request sur ce fichier.

## Project Facts

- **Stack :**
  - API : Python 3.12, FastAPI, SQLModel (SQLAlchemy 2), Alembic, psycopg 3, pydantic-settings. Gestionnaire : uv.
  - Base : PostgreSQL 17 + pgvector 0.8 (image `pgvector/pgvector:0.8.1-pg17`).
  - Web : Node 24, React 19, TypeScript 6, Vite 8, React Router 8, TanStack Query 5, zod 4. Gestionnaire : npm.
  - IA (à installer dans la phase qui l'utilise) : LangGraph pour l'orchestration, LangChain uniquement pour les modèles, `@tool` et les sorties structurées.
  - Qualité : ruff, mypy strict, pytest (API) ; ESLint strict typé, Prettier, Vitest, Testing Library (web).
- **Architecture :** monorepo, monolithe modulaire. Une API découpée en modules métier (`auth`, `organisation`, `demandes`, `offres`, `candidatures`, `documents`, `entretiens`, `evaluations`, `decisions`, `notifications`, `audit`, `assistant`), un front SPA dont les modules reprennent ce découpage. Un module n'importe jamais les modèles d'un autre : il passe par son service.
- **Language & Layout :** interface en français, LTR. Police et système visuel définis par le binôme UI/UX.
- **Platform :** application web (navigateur desktop en priorité). PostgreSQL et Mailpit dans Docker Compose ; API et front en natif pour le développement. Images Docker de production pour l'API (Python slim, non-root) et le front (nginx non privilégié), publiées sur GHCR.
- **Performance targets :** voir la section Performance (à confirmer avec le reste du grill).
- **Mode :** collaborative
- **Constraints :**
  - Hackathon de 2 à 3 jours, 8 personnes : 2 frontend, 2 backend, 2 IA agentique (avec agents IA), 2 UI/UX (à la main).
  - Jury sur dossier : le cahier des charges et les supports de formation (backend sessions 1 et 2, IA agentique sessions 1, 2A et 2B) sont suivis à la lettre.
  - Les CV existent déjà et sont rattachés aux offres : la diffusion externe et la collecte des candidatures sont hors périmètre.
  - L'assistant IA cible le recruteur, l'évaluateur interne et les évaluateurs opérationnels.
  - Aucune donnée de candidat envoyée à un service de trace externe : les traces IA vont dans la table `ia_trace`.

## Contexte

Doxa veut digitaliser son processus de recrutement en 9 étapes, de l'expression du besoin par le manager jusqu'à la décision finale. Le cahier des charges impose six espaces distincts, une trace complète des décisions, et trois exigences IA : une recherche documentaire (RAG), des actions en langage naturel avec confirmation, et l'orchestration agentique des entretiens.

Documents de cadrage détaillés (artefacts, accès sur partage) :

- Cahier des charges fonctionnel de la solution
- Architecture agentique (fiches A0 à A9, graphes LangGraph, outils)

## Principe d'interface

Une interface centrée sur le chat, avec une barre latérale à la manière de Claude. Les éléments de la barre latérale ouvrent des panneaux. Tous les rôles utilisent le même chat, avec des permissions et des éléments de barre latérale différents.

## Les 6 espaces

| Espace | Rôle principal |
|---|---|
| Manager | Exprime le besoin, classe ses critères, donne un avis, co-valide la décision finale |
| DRH | Examine les demandes, valide profils et stratégies, enregistre la décision finale |
| Recruteur | Rédige l'offre, propose la diffusion, gère les candidatures, présélectionne, prépare la synthèse |
| Évaluateur interne | Organise les entretiens et affecte les évaluateurs |
| Évaluateur opérationnel | Déclare ses disponibilités, mène les entretiens, remplit les grilles |
| Candidat | Suit ses candidatures, confirme ou déplace un entretien (portail léger, lien magique) |

## Les 9 étapes

```mermaid
flowchart LR
  E1[1. Demande<br/>manager] --> E2[2. Examen<br/>DRH]
  E2 --> E3[3. Offre<br/>recruteur]
  E3 --> E4[4. Stratégie de diffusion<br/>recruteur + DRH]
  E4 --> E5[5. Réception des candidatures<br/>kanban]
  E5 --> E6[6. Présélection<br/>score + preuves]
  E6 --> E7[7. Évaluation<br/>entretiens + grilles]
  E7 --> E8[8. Synthèse<br/>recruteur]
  E8 --> E9[9. Décision finale<br/>DRH + manager]
```

## Décisions de cadrage

Hypothèses retenues en attendant la réponse de l'équipe (voir Questions ouvertes) :

| Code | Sujet | Hypothèse retenue |
|---|---|---|
| D1 | Décision finale | Double validation DRH + manager, avec un état « désaccord » (le cahier exige les deux) |
| D2 | Contact candidat | Portail léger par lien magique, en plus des emails |
| D3 | Prise de rendez-vous | Disponibilités et créneaux dans nos tables, pas de Calendly |
| D4 | Cabinets spécialisés | Table interne `cabinet` ; pas de scraping Google Maps (conditions d'utilisation) |

## Architecture

```mermaid
flowchart LR
  U[Navigateur] -->|/api| W[Web<br/>React + Vite]
  W -->|HTTP JSON| A[API FastAPI<br/>monolithe modulaire]
  A --> M[Modules métier]
  A --> AS[Module assistant<br/>LangGraph]
  M --> DB[(PostgreSQL<br/>+ pgvector)]
  AS --> DB
  AS --> LLM[Fournisseur LLM]
  A --> SMTP[SMTP<br/>Mailpit en local]
```

## Assistants IA

Le plus petit degré d'autonomie qui couvre la tâche (formation IA agentique, session 1).

| Code | Assistant | Degré | Usage |
|---|---|---|---|
| A0 | Routeur | Workflow | Oriente le message vers le bon assistant selon le rôle |
| A1 | Grill-me | Chatbot | Aide le manager à formuler sa demande avec des choix |
| A2 | Rédaction d'offre | Workflow | Rédige l'offre depuis la demande validée |
| A3 | Canaux de diffusion | Workflow | Recommande les canaux et un cabinet si le profil est rare |
| A4 | RAG documents | Chatbot + recherche | Répond sur les CV et documents avec citations |
| A5 | Présélection | Workflow | Score par critère avec preuves citées |
| A6 | Actions en langage naturel | Chatbot + outils | Propose une action, exécutée après confirmation |
| A7 | Organisation des entretiens | Agent | Seul agent : planifie, gère les indisponibilités, propose avant envoi |
| A8 | Synthèse | Workflow | Tableau candidats × critères, divergences signalées |
| A9 | Copilote évaluateur | Chatbot + recherche | Prépare l'entretien de l'évaluateur |

## Performance

À confirmer avec le reste du grill :

- Volume à un an : environ 15 000 candidatures, donc environ 150 000 morceaux de documents dans `document_chunk`.
- 50 utilisateurs simultanés.
- Endpoints chauds : liste du kanban et de la présélection (`candidature (offre_id, statut)`).
- Listes paginées, taille maximale 100, p95 inférieur à 300 ms.
- Réponse du RAG en moins de 8 s.
- Présélection d'une offre (jusqu'à 300 CV) exécutée en tâche de fond avec progression.
- Aucun cache prévu : à revoir en phase finale.

## Questions ouvertes

| Code | Question | Recommandation |
|---|---|---|
| Q1 | Double validation DRH + manager pour la décision finale ? | Oui (D1) |
| Q2 | Portail candidat sans chat ? | Oui (D2) |
| Q3 | Créneaux gérés en interne plutôt que Calendly ? | Oui (D3) |
| Q4 | Abandon de `gmaps.py` au profit de la table `cabinet` ? | Oui (D4) |
| Q5 | Que désigne le « modèle décisionnel Jev » ? | À préciser : absent des supports de formation |
| Q6 | Critères classés en 3 niveaux (indispensable, important, acquérable) ? | Oui |
| Q9 | Quel fournisseur LLM ? | À décider par le binôme IA avant la première phase IA |
| Q10 | LangGraph pour tous les assistants ? | Oui |

Q7 (stack) et Q8 (Docker pour la base, applications en natif) sont tranchées et reportées dans Project Facts.

## Règles de gestion

Codées côté backend et testées une par une : l'identifiant RG sert de nom de test.

### Étape 1 · Demande

| Code | Règle |
|---|---|
| RG-01 | Une demande ne peut être soumise que si tous les champs obligatoires sont remplis et qu'au moins un critère est *indispensable*. |
| RG-02 | Si la cause est *départ*, le poste remplacé est obligatoire. |
| RG-03 | La somme des postes par lieu est égale au nombre de postes. |
| RG-04 | Les poids des critères sont calculés depuis le rang (somme = 100) ; un ajustement manuel garde la somme à 100. |
| RG-05 | Toute modification après soumission crée une nouvelle version ; la précédente reste consultable. |
| RG-06 | Le manager peut annuler sa demande tant qu'aucune offre n'est ouverte. |

### Étape 2 · Examen

| Code | Règle |
|---|---|
| RG-07 | Seule la DRH valide, refuse ou renvoie « à préciser ». |
| RG-08 | Un renvoi « à préciser » contient au moins une question ; ce n'est pas un refus et le manager en est notifié avec ce libellé exact. |
| RG-09 | Un refus exige un motif de la liste et un commentaire. |

### Étapes 3 et 4 · Offre et stratégie

| Code | Règle |
|---|---|
| RG-10 | Une offre ne peut être créée que depuis une demande *validée* et référence sa version. |
| RG-11 | L'offre ne peut pas ajouter d'exigence absente de la demande validée ; un écart bloque la soumission à la DRH. |
| RG-12 | Le profil (offre) et la stratégie sont validés par la DRH avant l'ouverture. |
| RG-13 | Modifier une offre ouverte crée une version, exige un motif, et notifie les évaluateurs déjà affectés. Les évaluations en cours restent liées à leur version. |

### Étapes 5 et 6 · Candidatures et présélection

| Code | Règle |
|---|---|
| RG-14 | Une candidature sans une pièce requise passe en *incomplète* ; elle reste visible. |
| RG-15 | Écarter une candidature exige un motif de la liste ; le candidat est notifié. |
| RG-16 | L'assistant ne change jamais un statut seul : il propose, le recruteur confirme. |
| RG-17 | Le score de présélection est calculé en code depuis les critères de la version ; nom, âge, sexe, photo et adresse sont exclus du calcul. |
| RG-18 | La demande d'avis au manager ne bloque pas la décision du recruteur, mais l'avis reçu est visible dans le dossier. |

### Étape 7 · Évaluation

| Code | Règle |
|---|---|
| RG-19 | Chaque critère *évaluable en entretien* est assigné à au moins un évaluateur qui possède la compétence (niveau ≥ 4). |
| RG-20 | Un évaluateur n'a qu'un entretien à la fois (contrainte d'exclusion). |
| RG-21 | Le candidat confirme ou demande une autre date ; une nouvelle proposition annule la précédente et le notifie. |
| RG-22 | Un désistement d'évaluateur déclenche la replanification ; les candidats concernés sont notifiés avant l'heure prévue. |
| RG-23 | Une grille ne se soumet qu'avec une note et une observation pour chaque critère assigné. |
| RG-24 | L'accès d'un évaluateur se limite aux candidats qui lui sont assignés et expire à la clôture de l'offre. |

### Étapes 8 et 9 · Synthèse et décision

| Code | Règle |
|---|---|
| RG-25 | La synthèse n'est transmissible que si tous les entretiens réalisés ont leurs grilles soumises. |
| RG-26 | Une proposition de décision retient au plus *nb_postes* candidats, ou personne. |
| RG-27 | La DRH ne peut enregistrer que si la DRH et le manager ont tous deux approuvé la même proposition (hypothèse D1-B). |
| RG-28 | Un désaccord bloque l'enregistrement ; sorties possibles : nouvelle proposition, évaluation complémentaire, ne retenir personne. |
| RG-29 | L'enregistrement clôture l'offre, notifie tous les candidats encore en cours et fait expirer les accès évaluateurs. |

### Transverse

| Code | Règle |
|---|---|
| RG-30 | Chaque action qui change un état écrit une ligne dans `journal_audit` : acteur, rôle, date, avant/après, motif, origine (interface ou assistant). |
| RG-31 | Les droits sont vérifiés côté serveur sur chaque requête ; l'interface masque, l'API refuse (401 non connecté, 403 non autorisé, 404 si l'objet est hors périmètre). |
| RG-32 | Une action proposée par l'assistant expire après 15 min et ne s'exécute qu'une fois. |

## Exigences fonctionnelles

P1 = exigé par le cahier des charges ; P2 = valeur ajoutée.

### Manager

| ID | Besoin | Critères d'acceptation | Priorité | Étape |
|---|---|---|---|---|
| EF-M1 | Formuler une demande dans le chat avec le grill-me, ou dans le formulaire équivalent. | Champs manquants signalés ; choix proposés ; récapitulatif avant soumission ; RG-01 à RG-04. | P1 / P2 (grill-me) | 1 |
| EF-M2 | Classer mes critères par glisser-déposer en trois niveaux. | Poids recalculés en direct ; au moins un indispensable. | P1 | 1 |
| EF-M3 | Suivre chaque demande sur une frise des 9 étapes. | Étape courante, date, prochain acteur ; mise à jour sans recharger. | P1 | tout |
| EF-M4 | Répondre à une demande de précision. | Questions de la DRH affichées ; réponse = nouvelle version ; libellé « à préciser », jamais « refusée ». | P1 | 2 |
| EF-M5 | Préparer la grille d'évaluation de l'offre. | Grille pré-remplie depuis mes critères ; ajout de descripteurs par note. | P1 | 7 |
| EF-M6 | Donner un avis sur des candidats quand le recruteur le demande. | Favorable / réservé / défavorable + commentaire ; visible dans le dossier. | P1 | 6 |
| EF-M7 | Approuver ou désapprouver la proposition de décision finale. | Commentaire obligatoire si désapprouvée ; accès à la vue de comparaison. | P1 | 9 |

### DRH

| ID | Besoin | Critères d'acceptation | Priorité | Étape |
|---|---|---|---|---|
| EF-D1 | Examiner les demandes reçues, filtrer par département et statut. | Liste paginée, tri par date ; détail avec versions et critères. | P1 | 2 |
| EF-D2 | Valider, refuser (motif) ou renvoyer à préciser (questions). | RG-07 à RG-09 ; notification au manager. | P1 | 2 |
| EF-D3 | Valider le profil (offre) et la stratégie de diffusion. | Écart offre/demande affiché ; motif si à revoir. | P1 | 3-4 |
| EF-D4 | Approuver la proposition de décision et enregistrer la décision. | Bouton « Enregistrer » actif seulement si RG-27 ; vue « Désaccord » sinon. | P1 | 9 |
| EF-D5 | Reconstituer un recrutement passé. | Journal filtrable par offre ; export ; chaque décision avec auteur, date, version, motif. | P2 | tout |
| EF-D6 | Tableau de bord : recrutements par étape, délais, goulots. | Compteurs par étape ; durée moyenne par étape. | P2 | tout |

### Recruteur

| ID | Besoin | Critères d'acceptation | Priorité | Étape |
|---|---|---|---|---|
| EF-R1 | Rédiger l'offre depuis la demande validée, dans le chat. | Aperçu éditable ; RG-10, RG-11 ; soumission à la DRH. | P1 | 3 |
| EF-R2 | Proposer une stratégie de diffusion justifiée. | Canaux cochés, cabinet suggéré si profil rare ; soumission à la DRH. | P1 / P2 (A3) | 4 |
| EF-R3 | Voir mes recrutements en parallèle. | Un pipeline par offre, compteurs par statut, actions en attente. | P1 | 5 |
| EF-R4 | Classer les dossiers par offre (kanban), contrôler les pièces. | Glisser entre colonnes = transition ; pièces manquantes en badge ; recherche, filtre, tri, pagination. | P1 | 5 |
| EF-R5 | Présélectionner avec score, preuves et filtres éliminatoires. | Score par critère, passages cités ; action par lot ; motif obligatoire à l'écart. | P1 / P2 (A5) | 6 |
| EF-R6 | Interroger les documents en langage naturel. | Réponses citées ; « aucun résultat » explicite ; uniquement mes offres. | P1 (RAG) | 5-8 |
| EF-R7 | Agir en langage naturel (déplacer, écarter, demander un avis). | Carte de confirmation avant écriture. | P1 (chatbot) | 6-8 |
| EF-R8 | Préparer et transmettre la synthèse. | Tableau candidats × critères ; divergences signalées ; RG-25. | P1 | 8 |

### Évaluateur interne

| ID | Besoin | Critères d'acceptation | Priorité | Étape |
|---|---|---|---|---|
| EF-I1 | Organiser les entretiens des présélectionnés avec l'agent. | Planning proposé, alternatives si indisponibilité, validation avant envoi. | P1 (agent) | 7 |
| EF-I2 | Affecter les évaluateurs selon les compétences. | Liste filtrée par compétence et disponibilité ; RG-19. | P1 | 7 |
| EF-I3 | Reprogrammer après un désistement. | Un message suffit ; candidats notifiés ; RG-22. | P1 | 7 |
| EF-I4 | Suivre le planning et les grilles manquantes. | Vue calendrier + liste ; relance d'un évaluateur. | P1 | 7 |

### Évaluateur opérationnel

| ID | Besoin | Critères d'acceptation | Priorité | Étape |
|---|---|---|---|---|
| EF-E1 | Voir mes entretiens et la fiche de préparation. | CV, critères qui me sont assignés, questions proposées. | P1 | 7 |
| EF-E2 | Remplir la grille. | Note 1 à 5 + observation par critère assigné ; brouillon ; RG-23. | P1 | 7 |
| EF-E3 | Déclarer mes disponibilités et un désistement. | Plages sur calendrier ; désistement déclenche EF-I3. | P1 | 7 |
| EF-E4 | Être refusé hors de mon périmètre. | Candidat non assigné ou offre close : 403 et message clair. | P1 | 7 |

### Candidat

| ID | Besoin | Critères d'acceptation | Priorité | Étape |
|---|---|---|---|---|
| EF-C1 | Me connecter sans mot de passe. | Lien magique par email, usage unique, 30 min. | P1 | 5-9 |
| EF-C2 | Voir le statut de chacune de mes candidatures. | Statut lisible, date de dernière mise à jour. | P1 | 5-9 |
| EF-C3 | Confirmer un créneau ou proposer une autre date. | Préférence libre (jour, matin/après-midi) ; RG-21. | P1 | 7 |
| EF-C4 | Savoir à quoi m'attendre. | Type d'entretien, durée, lieu ou lien, rôle des interlocuteurs, préparation. | P1 | 7 |

## Matrice des droits

Vérifiée côté serveur sur chaque requête (RG-31).

| Action | Manager | DRH | Recruteur | Év. interne | Évaluateur | Candidat |
|---|---|---|---|---|---|---|
| Créer, modifier, annuler une demande | ✓ (siennes) |  |  |  |  |  |
| Valider, refuser, renvoyer une demande |  | ✓ |  |  |  |  |
| Rédiger une offre, proposer une stratégie |  |  | ✓ |  |  |  |
| Valider profil et stratégie |  | ✓ |  |  |  |  |
| Voir les candidatures d'une offre | avis demandé | ✓ | ✓ (ses offres) | présélectionnées | assignés | les siennes |
| Changer le statut d'une candidature |  |  | ✓ |  |  |  |
| Planifier, reprogrammer un entretien |  |  |  | ✓ |  | répondre |
| Déclarer ses disponibilités |  |  |  |  | ✓ |  |
| Remplir une grille |  |  |  |  | ✓ (assignés) |  |
| Préparer et transmettre la synthèse |  | lecture | ✓ |  |  |  |
| Approuver la proposition de décision | ✓ | ✓ |  |  |  |  |
| Enregistrer la décision |  | ✓ (si accord) |  |  |  |  |
| Consulter le journal d'audit | ses demandes | ✓ | ses offres |  |  |  |

## Notifications

| Événement | Destinataire | Canal | Contenu |
|---|---|---|---|
| Demande soumise | DRH | app | Nouvelle demande de {manager} : {intitulé} |
| Demande à préciser | Manager | app + email | Votre demande n'est pas refusée : la DRH a {n} question(s) |
| Demande validée / refusée | Manager | app + email | Statut + motif ; prochaine étape |
| Profil ou stratégie à valider | DRH | app | Offre {intitulé} en attente |
| Profil ou stratégie validé / à revoir | Recruteur | app | Statut + motif |
| Avis demandé | Manager | app + email | {n} candidat(s) à examiner pour {offre} |
| Candidature écartée | Candidat | email | Réponse sur {offre}, sans jargon interne |
| Convocation | Candidat | email + portail | Type, durée, lieu ou lien, interlocuteurs, préparation, boutons confirmer / autre date |
| Créneau confirmé / autre date demandée | Év. interne | app | {candidat} a répondu |
| Entretien reprogrammé ou annulé | Candidat, évaluateurs | email + app | Ancien créneau annulé, nouveau créneau |
| Affectation à un entretien | Évaluateur | app + email | Fiche de préparation disponible |
| Grille manquante | Évaluateur | app | Relance 24 h après l'entretien |
| Synthèse transmise | DRH, manager | app | Décision attendue pour {offre} |
| Désaccord | DRH, manager, recruteur | app | Les avis divergent : voir les points à vérifier |
| Décision enregistrée | Tous les acteurs, candidats | app + email | Retenu / non retenu ; clôture |
| Version d'offre modifiée | Évaluateurs affectés | app | Ce qui a changé ; votre grille reste sur la version {n} |

## Écrans

| Espace | Écran | Contenu | Actions | États à prévoir |
|---|---|---|---|---|
| Commun | Layout chat + barre latérale + panneau | Fil, composants, panneau qui s'ouvre à droite | nouvelle conversation, ouvrir un panneau | chargement en streaming, erreur réseau, action IA en attente |
| Commun | Connexion | Email + mot de passe ; lien magique (candidat) | se connecter | identifiants invalides, trop de tentatives (429) |
| Manager | Mes demandes | Liste + frise par demande | ouvrir, répondre aux précisions, annuler | aucune demande, demande à préciser |
| Manager | Grille d'évaluation | Critères + descripteurs de note | éditer, valider | grille déjà utilisée (lecture seule) |
| Manager | Décisions à valider | Proposition + comparaison | approuver, désapprouver, complément | désaccord en cours |
| DRH | Demandes reçues | Liste filtrable + détail versionné | valider, refuser, renvoyer | demande incomplète, version modifiée |
| DRH | Profils et stratégies à valider | Offre, écart avec la demande, canaux | valider, à revoir | écart détecté |
| DRH | Décisions | Propositions, avis, points à vérifier | approuver, enregistrer | modification d'une décision (nouvelle proposition) |
| DRH | Journal | Frise d'une offre, filtres, export | filtrer, exporter | aucun résultat |
| Recruteur | Mes recrutements | Pipelines par offre | ouvrir une offre | aucune offre |
| Recruteur | Dossiers (kanban) | Colonnes par statut, cartes candidat | glisser, ouvrir, filtrer | pièces manquantes, aucune candidature |
| Recruteur | Présélection | Tableau scoré, preuves, filtres | retenir, écarter (motif), demander avis | aucun candidat après filtre, preuve absente |
| Recruteur | Synthèse | Candidats × critères, divergences | transmettre | grilles manquantes |
| Év. interne | Planning | Calendrier + liste | valider le planning, reprogrammer | conflit de planning, désistement |
| Év. interne | Affectations | Critères × évaluateurs | affecter | compétence non couverte |
| Évaluateur | Mes entretiens | Liste + fiche de préparation | ouvrir, se désister | accès expiré |
| Évaluateur | Grille | Critères assignés | brouillon, soumettre | champ manquant |
| Candidat | Mes candidatures | Une carte par candidature | ouvrir | aucune nouvelle depuis X jours (affiché) |
| Candidat | Mes entretiens | Type, date, lieu, préparation | confirmer, autre date | créneau expiré, entretien reprogrammé |

## Exigences non fonctionnelles

| Thème | Exigence |
|---|---|
| Sécurité | JWT d'accès 15 min + refresh 7 jours en cookie `HttpOnly; Secure; SameSite=Strict` ; mots de passe argon2id ; rate limit sur `/auth/*` ; CORS limité au domaine du frontend ; en-têtes CSP et HSTS. |
| Documents | Type vérifié par contenu (pas seulement l'extension), 10 Mo max, nom de stockage généré, stockage hors du dossier public, accès seulement par l'API avec vérification des droits. |
| Données personnelles | Le candidat ne voit que ses candidatures ; les évaluateurs perdent l'accès à la clôture ; aucune donnée de candidat envoyée à un service de trace externe ; durée de conservation à définir avec la DRH. |
| Performance | Listes paginées (taille max 100) ; FK et colonnes filtrées indexées ; pas de N+1 (jointures ou préchargement) ; présélection de 300 CV traitée en arrière-plan, avec progression. |
| Fiabilité | Erreurs JSON uniformes `{error, code, champ}` ; aucune trace de pile renvoyée au client ; middleware d'erreurs global ; transactions sur les décisions. |
| Traçabilité | RG-30 : journal pour toute transition ; `ia_trace` pour chaque exécution d'assistant. |
| Accessibilité et responsive | Navigation clavier, contrastes AA, interface utilisable de 360 px à grand écran ; le panneau passe en plein écran sur mobile. |
| Langue | Interface en français, dates au format local, gestion des noms et CV en arabe. |

## Modèle de données

PostgreSQL + pgvector. `snake_case`, clés `bigserial`, dates en `timestamptz`, chaque clé étrangère indexée. Les contenus auditables sont versionnés : on insère, on ne modifie pas.

### Types énumérés

| Type | Valeurs |
|---|---|
| `role_utilisateur` | manager, drh, recruteur, evaluateur_interne, evaluateur, admin |
| `cause_demande` | depart, creation_poste, hausse_activite |
| `statut_demande` | brouillon, soumise, a_preciser, validee, refusee, annulee |
| `niveau_critere` | indispensable, important, acquerable |
| `mode_verification` | cv, entretien, test, mise_en_situation |
| `niveau_langue` | notions, intermediaire, courant, bilingue, natif |
| `statut_offre` | brouillon, profil_a_valider, profil_valide, strategie_proposee, strategie_validee, ouverte, cloturee |
| `type_canal` | interne, plateforme, reseau_pro, cabinet |
| `statut_candidature` | recue, incomplete, en_preselection, preselectionnee, ecartee, en_evaluation, evaluee, en_decision, retenue, non_retenue |
| `type_document` | cv, lettre, diplome, certificat, autre |
| `type_experience` | experience_pro, formation, projet, stage |
| `niveau_preuve` | forte, partielle, absente |
| `avis` | favorable, reserve, defavorable |
| `type_entretien` | rh, technique, manager, test, mise_en_situation |
| `statut_entretien` | propose, confirme, autre_date_demandee, reprogramme, realise, annule |
| `statut_evaluation` | brouillon, soumise |
| `statut_decision` | en_decision, desaccord, evaluation_complementaire, accord, enregistree |
| `avis_decision` | approuve, desapprouve, complement_demande |
| `statut_action_ia` | en_attente, confirmee, annulee, expiree |

### Organisation et accès

#### `departement`

Structure de Doxa (commercial, IT, finance...).

| Colonne | Type | Contraintes | Description |
|---|---|---|---|
| `id` | bigserial | PK |  |
| `nom` | text | NOT NULL UNIQUE | Ex. Commercial |
| `criteres_defaut` | jsonb | NOT NULL DEFAULT '[]' | Critères proposés par le grill-me |
| `langues_defaut` | text[] |  | Ex. {fr,en} |
| `cree_le` | timestamptz | NOT NULL DEFAULT now() |  |

#### `utilisateur`

Employé de Doxa qui se connecte.

| Colonne | Type | Contraintes | Description |
|---|---|---|---|
| `id` | bigserial | PK |  |
| `email` | citext | NOT NULL UNIQUE |  |
| `nom, prenom` | text | NOT NULL |  |
| `role` | role_utilisateur | NOT NULL | Un rôle par compte (démo) |
| `departement_id` | bigint | FK departement, index | NULL pour DRH et recruteurs |
| `mot_de_passe_hash` | text | NOT NULL | argon2id |
| `actif` | boolean | NOT NULL DEFAULT true |  |
| `cree_le` | timestamptz | NOT NULL DEFAULT now() |  |

#### `refresh_token`

Jetons de rafraîchissement (JWT d'accès 15 min).

| Colonne | Type | Contraintes | Description |
|---|---|---|---|
| `id` | bigserial | PK |  |
| `utilisateur_id` | bigint | FK, index |  |
| `token_hash` | text | NOT NULL UNIQUE | SHA-256, jamais en clair |
| `expire_le` | timestamptz | NOT NULL | 7 jours |
| `revoque_le` | timestamptz |  |  |

#### `competence`

Référentiel de compétences (pour trouver les évaluateurs).

| Colonne | Type | Contraintes | Description |
|---|---|---|---|
| `id` | bigserial | PK |  |
| `libelle` | text | NOT NULL UNIQUE | Ex. Architecture logicielle |
| `categorie` | text |  | technique, relationnel, langue, outil |

#### `utilisateur_competence`

Jonction N:M : qui peut évaluer quoi.

| Colonne | Type | Contraintes | Description |
|---|---|---|---|
| `utilisateur_id` | bigint | PK, FK |  |
| `competence_id` | bigint | PK, FK, index |  |
| `niveau` | smallint | CHECK 1..5 | 4 ou 5 = peut évaluer |

#### `acces_dossier`

Accès temporaire d'un évaluateur ou d'un manager (cas Mehdi).

| Colonne | Type | Contraintes | Description |
|---|---|---|---|
| `id` | bigserial | PK |  |
| `utilisateur_id` | bigint | FK, index |  |
| `offre_id` | bigint | FK |  |
| `candidature_id` | bigint | FK, NULL |  |
| `raison` | text | IN (evaluation, avis) |  |
| `expire_le` | timestamptz | NOT NULL | Clôture de l'offre |
| `revoque_le` | timestamptz |  |  |

### Étapes 1 et 2 : besoin

#### `demande`

Besoin en recrutement exprimé par un manager. Porte le statut ; le contenu est dans les versions.

| Colonne | Type | Contraintes | Description |
|---|---|---|---|
| `id` | bigserial | PK |  |
| `departement_id` | bigint | FK, index |  |
| `manager_id` | bigint | FK utilisateur, index |  |
| `statut` | statut_demande | NOT NULL, index |  |
| `version_courante` | int | NOT NULL |  |
| `conversation_id` | bigint | FK, NULL | Si créée via le grill-me |
| `cree_le` | timestamptz | NOT NULL DEFAULT now() |  |

#### `demande_version`

Contenu figé d'une demande. Jamais modifié : toute correction crée une version.

| Colonne | Type | Contraintes | Description |
|---|---|---|---|
| `id` | bigserial | PK |  |
| `demande_id` | bigint | FK, UNIQUE(demande_id, numero) |  |
| `numero` | int | NOT NULL | 1, 2, 3... |
| `cause` | cause_demande | NOT NULL |  |
| `poste_remplace` | text | requis si cause = depart | Nom du poste ou de la personne |
| `justification` | text | NOT NULL, ≥ 30 car. | Pourquoi recruter |
| `intitule` | text | NOT NULL | Ex. Chargé de clientèle |
| `missions` | text | NOT NULL |  |
| `responsabilites` | text | NOT NULL | Ce qui sera confié aux recrues |
| `nb_postes` | smallint | CHECK > 0 | = somme des postes par lieu |
| `experience_min_mois` | smallint | CHECK ≥ 0 |  |
| `connaissances_metier` | text |  | Spécifiques au département |
| `date_souhaitee` | date | CHECK > date de soumission | Ex. début du trimestre |
| `type_contrat` | text |  | CDI, CDD... |
| `autres_criteres` | text |  | Libre, aide au développement |
| `auteur_id` | bigint | FK utilisateur |  |
| `cree_le` | timestamptz | NOT NULL DEFAULT now() |  |

#### `demande_lieu`

Répartition des postes par lieu (Nassim : 2 à Oran, 1 à Tlemcen).

| Colonne | Type | Contraintes | Description |
|---|---|---|---|
| `demande_version_id` | bigint | PK, FK |  |
| `wilaya` | text | PK |  |
| `nb_postes` | smallint | CHECK > 0 |  |

#### `demande_langue`

Langues exigées.

| Colonne | Type | Contraintes | Description |
|---|---|---|---|
| `demande_version_id` | bigint | PK, FK |  |
| `langue` | text | PK |  |
| `niveau` | niveau_langue | NOT NULL |  |
| `niveau_critere` | niveau_critere | NOT NULL | Indispensable ou acquérable |

#### `critere`

Critère d'évaluation défini par le manager, rattaché à une version. Base de la présélection, de la grille et de la synthèse.

| Colonne | Type | Contraintes | Description |
|---|---|---|---|
| `id` | bigserial | PK |  |
| `demande_version_id` | bigint | FK, index |  |
| `libelle` | text | NOT NULL | Ex. Maîtrise d'un CRM |
| `competence_id` | bigint | FK, NULL | Pour trouver un évaluateur |
| `niveau` | niveau_critere | NOT NULL |  |
| `rang` | smallint | UNIQUE(version, rang) | Ordre d'importance |
| `poids` | numeric(5,2) | CHECK 0..100 | Calculé depuis le rang, ajustable |
| `mode_verification` | mode_verification | NOT NULL |  |
| `description` | text |  | Ce qui est attendu |

#### `demande_precision`

Échange DRH ⇄ manager quand une demande est « à préciser ».

| Colonne | Type | Contraintes | Description |
|---|---|---|---|
| `id` | bigserial | PK |  |
| `demande_id` | bigint | FK, index |  |
| `demande_version_id` | bigint | FK | Version questionnée |
| `question` | text | NOT NULL |  |
| `champ_vise` | text |  | Ex. criteres |
| `posee_par` | bigint | FK |  |
| `posee_le` | timestamptz | NOT NULL |  |
| `reponse` | text |  |  |
| `repondu_le` | timestamptz |  |  |

#### `demande_decision`

Décision de la DRH sur une version de demande.

| Colonne | Type | Contraintes | Description |
|---|---|---|---|
| `id` | bigserial | PK |  |
| `demande_version_id` | bigint | FK, index |  |
| `decision` | statut_demande | IN (validee, refusee, a_preciser) |  |
| `motif` | text | NOT NULL si refusee |  |
| `auteur_id` | bigint | FK |  |
| `cree_le` | timestamptz | NOT NULL DEFAULT now() |  |

### Étapes 3 et 4 : offre et stratégie

#### `offre`

Offre d'emploi issue d'une demande validée.

| Colonne | Type | Contraintes | Description |
|---|---|---|---|
| `id` | bigserial | PK |  |
| `demande_id` | bigint | FK, index |  |
| `recruteur_id` | bigint | FK, index |  |
| `statut` | statut_offre | NOT NULL, index |  |
| `version_courante` | int | NOT NULL |  |
| `cree_le` | timestamptz | NOT NULL DEFAULT now() |  |

#### `offre_version`

Contenu figé de l'offre. Les évaluations référencent une version.

| Colonne | Type | Contraintes | Description |
|---|---|---|---|
| `id` | bigserial | PK |  |
| `offre_id` | bigint | FK, UNIQUE(offre_id, numero) |  |
| `numero` | int | NOT NULL |  |
| `demande_version_id` | bigint | FK NOT NULL | Version de demande source |
| `intitule, missions, lieu, qualifications, conditions` | text | NOT NULL | Exigés par Inès |
| `pieces_requises` | type_document[] | NOT NULL | Ex. {cv,lettre,diplome} |
| `motif_modification` | text | requis si numero > 1 |  |
| `auteur_id` | bigint | FK |  |
| `cree_le` | timestamptz | NOT NULL DEFAULT now() |  |

#### `offre_validation`

Validation du profil par la DRH.

| Colonne | Type | Contraintes | Description |
|---|---|---|---|
| `id` | bigserial | PK |  |
| `offre_version_id` | bigint | FK |  |
| `decision` | text | IN (validee, a_revoir) |  |
| `motif` | text | NOT NULL si a_revoir |  |
| `drh_id` | bigint | FK |  |
| `cree_le` | timestamptz | NOT NULL DEFAULT now() |  |

#### `canal`

Canaux de diffusion connus.

| Colonne | Type | Contraintes | Description |
|---|---|---|---|
| `id` | bigserial | PK |  |
| `libelle` | text | NOT NULL UNIQUE |  |
| `type` | type_canal | NOT NULL |  |

#### `cabinet`

Cabinets spécialisés (remplace gmaps.py, voir D4).

| Colonne | Type | Contraintes | Description |
|---|---|---|---|
| `id` | bigserial | PK |  |
| `nom` | text | NOT NULL |  |
| `wilaya` | text |  |  |
| `specialites` | text[] | index GIN |  |
| `contact_email` | citext |  |  |
| `missions_realisees` | int | DEFAULT 0 |  |
| `taux_reussite` | numeric(4,2) |  |  |

#### `strategie_diffusion`

Stratégie de recherche proposée par le recruteur, validée par la DRH.

| Colonne | Type | Contraintes | Description |
|---|---|---|---|
| `id` | bigserial | PK |  |
| `offre_id` | bigint | FK, index |  |
| `statut` | text | IN (proposee, validee, a_revoir) |  |
| `justification` | text | NOT NULL | Rédigée avec A3 |
| `proposee_par` | bigint | FK |  |
| `validee_par` | bigint | FK, NULL |  |
| `validee_le` | timestamptz |  |  |
| `motif` | text |  |  |
| `cree_le` | timestamptz | NOT NULL DEFAULT now() |  |

#### `strategie_canal`

Canaux retenus (N:M).

| Colonne | Type | Contraintes | Description |
|---|---|---|---|
| `strategie_id` | bigint | PK, FK |  |
| `canal_id` | bigint | PK, FK |  |
| `cabinet_id` | bigint | FK, NULL | Si canal cabinet |
| `priorite` | smallint |  |  |

### Étapes 5 et 6 : candidatures

#### `candidat`

Personne externe. Pas de mot de passe : lien magique.

| Colonne | Type | Contraintes | Description |
|---|---|---|---|
| `id` | bigserial | PK |  |
| `email` | citext | NOT NULL UNIQUE |  |
| `nom, prenom` | text | NOT NULL |  |
| `telephone` | text |  |  |
| `cree_le` | timestamptz | NOT NULL DEFAULT now() |  |

#### `lien_magique`

Connexion du candidat.

| Colonne | Type | Contraintes | Description |
|---|---|---|---|
| `id` | bigserial | PK |  |
| `candidat_id` | bigint | FK |  |
| `token_hash` | text | NOT NULL UNIQUE |  |
| `expire_le` | timestamptz | NOT NULL | 30 min |
| `utilise_le` | timestamptz |  | Usage unique |

#### `candidature`

Un candidat sur une offre. Sarah a deux lignes.

| Colonne | Type | Contraintes | Description |
|---|---|---|---|
| `id` | bigserial | PK |  |
| `candidat_id` | bigint | FK, UNIQUE(candidat_id, offre_id) |  |
| `offre_id` | bigint | FK |  |
| `statut` | statut_candidature | NOT NULL, index (offre_id, statut) |  |
| `pieces_manquantes` | type_document[] |  | Calculé à l'import |
| `score` | numeric(5,2) |  | A5, calculé en code |
| `recue_le` | timestamptz | NOT NULL |  |

#### `candidature_transition`

Historique complet des statuts : qui, quand, pourquoi.

| Colonne | Type | Contraintes | Description |
|---|---|---|---|
| `id` | bigserial | PK |  |
| `candidature_id` | bigint | FK, index |  |
| `de` | statut_candidature |  |  |
| `vers` | statut_candidature | NOT NULL |  |
| `motif_id` | bigint | FK motif, requis si vers = ecartee |  |
| `commentaire` | text |  |  |
| `auteur_id` | bigint | FK |  |
| `via_ia` | boolean | DEFAULT false | Action confirmée depuis le chat |
| `cree_le` | timestamptz | NOT NULL DEFAULT now() |  |

#### `motif`

Liste fermée des motifs d'écart et de refus.

| Colonne | Type | Contraintes | Description |
|---|---|---|---|
| `id` | bigserial | PK |  |
| `code` | text | UNIQUE | Ex. EXP_INSUFF |
| `libelle` | text | NOT NULL |  |
| `applicable_a` | text | IN (ecart, refus_demande, non_retenu) |  |

#### `document`

Pièce d'une candidature, stockée hors base.

| Colonne | Type | Contraintes | Description |
|---|---|---|---|
| `id` | bigserial | PK |  |
| `candidature_id` | bigint | FK, index |  |
| `type` | type_document | NOT NULL |  |
| `nom_fichier` | text | NOT NULL | Nom d'origine, affiché seulement |
| `chemin_stockage` | text | NOT NULL | Généré (UUID), jamais le nom d'origine |
| `mime` | text | IN (pdf, docx, png, jpeg) |  |
| `taille_octets` | int | CHECK ≤ 10 Mo |  |
| `sha256` | text |  |  |
| `texte_extrait` | text |  |  |
| `indexe_le` | timestamptz |  |  |

#### `document_chunk`

Passage indexé pour le RAG.

| Colonne | Type | Contraintes | Description |
|---|---|---|---|
| `id` | bigserial | PK |  |
| `document_id` | bigint | FK, index |  |
| `offre_id, candidature_id` | bigint | index | Dénormalisé pour filtrer par droits |
| `section` | text |  | experiences, formations, competences... |
| `contenu` | text | NOT NULL |  |
| `embedding` | vector(n) | index HNSW | Dimension selon le modèle choisi |
| `tsv` | tsvector | index GIN | Plein texte français |

#### `experience_extraite`

Extraction structurée du CV à l'import (piège de la formation de 2 jours).

| Colonne | Type | Contraintes | Description |
|---|---|---|---|
| `id` | bigserial | PK |  |
| `candidature_id` | bigint | FK, index |  |
| `chunk_id` | bigint | FK | Passage source |
| `type` | type_experience | NOT NULL |  |
| `organisation, poste, secteur` | text |  |  |
| `outils` | text[] | index GIN | Ex. {Power BI, SQL} |
| `debut, fin` | date |  |  |
| `duree_mois` | smallint |  | Calculée en code |

#### `critere_preuve`

Preuve trouvée par critère et par candidat (A5).

| Colonne | Type | Contraintes | Description |
|---|---|---|---|
| `candidature_id` | bigint | PK, FK |  |
| `critere_id` | bigint | PK, FK |  |
| `niveau` | niveau_preuve | NOT NULL |  |
| `chunk_id` | bigint | FK, NULL | Passage cité |
| `justification` | text |  |  |

#### `avis_manager`

Avis demandé au manager pendant la présélection.

| Colonne | Type | Contraintes | Description |
|---|---|---|---|
| `id` | bigserial | PK |  |
| `candidature_id` | bigint | FK, index |  |
| `demande_par` | bigint | FK |  |
| `question` | text | NOT NULL |  |
| `avis` | avis |  |  |
| `commentaire` | text |  |  |
| `repondu_le` | timestamptz |  |  |
| `cree_le` | timestamptz | NOT NULL DEFAULT now() |  |

### Étape 7 : évaluation

#### `disponibilite`

Plages libres déclarées par les évaluateurs.

| Colonne | Type | Contraintes | Description |
|---|---|---|---|
| `id` | bigserial | PK |  |
| `utilisateur_id` | bigint | FK, index |  |
| `plage` | tstzrange | EXCLUDE chevauchement par utilisateur |  |

#### `entretien`

Entretien, test ou mise en situation d'une candidature.

| Colonne | Type | Contraintes | Description |
|---|---|---|---|
| `id` | bigserial | PK |  |
| `candidature_id` | bigint | FK, index |  |
| `offre_version_id` | bigint | FK NOT NULL | Grille figée |
| `type` | type_entretien | NOT NULL | Affiché au candidat (Sarah) |
| `modalite` | text | IN (presentiel, visio) |  |
| `lieu_ou_lien` | text | NOT NULL |  |
| `plage` | tstzrange |  | Créneau en vigueur |
| `statut` | statut_entretien | NOT NULL, index |  |
| `consignes_candidat` | text |  | Préparation, durée, interlocuteurs |
| `organise_par` | bigint | FK |  |
| `cree_le` | timestamptz | NOT NULL DEFAULT now() |  |

#### `entretien_evaluateur`

Qui évalue quels critères dans l'entretien (N:M).

| Colonne | Type | Contraintes | Description |
|---|---|---|---|
| `entretien_id` | bigint | PK, FK |  |
| `evaluateur_id` | bigint | PK, FK, index |  |
| `critere_ids` | bigint[] | NOT NULL | Critères assignés |
| `questions` | jsonb |  | Proposées par A7 |

#### `creneau_proposition`

Créneaux proposés au candidat et sa réponse.

| Colonne | Type | Contraintes | Description |
|---|---|---|---|
| `id` | bigserial | PK |  |
| `entretien_id` | bigint | FK, index |  |
| `plage` | tstzrange | NOT NULL |  |
| `statut` | text | IN (propose, accepte, refuse, expire) |  |
| `preference_candidat` | text |  | Ex. jeudi matin |
| `cree_le` | timestamptz | NOT NULL DEFAULT now() |  |

#### `evaluation`

Grille remplie par un évaluateur pour un entretien.

| Colonne | Type | Contraintes | Description |
|---|---|---|---|
| `id` | bigserial | PK |  |
| `entretien_id` | bigint | FK, UNIQUE(entretien_id, evaluateur_id) |  |
| `evaluateur_id` | bigint | FK |  |
| `statut` | statut_evaluation | NOT NULL |  |
| `appreciation_generale` | text | requis à la soumission |  |
| `recommandation` | avis | requis à la soumission |  |
| `soumise_le` | timestamptz |  |  |

#### `evaluation_note`

Note par critère.

| Colonne | Type | Contraintes | Description |
|---|---|---|---|
| `evaluation_id` | bigint | PK, FK |  |
| `critere_id` | bigint | PK, FK |  |
| `note` | smallint | CHECK 1..5 |  |
| `observation` | text | NOT NULL | Format commun (Inès) |

### Étapes 8 et 9 : synthèse et décision

#### `synthese`

Synthèse préparée par le recruteur et transmise.

| Colonne | Type | Contraintes | Description |
|---|---|---|---|
| `id` | bigserial | PK |  |
| `offre_id` | bigint | FK, index |  |
| `contenu` | jsonb | NOT NULL | Sortie A8 relue |
| `preparee_par` | bigint | FK |  |
| `transmise_le` | timestamptz |  |  |

#### `decision_finale`

Proposition de décision soumise à la double validation (D1).

| Colonne | Type | Contraintes | Description |
|---|---|---|---|
| `id` | bigserial | PK |  |
| `offre_id` | bigint | FK, index |  |
| `numero` | int |  | Nouvelle proposition après désaccord |
| `resultat_propose` | text | IN (retenir, personne) |  |
| `candidature_ids` | bigint[] |  | ≤ nb_postes |
| `statut` | statut_decision | NOT NULL |  |
| `enregistree_par` | bigint | FK, NULL | DRH |
| `enregistree_le` | timestamptz |  |  |
| `cree_le` | timestamptz | NOT NULL DEFAULT now() |  |

#### `validation_decision`

Avis de la DRH et du manager sur une proposition.

| Colonne | Type | Contraintes | Description |
|---|---|---|---|
| `id` | bigserial | PK |  |
| `decision_id` | bigint | FK, UNIQUE(decision_id, role) |  |
| `role` | text | IN (drh, manager) |  |
| `acteur_id` | bigint | FK |  |
| `avis` | avis_decision | NOT NULL |  |
| `commentaire` | text | requis si desapprouve |  |
| `cree_le` | timestamptz | NOT NULL DEFAULT now() |  |

### Transverse : trace, notifications, assistant

#### `journal_audit`

Trace de chaque action. INSERT seulement (UPDATE et DELETE révoqués).

| Colonne | Type | Contraintes | Description |
|---|---|---|---|
| `id` | bigserial | PK |  |
| `acteur_id` | bigint |  | Utilisateur ou candidat |
| `role` | text |  |  |
| `action` | text | NOT NULL | Ex. demande.valider |
| `objet_type, objet_id` | text, bigint | index |  |
| `avant, apres` | jsonb |  |  |
| `motif` | text |  |  |
| `via_ia` | boolean |  |  |
| `cree_le` | timestamptz | NOT NULL DEFAULT now() |  |

#### `notification`

Messages internes et emails.

| Colonne | Type | Contraintes | Description |
|---|---|---|---|
| `id` | bigserial | PK |  |
| `utilisateur_id` | bigint | FK, NULL |  |
| `candidat_id` | bigint | FK, NULL |  |
| `canal` | text | IN (app, email) |  |
| `type` | text | NOT NULL | Voir catalogue |
| `titre, contenu` | text |  |  |
| `lien` | text |  |  |
| `envoyee_le, lue_le` | timestamptz |  |  |
| `cree_le` | timestamptz | NOT NULL DEFAULT now() |  |

#### `conversation / message`

Fils du chat (mémoire courte, checkpointer LangGraph à côté).

| Colonne | Type | Contraintes | Description |
|---|---|---|---|
| `id` | bigserial | PK |  |
| `utilisateur_id` | bigint | FK, index |  |
| `contexte_type, contexte_id` | text, bigint |  | Écran d'origine |
| `role_message` | text | IN (user, assistant, tool) | Table message |
| `contenu` | jsonb |  | Texte + composants |
| `cree_le` | timestamptz | NOT NULL DEFAULT now() |  |

#### `action_en_attente`

Action proposée par l'assistant, exécutée seulement après clic.

| Colonne | Type | Contraintes | Description |
|---|---|---|---|
| `id` | bigserial | PK |  |
| `conversation_id` | bigint | FK |  |
| `utilisateur_id` | bigint | FK |  |
| `outil` | text | NOT NULL |  |
| `parametres, effets` | jsonb | NOT NULL |  |
| `statut` | statut_action_ia | NOT NULL | Usage unique |
| `expire_le` | timestamptz | NOT NULL | 15 min |
| `cree_le` | timestamptz | NOT NULL DEFAULT now() |  |

#### `ia_trace / ia_feedback`

Appels d'outils, jetons, coût ; retours utilisateurs sur les réponses.

| Colonne | Type | Contraintes | Description |
|---|---|---|---|
| `id` | bigserial | PK |  |
| `conversation_id` | bigint | FK |  |
| `assistant, noeud, outil` | text |  |  |
| `entree, sortie` | jsonb |  |  |
| `jetons_in, jetons_out, duree_ms` | int |  |  |
| `note, correction` | smallint, text |  | Table ia_feedback |
| `cree_le` | timestamptz | NOT NULL DEFAULT now() |  |
