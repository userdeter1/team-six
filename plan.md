# Plan de réalisation

Suivi vivant des phases. Une phase = une tranche verticale, démontrable en moins de 5 minutes, réversible par un `git revert`. Une branche `phase/<nn>-<slug>` par phase, fusion par PR en squash après une revue et une CI verte.

**Authentification :** les phases 01 à 21 tournent sur une **authentification simulée** (utilisateur de démo choisi dans l'interface, transmis à l'API par un en-tête de développement). L'authentification réelle arrive en phase 22 ; le bouchon est supprimé et sa disparition vérifiée en phase finale.

Légende : `[x]` fusionnée, `[~]` en cours ou en revue, `[ ]` à faire. Binôme suggéré entre crochets ; les phases sans dépendance entre elles peuvent avancer en parallèle.

## Socle

- [~] **00 - Amorçage du dépôt** [lead] : un squelette modulaire API + web, la CI et la CD sont prêts à recevoir les phases. *Statut : PR ouverte.*
- [ ] **01 - Tracer bullet** [backend + frontend] : un manager simulé soumet une demande minimale (intitulé, département) qui apparaît dans la liste de la DRH. Table `demande`, `POST/GET /api/demandes`, deux écrans. *Auth simulée.*
- [ ] **02 - Utilisateurs de démo** [backend] : un script de seed crée un utilisateur par rôle et génère `credentials.md`, et l'interface permet de choisir l'utilisateur courant. *Auth simulée.*
- [ ] **03 - Coquille chat** [frontend + UI/UX] : la mise en page chat + barre latérale + panneau affiche les éléments propres au rôle courant. *Auth simulée.*
- [ ] **04 - Journal d'audit** [backend] : chaque changement d'état d'une demande écrit une ligne immuable dans `journal_audit` (RG-30). *Auth simulée.*

## Besoin (étapes 1 et 2)

- [ ] **05 - Demande complète** [backend + frontend] : le manager saisit une demande versionnée avec critères classés en trois niveaux (RG-01 à RG-05, EF-M1 formulaire, EF-M2). *Auth simulée.*
- [ ] **06 - Examen DRH** [backend + frontend] : la DRH valide, refuse avec motif ou renvoie « à préciser » (RG-07 à RG-09, EF-D1, EF-D2, EF-M4). *Auth simulée.*
- [ ] **07 - Grill-me (A1)** [IA] : le manager formule sa demande dans le chat avec des choix proposés, et le récapitulatif alimente la demande (EF-M1 chat). *Auth simulée.*

## Offre et diffusion (étapes 3 et 4)

- [ ] **08 - Offre** [backend + frontend] : le recruteur crée une offre versionnée depuis une demande validée et la DRH la valide (RG-10 à RG-13, EF-R1, EF-D3). *Auth simulée.*
- [ ] **09 - Rédaction assistée (A2)** [IA] : l'assistant rédige un aperçu d'offre éditable depuis la demande validée. *Auth simulée.*
- [ ] **10 - Stratégie de diffusion (A3)** [IA + backend] : le recruteur obtient une stratégie de canaux justifiée, avec un cabinet suggéré depuis la table `cabinet` (EF-R2). *Auth simulée.*

## Candidatures (étapes 5 et 6)

- [ ] **11 - Kanban** [backend + frontend] : le recruteur déplace les candidatures d'une offre entre colonnes de statut, motif obligatoire pour écarter (RG-14, RG-15, EF-R3, EF-R4). *Auth simulée.*
- [ ] **12 - Ingestion des documents** [backend + IA] : les CV rattachés aux offres sont découpés et vectorisés dans `document_chunk`. *Auth simulée.*
- [ ] **13 - RAG (A4)** [IA] : le recruteur interroge les documents de ses offres et reçoit des réponses citées (EF-R6). *Auth simulée.*
- [ ] **14 - Présélection (A5)** [IA + backend] : chaque candidature reçoit un score par critère avec preuves, calculé en tâche de fond (RG-17, EF-R5). *Auth simulée.*
- [ ] **15 - Actions en langage naturel (A6)** [IA + frontend] : le recruteur déclenche une action depuis le chat, exécutée après confirmation (RG-16, RG-32, EF-R7). *Auth simulée.*

## Évaluation (étape 7)

- [ ] **16 - Disponibilités et entretiens** [backend + frontend] : l'évaluateur interne planifie un entretien sur les disponibilités déclarées, sans chevauchement (RG-19, RG-20, EF-I2, EF-E3). *Auth simulée.*
- [ ] **17 - Organisation agentique (A7)** [IA] : l'agent propose un planning complet et le replanifie après un désistement (RG-21, RG-22, EF-I1, EF-I3). *Auth simulée.*
- [ ] **18 - Grilles d'évaluation** [backend + frontend] : l'évaluateur remplit la grille des critères qui lui sont assignés (RG-23, RG-24, EF-E1, EF-E2, EF-E4). *Auth simulée.*

## Synthèse et décision (étapes 8 et 9)

- [ ] **19 - Synthèse (A8)** [IA + frontend] : le recruteur transmet un tableau candidats × critères avec divergences signalées (RG-25, EF-R8). *Auth simulée.*
- [ ] **20 - Décision à double validation** [backend + frontend] : la DRH enregistre la décision quand DRH et manager ont approuvé la même proposition (RG-26 à RG-29, EF-D4, EF-M7). *Auth simulée.*

## Candidat et notifications

- [ ] **21 - Notifications email** [backend] : les événements du tableau Notifications envoient un email, visible dans Mailpit en local. *Auth simulée.*
- [ ] **22 - Authentification réelle** [backend + frontend] : connexion par email et mot de passe (argon2id, JWT 15 min + refresh en cookie), droits vérifiés côté serveur (RG-31). *Phase critique sécurité.*
- [ ] **23 - Portail candidat** [backend + frontend] : le candidat se connecte par lien magique et confirme ou déplace son entretien (EF-C1 à EF-C4).

## Phase finale

- [ ] **final - Durcissement et remise** : régression complète, sécurité sur toute la surface, performance contre les cibles du `spec.md`, suppression du bouchon d'authentification, test sur un clone neuf. Branche `phase/final-hardening`.
