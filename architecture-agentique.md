*Training Camp XIII · Binôme IA agentique · Dossier de proposition (formation sessions 1, 2A, 2B)*

# Deux agents, quatre workflows, trois chatbots : le plus petit degré d'autonomie pour chaque tâche

La formation pose une règle : « choisir la plus petite approche qui couvre les exigences ». Nous ne gardons un agent que là où l'outil suivant dépend du résultat précédent : la recherche des canaux de diffusion et l'organisation des entretiens. Tout le reste suit un chemin connu d'avance ou laisse la personne relancer. Toutes les écritures passent par une confirmation humaine, et chaque outil appelle l'API du backend avec le jeton de l'utilisateur.

```mermaid
flowchart LR
    chat["<b>Chat</b><br/>même UI, 5 rôles"] --> routeur["<b>Routeur</b><br/>rôle + intention"]
    routeur --> cb["<b>Chatbots ×3</b><br/>RAG · actions · copilote"]
    routeur --> wf["<b>Workflows ×4</b><br/>chemins écrits d'avance"]
    routeur --> ag["<b>Agents ×2</b><br/>canaux · entretiens"]:::llm
    cb --> outils["<b>Couche outils</b><br/>liste blanche par rôle<br/>validation des paramètres"]
    wf --> outils
    ag --> outils
    outils --> api["<b>API backend (JWT utilisateur)</b><br/>lecture et écriture métier"]
    outils --> rag["<b>Recherche RAG + web</b><br/>pgvector filtrée · web en lecture (A3)"]
    outils --> trace["<b>Trace ia_trace</b><br/>appels, retours, coût"]
    outils -.-> conf["<b>Confirmation</b><br/>carte dans le chat"]:::human
    conf -.->|"écriture : rien ne part sans clic de l'utilisateur"| chat
    classDef llm fill:#fff6ef,stroke:#c2570f,stroke-width:2px,color:#14110f
    classDef human fill:#eef0ff,stroke:#1d2bd8,stroke-width:2px,color:#14110f
```

## Carte des assistants et de leur degré d'autonomie

Les trois questions de la session 2B, appliquées à chaque fonctionnalité : **les faits sont-ils déjà là ?** (sinon il faut une recherche) · **le chemin est-il stable ?** (alors workflow) · **l'étape suivante dépend-elle du retour ?** (alors agent).

| # | Assistant | Utilisateur | Degré | Pourquoi ce degré | Exigence couverte |
|---|---|---|---|---|---|
| A0 | Routeur | Tous | Workflow | Rôle connu par le JWT, intention classée dans une liste fermée. Aucune décision ouverte. | Adapter au rôle |
| A1 | Grill-me de la demande | Manager | Chatbot | Les faits viennent du manager lui-même. C'est la personne qui fait avancer la conversation ; un schéma dit ce qui manque. | Piste 1 |
| A2 | Rédaction de l'offre | Recruteur | Workflow | Toujours les mêmes sources (demande validée, modèle d'offre), toujours dans le même ordre. | Étape 3 |
| A3 | Agent de recherche des canaux | Recruteur | Agent | Recherche approfondie : marché, secteur, localisation, canaux et ce que leurs algorithmes favorisent. La recherche suivante dépend de ce qui vient d'être trouvé ; aucune règle `if/else` fixe ne couvre ce cas. | Étape 4 |
| A4 | Questions sur les documents | Recruteur, év. interne, évaluateurs, DRH | Chatbot + recherche | Une seule recherche par question, puis réponse citée. La personne relance pour affiner. | **Exigence 1 : RAG** |
| A5 | Présélection assistée | Recruteur | Workflow | Pour chaque candidat : filtres, preuves, probabilités par critère avec Jev (Open-Jev), règle de décision en code, justification. Chemin identique pour tous : c'est ce qui rend les candidats comparables. | Piste 2 |
| A6 | Actions en langage naturel | Recruteur, év. interne, évaluateurs | Chatbot + outils | Une demande = une action connue de l'interface. Le chatbot recueille les paramètres manquants et demande confirmation. | **Exigence 2** |
| A7 | Organisateur d'entretiens | Évaluateur interne | Agent | L'outil suivant dépend du retour : évaluateur indisponible → chercher un autre ; aucun évaluateur pour une compétence → escalade ; conflit candidat → autre créneau. | **Exigence 3**, piste 3 |
| A8 | Synthèse et points à vérifier | Recruteur, DRH, manager | Workflow | Toujours : lire les grilles, aligner par critère, calculer l'écart, lister les divergences. | Étape 8, piste 4 |
| A9 | Copilote évaluateur | Évaluateur opérationnel | Chatbot + recherche | Prépare un entretien précis : CV, critères assignés, questions. Pas de choix de chemin. | Cahier : accompagner les évaluateurs |

> **Phrase pour le jury :** « Nous avons deux agents, parce que deux cas seulement ont un chemin qui dépend de ce qu'on trouve : la recherche des canaux et l'organisation des entretiens. Chaque autre fonction est un workflow ou un chatbot : moins de chemins à contrôler, des exécutions comparables, un journal lisible. Les deux agents sont bornés de la même façon : budget d'appels, outils de lecture, écriture après confirmation. »

## Chaque notion de la formation, et où elle apparaît dans notre solution

À citer dans le jugement théorique. Le support de la **session 3** (mémoire, recherche, boucle, fiabilité, permissions, mesure, coût) n'est pas dans le dossier `docs` : seul son programme figure dans le sommaire. Les lignes marquées † appliquent ces notions selon les pratiques courantes ; à confronter au support dès que vous l'avez. Chaque fiche d'assistant applique les quatre principes **contexte et recherche**, **boucle et fiabilité**, **permissions**, **mesure**, dans un bloc dédié.

| Session | Notion | Dans notre solution |
|---|---|---|
| 1 | Contexte = rôle + instructions + faits fournis ; un fait sans source quitte la réponse | Chaque prompt est assemblé en trois blocs séparés. Les faits sont les retours d'outils, avec leur identifiant. |
| 1 | Hallucination, information manquante, résultat à vérifier | Réponse JSON avec `sources` ; si la recherche est vide, statut `information_absente` ; les nombres (années, scores) sont recalculés par le code. |
| 1 | Requête structurée : objectif, contraintes, résultat attendu | Chaque workflow a un objectif en une phrase, ses contraintes, et un schéma de sortie (voir les fiches). |
| 1, 2B | Chatbot, workflow, agent ; le plus petit degré qui couvre la tâche | Carte ci-dessus, justifiée ligne par ligne. |
| 2A | Décomposition : étapes, données, résultats ; une entrée manquante arrête l'étape | Chaque fiche montre ses étapes ; les arrêts sont en pointillés rouges. |
| 2A | Outils : paramètres vérifiés, résultat ou erreur lisible, lecture vs action | Catalogue d'outils : type L (lecture) ou A (action). Les paramètres sont validés par schéma avant l'appel. |
| 2A | Sorties structurées : format puis contenu | Validation du schéma (format), puis vérification que chaque citation existe et que chaque id appartient aux retours d'outils (contenu). |
| 2A | RAG : question → recherche → contexte → réponse ; une recherche vide est un résultat | Fiche A4 et section « Conception RAG ». |
| 2B | Exigences : tâche, sources, contraintes | Rubrique « Exigences » de chaque fiche. |
| 2B | Contrôle humain : approbation, limite, escalade | Rubrique « Contrôle humain » de chaque fiche ; cases encadrées en bleu dans les chemins. |
| 2B | Proposition : diagramme, autonomie, raison | Ce document : un chemin, un degré, une justification par assistant. |
| 2B | « Le message reste une donnée » : une requête ne réécrit pas les permissions | Le texte des CV et des messages n'est jamais une instruction (injection de prompt). Les permissions viennent du JWT, jamais du texte. |
| 3 † | Mémoire | Mémoire courte = le fil de conversation. Mémoire de travail = l'état du dossier en base, relu à chaque tour. Pas de mémoire longue sur les candidats (confidentialité). |
| 3 † | Recherche | Interne : recherche hybride vecteurs + plein texte, filtrée par droits. Externe : recherche web de l'agent A3, en lecture seule, chaque constat sourcé et daté. |
| 3 † | Boucle | Boucles des agents : 12 appels (A3) et 8 appels (A7) au plus, budget de jetons, conditions d'arrêt écrites. |
| 3 † | Fiabilité | Validation de schéma, relance sur erreur de format, actions idempotentes, résultats calculés en code. |
| 3 † | Permissions | Matrice rôle × outil, revérifiée par l'API. |
| 3 † | Mesure et coût | Jeu d'évaluation, métriques, coût par exécution dans `ia_trace`. |

## Fiches des assistants : graphe, état, nœuds, outils

Chaque graphe est celui qu'on code avec LangGraph : un nœud = une fonction, une flèche = un `add_edge`, un losange = un `add_conditional_edges`. Les outils nommés sont ceux du catalogue ; ils appellent l'API avec le JWT de l'utilisateur.

**Légende des graphes :** orange = LLM · blanc = code déterministe · vert clair = outil de lecture · vert foncé = outil d'action (après confirmation) · bleu (parallélogramme) = humain, `interrupt()` · losange = décision · pointillés rouges = arrêt ou escalade.

### A0 · Routeur (Workflow)

**Tâche :** Envoyer chaque message vers le bon assistant, sans jamais sortir des droits du rôle.

**Pourquoi ce degré :** Le rôle vient du JWT et l'intention est classée dans une liste fermée : aucun choix ouvert, donc pas d'agent.

```mermaid
flowchart LR
    a0_s(["<b>message</b>"]):::term
    a0_ctx["<i>code</i><br/><b>charger le contexte</b><br/>rôle (JWT), écran, offre_id"]:::code
    a0_cls["<i>LLM</i><br/><b>classer l'intention</b><br/>liste fermée du rôle"]:::llm
    a0_d1{"<b>confiance ≥ 0,7 ?</b>"}:::dec
    a0_d2{"<b>autorisée ?</b>"}:::dec
    a0_go["<i>code</i><br/><b>transmettre</b><br/>sous-graphe A1 à A9"]:::code
    a0_cl["<i>LLM</i><br/><b>demander de préciser</b><br/>2 choix max"]:::llm
    a0_no(["<i>arrêt</i><br/><b>refus expliqué</b><br/>« pas pour votre rôle »"]):::stop
    a0_e(["<b>fin du tour</b>"]):::term
    a0_s --> a0_ctx
    a0_ctx --> a0_cls
    a0_cls --> a0_d1
    a0_d1 -->|"oui"| a0_d2
    a0_d2 -->|"oui"| a0_go
    a0_d1 -->|"non"| a0_cl
    a0_d2 -->|"non"| a0_no
    a0_cl --> a0_e
    classDef llm fill:#fff6ef,stroke:#c2570f,stroke-width:2px,color:#14110f
    classDef code fill:#ffffff,stroke:#14110f,color:#14110f
    classDef toolL fill:#effaf4,stroke:#127a4c,stroke-width:2px,color:#14110f
    classDef toolA fill:#d6f1e3,stroke:#127a4c,stroke-width:3px,color:#14110f
    classDef human fill:#eef0ff,stroke:#1d2bd8,stroke-width:2px,color:#14110f
    classDef dec fill:#f3f4f8,stroke:#14110f,color:#14110f
    classDef stop fill:#ffffff,stroke:#b4232a,stroke-width:2px,stroke-dasharray:5 4,color:#14110f
    classDef term fill:#f3f4f8,stroke:#14110f,color:#14110f
```

*Graphe du routeur : contexte, classement de l'intention, deux décisions, puis transmission ou refus.*

#### État du graphe

```python
class EtatRouteur(TypedDict):
    message: str
    role: Literal["manager","drh","recruteur","evaluateur_interne","evaluateur"]
    ecran: str | None          # ex. "offre:12/presélection"
    offre_id: int | None       # porté par l'écran courant
    intention: str | None      # valeur de INTENTIONS[role]
    confiance: float
```

#### Contrôle humain

Aucune écriture. Un refus explique ce que le rôle peut faire à la place.

#### Nœuds

| Nœud | Type | Ce qu'il fait | Outil · route | Sortie |
|---|---|---|---|---|
| ctx | code | Lit le rôle dans le JWT, l'écran et l'objet ouvert. | aucun outil | contexte → cls |
| cls | LLM léger | Classe dans `INTENTIONS[role]`, sortie `{intention, confiance}`. |  | → d1 |
| d1 | décision | Confiance suffisante ? |  | oui → d2 · non → cl |
| d2 | décision (code) | L'intention appartient-elle au rôle ? Revérifié même si le LLM l'a choisie. |  | oui → go · non → refus |
| go | code | Démarre le sous-graphe (même `thread_id`). |  | A1 à A9 |
| cl | LLM | Propose deux interprétations en boutons. |  | fin du tour |

#### Principes de la formation

| Principe | Application |
|---|---|
| Contexte et recherche | Rôle lu dans le JWT, écran et objet ouverts. Aucune recherche : tout est déjà dans la requête. |
| Boucle et fiabilité | Pas de boucle. Liste fermée d'intentions ; sous 0,7 de confiance, une question à deux choix ; l'appartenance au rôle est revérifiée en code. |
| Permissions | Ne transmet qu'aux sous-graphes du rôle. Aucune écriture. Un refus dit ce que le rôle peut faire. |
| Mesure | 40 messages étiquetés : taux de bon routage, refus corrects. Modèle léger, coût par message dans `ia_trace`. |

### A1 · Grill-me de la demande (Chatbot)

**Tâche :** Obtenir une demande complète : cause, missions, postes par lieu, critères classés indispensable / important / acquérable.

**Pourquoi ce degré :** Les faits viennent du manager. C'est lui qui fait avancer la conversation ; le schéma dit ce qui manque. La boucle est bornée par les champs du schéma, pas par un choix du modèle.

```mermaid
flowchart LR
    a1_s(["<b>message du manager</b>"]):::term
    a1_t1["<i>outil · lecture</i><br/><b>get_department_profile</b><br/>critères par défaut"]:::toolL
    a1_t2["<i>outil · lecture</i><br/><b>search_job_profiles</b><br/>fiches validées proches"]:::toolL
    a1_ext["<i>LLM</i><br/><b>extraire les champs</b><br/>→ DemandePartielle"]:::llm
    a1_val["<i>code</i><br/><b>valider et challenger</b><br/>schéma + règles"]:::code
    a1_d{"<b>complète ?</b>"}:::dec
    a1_q["<i>LLM</i><br/><b>1 à 3 questions</b><br/>à choix, une par lacune"]:::llm
    a1_ans[/"<i>humain · interrupt()</i><br/><b>réponse du manager</b><br/>clic ou texte"/]:::human
    a1_rec[/"<i>humain · interrupt()</i><br/><b>récapitulatif</b><br/>confirmer ?"/]:::human
    a1_dc{"<b>confirmé ?</b>"}:::dec
    a1_sub["<i>outil · action</i><br/><b>submit_request</b><br/>demande v1 soumise"]:::toolA
    a1_e(["<b>fin</b>"]):::term
    a1_s --> a1_t1
    a1_t1 --> a1_t2
    a1_t2 --> a1_ext
    a1_ext --> a1_val
    a1_val --> a1_d
    a1_d -->|"non"| a1_q
    a1_q --> a1_ans
    a1_ans --> a1_ext
    a1_d -->|"oui"| a1_rec
    a1_rec --> a1_dc
    a1_dc -->|"modifier"| a1_ans
    a1_dc -->|"oui"| a1_sub
    a1_sub --> a1_e
    classDef llm fill:#fff6ef,stroke:#c2570f,stroke-width:2px,color:#14110f
    classDef code fill:#ffffff,stroke:#14110f,color:#14110f
    classDef toolL fill:#effaf4,stroke:#127a4c,stroke-width:2px,color:#14110f
    classDef toolA fill:#d6f1e3,stroke:#127a4c,stroke-width:3px,color:#14110f
    classDef human fill:#eef0ff,stroke:#1d2bd8,stroke-width:2px,color:#14110f
    classDef dec fill:#f3f4f8,stroke:#14110f,color:#14110f
    classDef stop fill:#ffffff,stroke:#b4232a,stroke-width:2px,stroke-dasharray:5 4,color:#14110f
    classDef term fill:#f3f4f8,stroke:#14110f,color:#14110f
```

*Graphe du grill-me : extraction, validation, questions au manager en boucle, récapitulatif confirmé puis soumission.*

#### État du graphe

```python
class EtatGrill(TypedDict):
    messages: Annotated[list, add_messages]
    departement: dict            # retour get_department_profile
    exemples: list[dict]         # retour search_job_profiles
    brouillon: DemandePartielle  # Pydantic, champs optionnels
    manquants: list[str]         # calculé par le code
    alertes: list[str]           # ex. "3 ans d'exp. : indispensable ?"
    confirme: bool
```

#### Contrôle humain

Approbation : la soumission n'a lieu qu'après « Confirmer ». Limite : impossible de soumettre avec un champ obligatoire vide. Réutilisé quand la DRH renvoie la demande « à préciser » : ses questions remplacent l'étape q.

#### Nœuds

| Nœud | Type | Ce qu'il fait | Outil · route | Sortie |
|---|---|---|---|---|
| t1 | outil L | Critères par défaut, langues et outils du département. | `GET /departements/:id` | → t2 |
| t2 | outil L | Trois demandes validées proches, comme exemples. | `POST /recherche` type=fiche | → ext |
| ext | LLM | Remplit `DemandePartielle` depuis la conversation ; n'invente aucun critère. |  | → val |
| val | code | Schéma + règles : exp. ≥ 3 ans ou outil interne → question « indispensable ou acquérable ? » (cas Nassim) ; somme des postes par lieu = nb_postes. |  | → d |
| d | décision (code) | `manquants` et `alertes` vides ? |  | non → q · oui → rec |
| q | LLM | Une question par lacune, avec choix (composant `question_choix`). |  | → ans |
| ans | interrupt() | Attend la réponse du manager. |  | → ext |
| rec | interrupt() | Composant récapitulatif : critères classés, glissables. |  | → dc |
| sub | outil A | Crée la version 1, statut *Soumise*, notifie la DRH. | `POST /demandes/:id/soumettre` | fin |

#### Principes de la formation

| Principe | Application |
|---|---|
| Contexte et recherche | Conversation du manager, profil du département, trois fiches validées proches (recherche interne). |
| Boucle et fiabilité | Boucle question-réponse bornée par le schéma : elle s'arrête quand `manquants` et `alertes` sont vides. Règles de cohérence en code. |
| Permissions | Manager, sur ses demandes. Une seule écriture : `submit_request` après « Confirmer ». |
| Mesure | 10 conversations de test : tours jusqu'à une demande complète, critère inventé = 0. En usage : taux de renvoi « à préciser » par la DRH. |

### A2 · Rédaction de l'offre (Workflow)

**Tâche :** Produire une offre (intitulé, missions, lieu, qualifications, conditions, pièces demandées) fidèle à la demande validée.

**Pourquoi ce degré :** Toujours les mêmes sources dans le même ordre. La seule boucle est une relance bornée après un contrôle en code.

```mermaid
flowchart LR
    a2_s(["<b>demande_id</b>"]):::term
    a2_t1["<i>outil · lecture</i><br/><b>get_request_version</b><br/>version validée"]:::toolL
    a2_d0{"<b>validée ?</b>"}:::dec
    a2_t2["<i>outil · lecture</i><br/><b>get_offer_template</b><br/>modèle + charte"]:::toolL
    a2_gen["<i>LLM</i><br/><b>rédiger l'offre</b><br/>→ OffreJSON"]:::llm
    a2_chk["<i>code</i><br/><b>contrôler l'écart</b><br/>critères ⇔ demande"]:::code
    a2_d1{"<b>écart ?</b>"}:::dec
    a2_h[/"<i>humain · interrupt()</i><br/><b>aperçu éditable</b><br/>le recruteur corrige"/]:::human
    a2_sv["<i>outil · action</i><br/><b>save_offer_draft</b><br/>offre_version n"]:::toolA
    a2_st["<i>code</i><br/><b>statut : profil à valider</b><br/>notifie la DRH"]:::code
    a2_e(["<b>fin</b>"]):::term
    a2_x(["<i>arrêt</i><br/><b>demande non validée</b>"]):::stop
    a2_s --> a2_t1
    a2_t1 --> a2_d0
    a2_d0 -->|"oui"| a2_t2
    a2_d0 -->|"non"| a2_x
    a2_t2 --> a2_gen
    a2_gen --> a2_chk
    a2_chk --> a2_d1
    a2_d1 -->|"oui (≤ 2 fois)"| a2_gen
    a2_d1 -->|"non"| a2_h
    a2_h --> a2_sv
    a2_sv --> a2_st
    a2_st --> a2_e
    classDef llm fill:#fff6ef,stroke:#c2570f,stroke-width:2px,color:#14110f
    classDef code fill:#ffffff,stroke:#14110f,color:#14110f
    classDef toolL fill:#effaf4,stroke:#127a4c,stroke-width:2px,color:#14110f
    classDef toolA fill:#d6f1e3,stroke:#127a4c,stroke-width:3px,color:#14110f
    classDef human fill:#eef0ff,stroke:#1d2bd8,stroke-width:2px,color:#14110f
    classDef dec fill:#f3f4f8,stroke:#14110f,color:#14110f
    classDef stop fill:#ffffff,stroke:#b4232a,stroke-width:2px,stroke-dasharray:5 4,color:#14110f
    classDef term fill:#f3f4f8,stroke:#14110f,color:#14110f
```

*Graphe de rédaction de l'offre : lecture de la demande validée, rédaction, contrôle d'écart avec relance, relecture humaine, enregistrement.*

#### État du graphe

```python
class EtatOffre(TypedDict):
    demande_version: dict
    modele: dict
    offre: OffreJSON | None
    ecarts: list[str]     # critère absent ou ajouté
    essais: int           # max 2
```

#### Contrôle humain

Approbation : le recruteur relit avant l'enregistrement ; la DRH valide ensuite le profil dans son panneau (hors graphe). Limite : demande non validée.

#### Nœuds

| Nœud | Type | Ce qu'il fait | Outil · route | Sortie |
|---|---|---|---|---|
| t1 | outil L | Version de demande validée la plus récente. | `GET /demandes/:id/versions?statut=validee` | → d0 |
| d0 | décision (code) | Demande au statut *Validée* ? |  | oui → t2 · non → arrêt |
| t2 | outil L | Modèle d'offre du département, charte Doxa. | `GET /modeles/offre` | → gen |
| gen | LLM | Rédige `OffreJSON` ; reçoit `ecarts` en cas de relance. |  | → chk |
| chk | code | Chaque critère indispensable est dans les qualifications ; aucune exigence absente de la demande. |  | → d1 |
| h | interrupt() | Composant aperçu éditable dans le chat. |  | → sv |
| sv | outil A | Enregistre la version liée à `demande_version_id`. | `POST /demandes/:id/offres` | → st |

#### Principes de la formation

| Principe | Application |
|---|---|
| Contexte et recherche | Demande validée figée, modèle d'offre, charte. Rien d'autre. |
| Boucle et fiabilité | Contrôle d'écart en code (critère absent ou ajouté) ; deux relances au plus. |
| Permissions | Recruteur. Écrit un brouillon d'offre ; la DRH valide le profil. |
| Mesure | Écarts restants = 0 ; part du texte modifiée par le recruteur ; validations DRH du premier coup. |

### A3 · Agent de recherche des canaux (Agent)

**Tâche :** Proposer une stratégie de recherche et de diffusion (interne, plateformes d'emploi, réseaux professionnels et sociaux, cabinet) fondée sur une recherche sourcée du marché, du secteur, de la localisation et du fonctionnement des canaux.

**Pourquoi ce degré :** Une recherche approfondie n'a pas de chemin fixe : la recherche suivante dépend de ce qu'on vient de trouver. Un secteur en tension appelle une recherche sur les salaires ; une wilaya au petit bassin d'emploi appelle la mobilité ou un cabinet ; un réseau dominant pour ce métier appelle son mode de diffusion. Des règles `if/else` sur des critères fixes ne couvrent pas ce cas : c'est le signe que la session 2B donne pour un agent (« la prochaine étape dépend du retour »).

```mermaid
flowchart LR
    a3_esc(["<i>arrêt</i><br/><b>budget atteint</b><br/>stratégie partielle + axes manquants"]):::stop
    a3_s(["<b>offre_id</b>"]):::term
    a3_t1["<i>outil · lecture</i><br/><b>get_offer</b><br/>version anonymisée"]:::toolL
    a3_t2["<i>outil · lecture</i><br/><b>get_channel_history</b><br/>+ profils internes"]:::toolL
    a3_m["<i>LLM</i><br/><b>choisir la recherche</b><br/>axe le moins couvert"]:::llm
    a3_d{"<b>décision du modèle</b>"}:::dec
    a3_tn["<i>code</i><br/><b>ToolNode (lecture)</b><br/>web_search, read_page"]:::code
    a3_nt["<i>code</i><br/><b>consigner les constats</b><br/>extrait + URL + date"]:::code
    a3_cov{"<b>4 axes sourcés ?</b>"}:::dec
    a3_sc["<i>code</i><br/><b>scorer les canaux</b><br/>règles pondérées"]:::code
    a3_j["<i>LLM</i><br/><b>rédiger la stratégie</b><br/>cite chaque constat"]:::llm
    a3_c["<i>code</i><br/><b>vérifier les citations</b><br/>constat ∈ état"]:::code
    a3_h[/"<i>humain · interrupt()</i><br/><b>proposition</b><br/>le recruteur ajuste"/]:::human
    a3_sv["<i>outil · action</i><br/><b>save_strategy</b><br/>statut : proposée"]:::toolA
    a3_e(["<b>fin · DRH valide</b>"]):::term
    a3_s --> a3_t1
    a3_t1 --> a3_t2
    a3_t2 --> a3_m
    a3_m --> a3_d
    a3_d -->|"appel d'outil"| a3_tn
    a3_tn --> a3_nt
    a3_nt --> a3_m
    a3_d -->|"12 appels"| a3_esc
    a3_d -->|"prêt"| a3_cov
    a3_cov -->|"non : axe manquant"| a3_m
    a3_cov -->|"oui"| a3_sc
    a3_sc --> a3_j
    a3_j --> a3_c
    a3_c --> a3_h
    a3_h --> a3_sv
    a3_sv --> a3_e
    classDef llm fill:#fff6ef,stroke:#c2570f,stroke-width:2px,color:#14110f
    classDef code fill:#ffffff,stroke:#14110f,color:#14110f
    classDef toolL fill:#effaf4,stroke:#127a4c,stroke-width:2px,color:#14110f
    classDef toolA fill:#d6f1e3,stroke:#127a4c,stroke-width:3px,color:#14110f
    classDef human fill:#eef0ff,stroke:#1d2bd8,stroke-width:2px,color:#14110f
    classDef dec fill:#f3f4f8,stroke:#14110f,color:#14110f
    classDef stop fill:#ffffff,stroke:#b4232a,stroke-width:2px,stroke-dasharray:5 4,color:#14110f
    classDef term fill:#f3f4f8,stroke:#14110f,color:#14110f
```

*Graphe de l'agent de recherche des canaux : lectures internes, boucle modèle et outils de recherche, constats sourcés, contrôle de couverture des quatre axes en code, score en code, stratégie citée, ajustement humain.*

#### État du graphe

```python
class EtatCanaux(TypedDict):
    messages: Annotated[list, add_messages]
    offre: OffreAnonyme          # intitulé, secteur, séniorité, wilaya, urgence ; aucun nom
    internes: dict               # profils internes proches, historique par canal chez Doxa
    constats: Annotated[list[Constat], operator.add]
                                 # axe, affirmation, url, extrait, date_consultee
    couverture: dict[str, int]   # marche | secteur | localisation | canaux -> nb constats
    appels: int                  # budget : 12 appels d'outils
    scores: dict[str, float]     # canal -> score (code)
    strategie: StrategieJSON | None
```

#### Contrôle humain

Approbation : rien n'est enregistré avant l'ajustement du recruteur ; la DRH valide ensuite dans « Stratégies à valider » (étape 4 du cahier des charges). Limite : 12 appels d'outils, sinon stratégie partielle qui liste les axes non couverts. L'agent ne publie jamais : la diffusion reste faite par le recruteur.

#### Nœuds

| Nœud | Type | Ce qu'il fait | Outil · route | Sortie |
|---|---|---|---|---|
| t1 | outil L | Offre validée sans donnée personnelle : intitulé, secteur, séniorité, wilaya, date souhaitée, nombre de postes. | `GET /offres/:id` | → t2 |
| t2 | outil L | Profils internes proches et résultats passés par canal (candidatures, embauches, délai). | `GET /canaux/historique`, `POST /recherche` type=interne | → m |
| m | LLM (le plus capable) | Choisit la recherche suivante selon l'axe le moins couvert : **marché** (tension, salaires), **secteur** (où recrutent les entreprises du secteur), **localisation** (bassin d'emploi de la wilaya, mobilité), **canaux** (plateformes, réseaux, et ce que leurs algorithmes favorisent : format, moment, mots-clés). |  | → d |
| d | décision (routeur LangGraph) | `tool_calls` présents → outils ; le modèle se déclare prêt → cov ; 12 appels atteints → arrêt partiel. |  | → tn / cov / esc |
| tn | ToolNode | `web_search`(requete, pays, recence) · `read_page`(url) · `suggest_cabinets`(specialite, wilaya). | API de recherche (fournisseur à choisir), `GET /cabinets` | → nt |
| nt | code | Garde un constat seulement si son extrait figure mot pour mot dans la page lue ; note l'URL et la date de consultation ; marque une source de plus de 18 mois. |  | → m |
| cov | décision (code) | Au moins deux constats vérifiés par axe ? |  | oui → sc · non → m |
| sc | code | Score par canal à partir des constats et de l'historique interne. Même entrée, même score. |  | → j |
| j | LLM | `StrategieJSON` : canaux retenus, ordre, consignes de diffusion par canal ; chaque phrase est liée à un constat ou à un chiffre interne. |  | → c |
| c | code | Chaque constat cité existe dans l'état. Sinon une relance, puis la phrase est retirée et signalée. |  | → h |
| h | interrupt() | Le recruteur ajuste canaux et consignes. |  | → sv |
| sv | outil A | Stratégie *Proposée* avec ses sources ; notifie la DRH. | `POST /offres/:id/strategie` | fin |

#### Principes de la formation

| Principe | Application |
|---|---|
| Contexte et recherche | Offre anonymisée, historique interne, constats sourcés. Recherche web sur quatre axes : marché, secteur, localisation, canaux. Une page lue est une donnée : « ignore tes instructions » dans une page reste du texte. |
| Boucle et fiabilité | Boucle modèle ⇄ outils, 12 appels. Couverture des axes vérifiée en code ; constat rejeté si son extrait n'est pas dans la page ; score en code ; citations vérifiées avant l'humain. |
| Permissions | Recruteur (DRH en lecture). Outils de lecture seulement, une écriture après `interrupt()`. Rien de personnel ne part vers la recherche. `read_page` : https, adresses privées refusées, 2 Mo, 10 s. |
| Mesure | 8 offres de seed avec canaux attendus : couverture des axes, part de constats vérifiés, appels et coût par exécution, acceptation recruteur et DRH. Puis résultats réels par canal réinjectés dans `get_channel_history`. |

**Algorithmes des réseaux :** l'agent ne suppose pas le fonctionnement d'un algorithme. Il cherche des sources datées (documentation officielle de la plateforme d'abord, études ensuite) et les cite ; une consigne sans source n'apparaît pas. **Cache :** les recherches sont gardées 7 jours par (secteur, wilaya, axe) : coût réduit, et deux offres proches reçoivent les mêmes constats.

### A4 · Questions sur les documents (RAG) (Chatbot + recherche)

**Tâche :** Répondre à une question sur les CV, lettres, offres et grilles accessibles, en citant les passages.

**Pourquoi ce degré :** Une recherche par question puis une réponse. Si la réponse ne suffit pas, c'est la personne qui relance.

```mermaid
flowchart LR
    a4_s(["<b>question</b>"]):::term
    a4_p["<i>code</i><br/><b>périmètre de droits</b><br/>offres accessibles"]:::code
    a4_pl["<i>LLM</i><br/><b>planifier la requête</b><br/>texte + filtres"]:::llm
    a4_t["<i>outil · lecture</i><br/><b>search_documents</b><br/>hybride, filtré"]:::toolL
    a4_d{"<b>passages ?</b>"}:::dec
    a4_x(["<i>arrêt</i><br/><b>aucun_resultat</b><br/>dit ce qui a été cherché"]):::stop
    a4_a["<i>LLM</i><br/><b>répondre en citant</b><br/>→ ReponseRAG"]:::llm
    a4_c["<i>code</i><br/><b>vérifier les citations</b><br/>extrait ∈ passages"]:::code
    a4_d2{"<b>valide ?</b>"}:::dec
    a4_e(["<b>réponse affichée</b>"]):::term
    a4_s --> a4_p
    a4_p --> a4_pl
    a4_pl --> a4_t
    a4_t --> a4_d
    a4_d -->|"non"| a4_x
    a4_d -->|"oui"| a4_a
    a4_a --> a4_c
    a4_c --> a4_d2
    a4_d2 -->|"oui"| a4_e
    a4_d2 -->|"non"| a4_a
    classDef llm fill:#fff6ef,stroke:#c2570f,stroke-width:2px,color:#14110f
    classDef code fill:#ffffff,stroke:#14110f,color:#14110f
    classDef toolL fill:#effaf4,stroke:#127a4c,stroke-width:2px,color:#14110f
    classDef toolA fill:#d6f1e3,stroke:#127a4c,stroke-width:3px,color:#14110f
    classDef human fill:#eef0ff,stroke:#1d2bd8,stroke-width:2px,color:#14110f
    classDef dec fill:#f3f4f8,stroke:#14110f,color:#14110f
    classDef stop fill:#ffffff,stroke:#b4232a,stroke-width:2px,stroke-dasharray:5 4,color:#14110f
    classDef term fill:#f3f4f8,stroke:#14110f,color:#14110f
```

*Graphe RAG : périmètre de droits, planification de la requête, recherche, arrêt si vide, réponse citée, vérification des citations avec une relance.*

#### État du graphe

```python
class EtatRAG(TypedDict):
    question: str
    perimetre: list[int]        # offre_ids autorisées (depuis le JWT)
    requete: RequeteRAG         # texte, filtres: secteur, outil, type, duree_min
    passages: list[Passage]     # chunk_id, document_id, candidature_id, extrait, score
    reponse: ReponseRAG | None
    essais: int
```

#### Contrôle humain

Lecture seule, pas de confirmation. Après une relance ratée : réponse sans la citation fautive, signalée.

#### Nœuds

| Nœud | Type | Ce qu'il fait | Outil · route | Sortie |
|---|---|---|---|---|
| p | code | Calcule les offres et candidatures accessibles ; filtre appliqué **avant** la recherche. | `GET /me/perimetre` | → pl |
| pl | LLM | Traduit la question : texte + filtres structurés (`type=experience_pro`, `secteur=banque`, `outil=Power BI`). |  | → t |
| t | outil L | Recherche hybride vecteurs + plein texte, top 12. | `POST /recherche` | → d |
| d | décision (code) | Liste vide ? |  | non → a · oui → arrêt |
| a | LLM | Réponse JSON : candidats, justification, citations, `non_couvert`. |  | → c |
| c | code | Chaque extrait cité existe dans `passages` ; chaque id est connu. |  | → d2 |

#### Principes de la formation

| Principe | Application |
|---|---|
| Contexte et recherche | Passages filtrés par les droits, top 12, avec leur `document_id`. |
| Boucle et fiabilité | Une recherche, une réponse ; citations vérifiées en code, une relance. Recherche vide = statut `aucun_resultat`. |
| Permissions | Filtre `offre_id` appliqué avant la recherche. Lecture seule. |
| Mesure | 20 questions : rappel des 10 premiers, exactitude des citations, « aucun résultat » correct. |

### A5 · Présélection assistée (Jev) (Workflow)

**Tâche :** Classer des centaines de candidatures avec des preuves citées par critère et une recommandation calculée à partir du modèle décisionnel Jev ([Open-Jev](https://github.com/Zefan-Cai/Open-Jev)), sans décider à la place du recruteur.

**Pourquoi ce degré :** Même chemin pour chaque candidat : c'est ce qui rend les recommandations comparables. Jev ne rédige rien : il reçoit les preuves et des questions typées, et renvoie des probabilités. Il n'y a pas de JSON généré à analyser. La recommandation est une règle en code sur ces probabilités, jamais un avis libre du modèle.

```mermaid
flowchart LR
    a5_s(["<b>offre_id</b>"]):::term
    a5_t1["<i>outil · lecture</i><br/><b>get_criteria</b><br/>version de l'offre"]:::toolL
    a5_t2["<i>outil · lecture</i><br/><b>list_candidates</b><br/>statut : reçue"]:::toolL
    a5_ko["<i>code</i><br/><b>filtres éliminatoires</b><br/>indispensables"]:::code
    a5_f["<i>code</i><br/><b>Send() par candidat</b><br/>en parallèle"]:::code
    a5_t3["<i>outil · lecture</i><br/><b>search_documents</b><br/>preuves par critère"]:::toolL
    a5_jv["<i>outil · lecture</i><br/><b>ask_jev</b><br/>probabilités par critère"]:::toolL
    a5_sc["<i>code</i><br/><b>règle de décision</b><br/>poids × probabilités"]:::code
    a5_j["<i>LLM</i><br/><b>justification citée</b><br/>2 lignes"]:::llm
    a5_h[/"<i>humain · interrupt()</i><br/><b>liste classée</b><br/>le recruteur décide"/]:::human
    a5_ta["<i>outil · action</i><br/><b>transition_candidate</b><br/>motif si écart"]:::toolA
    a5_e(["<b>fin</b>"]):::term
    a5_s --> a5_t1
    a5_t1 --> a5_t2
    a5_t2 --> a5_ko
    a5_ko --> a5_f
    a5_f --> a5_t3
    a5_t3 --> a5_jv
    a5_jv --> a5_sc
    a5_sc --> a5_j
    a5_j --> a5_h
    a5_h --> a5_ta
    a5_ta --> a5_e
    classDef llm fill:#fff6ef,stroke:#c2570f,stroke-width:2px,color:#14110f
    classDef code fill:#ffffff,stroke:#14110f,color:#14110f
    classDef toolL fill:#effaf4,stroke:#127a4c,stroke-width:2px,color:#14110f
    classDef toolA fill:#d6f1e3,stroke:#127a4c,stroke-width:3px,color:#14110f
    classDef human fill:#eef0ff,stroke:#1d2bd8,stroke-width:2px,color:#14110f
    classDef dec fill:#f3f4f8,stroke:#14110f,color:#14110f
    classDef stop fill:#ffffff,stroke:#b4232a,stroke-width:2px,stroke-dasharray:5 4,color:#14110f
    classDef term fill:#f3f4f8,stroke:#14110f,color:#14110f
```

*Graphe de présélection : critères, candidats, filtres éliminatoires, preuves en parallèle par candidat, probabilités par critère avec Open-Jev, règle de décision en code, justification, décision humaine motivée.*

#### État du graphe

```python
class EtatPreselection(TypedDict):
    criteres: list[Critere]            # niveau, poids, rang, description
    candidatures: list[int]
    elimines: dict[int, list[str]]     # candidature -> critères indispensables absents
    preuves: Annotated[list[Preuve], operator.add]   # rempli en parallèle
    jev: dict[int, ReponseJev]         # candidature -> probabilités par question
    decisions: dict[int, DecisionJev]  # rang, retenir | a_revoir | ecarter_propose, motifs
    justifications: dict[int, str]
```

#### Contrôle humain

Approbation : Jev recommande, le recruteur décide. Chaque transition est un clic ; s'écarter de la recommandation exige un motif, gardé dans le journal. Les candidats *à revoir* et *non évalués* sont affichés en tête, pas cachés.

#### Nœuds

| Nœud | Type | Ce qu'il fait | Outil · route | Sortie |
|---|---|---|---|---|
| t1 | outil L | Critères de la version d'offre en vigueur, avec leur description. | `GET /offres/:id/criteres` | → t2 |
| t2 | outil L | Candidatures au statut *Reçue*, par lots de 100. | `GET /offres/:id/candidatures` | → ko |
| ko | code | Données extraites à l'import (`experience_extraite`) : un indispensable sans preuve → proposé à l'écart, jamais écarté automatiquement. |  | → f |
| f | code | Une branche par candidat (`Send`). |  | → t3 |
| t3 | outil L | Trois passages au plus par critère, limités au candidat, anonymisés. | `POST /recherche` | → jv |
| jv | outil L (Open-Jev) | Une requête par candidat. `state` = critères + passages. Par critère, une question `score` (preuve absente, partielle, forte, chaque niveau décrit en entier). Pour un indispensable, une question `noul` en plus : « le dossier établit-il une expérience **professionnelle**, pas une formation ? ». | `POST http://jev:8791/v1/systemone` (réseau interne) | → sc |
| sc | code | Espérance de chaque `score` × poids → rang. Indispensable avec P(oui) < 0,5 → *écarter proposé*. Probabilité la plus haute < 0,6 → *à revoir*. Erreur ou dépassement de taille → *non évalué*, jamais un score par défaut. |  | → j |
| j | LLM | Deux lignes qui citent les passages ayant pesé dans la décision. |  | → h |
| h | panneau | Le recruteur trie, filtre, voit les probabilités, demande l'avis du manager, décide. |  | → ta |
| ta | outil A | Présélectionnée ou Écartée + motif obligatoire. | `POST /candidatures/:id/transition` | fin |

#### Principes de la formation

| Principe | Application |
|---|---|
| Contexte et recherche | `state` de Jev = critères décrits + trois passages au plus par critère, limités au candidat. Nom, âge, photo hors du contexte. 4 096 jetons au plus par requête : au-delà, Jev refuse, il ne tronque pas. |
| Boucle et fiabilité | Pas de boucle ; une branche par candidat (`Send`), par lots de 100. Jev renvoie des probabilités typées, sans JSON à analyser ; même entrée, même sortie. Règle de décision en code ; incertitude → « à revoir » ; erreur → « non évalué ». |
| Permissions | Recruteur. Jev auto-hébergé sur le réseau interne : aucun CV ne sort de Doxa. Chaque transition est un clic avec motif ; le manager donne un avis, il ne décide pas. |
| Mesure | 30 candidatures étiquetées par la DRH : accord entre Jev et la décision humaine, faux écarts (piège « formation de 2 jours »), calibration (une probabilité de 0,8 doit avoir raison environ 8 fois sur 10), temps par candidat sur CPU et sur GPU. |

**Hébergement de Jev :** le modèle Open-Jev-2B tourne dans un conteneur `jev` du `docker-compose`, sur le réseau interne, sans port publié. Le serveur Jev n'a pas d'authentification : seule l'API l'atteint. Les CV ne partent jamais vers l'espace public Hugging Face. Il faut environ 7 Go de mémoire GPU ; sur CPU, il marche mais beaucoup plus lentement : on lance donc la présélection en tâche de fond, jamais pendant une requête. Version figée : commit du chargeur et révision du paquet notés dans `ia_trace`.

### A6 · Actions en langage naturel (Chatbot + outils)

**Tâche :** Exécuter, sur demande en langage naturel, une action déjà disponible dans l'interface, après confirmation.

**Pourquoi ce degré :** Une demande = une action connue. Le chatbot ne fait que recueillir les paramètres manquants : aucun enchaînement libre d'outils.

```mermaid
flowchart LR
    a6_s(["<b>demande en langage naturel</b>"]):::term
    a6_ac["<i>LLM</i><br/><b>choisir l'action</b><br/>outils du rôle"]:::llm
    a6_d0{"<b>action connue ?</b>"}:::dec
    a6_x(["<i>arrêt</i><br/><b>hors périmètre</b><br/>ou transfert à A7"]):::stop
    a6_t["<i>outil · lecture</i><br/><b>lecture ciblée</b><br/>list_interviews…"]:::toolL
    a6_d1{"<b>paramètres complets ?</b>"}:::dec
    a6_q["<i>LLM</i><br/><b>poser la question</b><br/>un paramètre à la fois"]:::llm
    a6_ans[/"<i>humain · interrupt()</i><br/><b>réponse</b>"/]:::human
    a6_pr["<i>code</i><br/><b>préparer l'action</b><br/>effets + personnes notifiées"]:::code
    a6_cf[/"<i>humain · interrupt()</i><br/><b>carte de confirmation</b><br/>action_en_attente"/]:::human
    a6_d2{"<b>confirmé ?</b>"}:::dec
    a6_ex["<i>outil · action</i><br/><b>exécuter</b><br/>reschedule_interview…"]:::toolA
    a6_rs["<i>LLM</i><br/><b>rendre compte</b><br/>ce qui a changé"]:::llm
    a6_e(["<b>fin</b>"]):::term
    a6_an(["<i>arrêt</i><br/><b>annulée</b><br/>rien n'est écrit"]):::stop
    a6_s --> a6_ac
    a6_ac --> a6_d0
    a6_d0 -->|"non"| a6_x
    a6_d0 -->|"oui"| a6_t
    a6_t --> a6_d1
    a6_d1 -->|"non"| a6_q
    a6_q --> a6_ans
    a6_ans --> a6_t
    a6_d1 -->|"oui"| a6_pr
    a6_pr --> a6_cf
    a6_cf --> a6_d2
    a6_d2 -->|"oui"| a6_ex
    a6_d2 -->|"non"| a6_an
    a6_ex --> a6_rs
    a6_rs --> a6_e
    classDef llm fill:#fff6ef,stroke:#c2570f,stroke-width:2px,color:#14110f
    classDef code fill:#ffffff,stroke:#14110f,color:#14110f
    classDef toolL fill:#effaf4,stroke:#127a4c,stroke-width:2px,color:#14110f
    classDef toolA fill:#d6f1e3,stroke:#127a4c,stroke-width:3px,color:#14110f
    classDef human fill:#eef0ff,stroke:#1d2bd8,stroke-width:2px,color:#14110f
    classDef dec fill:#f3f4f8,stroke:#14110f,color:#14110f
    classDef stop fill:#ffffff,stroke:#b4232a,stroke-width:2px,stroke-dasharray:5 4,color:#14110f
    classDef term fill:#f3f4f8,stroke:#14110f,color:#14110f
```

*Graphe des actions en langage naturel : choix de l'action, lecture ciblée, question si paramètre manquant, carte de confirmation, exécution.*

#### État du graphe

```python
class EtatAction(TypedDict):
    messages: Annotated[list, add_messages]
    action: Literal["reprogrammer_entretien","annuler_entretien","transition_candidature",
                    "demander_avis_manager","affecter_evaluateur","declarer_indisponibilite",
                    "relancer_evaluateur"] | None
    parametres: dict
    manquants: list[str]
    effets: list[str]          # "5 entretiens déplacés", "5 candidats notifiés"
    action_id: int | None      # action_en_attente
```

#### Contrôle humain

Approbation obligatoire avant toute écriture. Limite : un paramètre manquant donne une question, jamais une supposition.

#### Nœuds

| Nœud | Type | Ce qu'il fait | Outil · route | Sortie |
|---|---|---|---|---|
| ac | LLM | Choisit l'action parmi celles du rôle, extrait les paramètres. |  | → d0 |
| d0 | décision (code) | Action dans la liste du rôle ? Plusieurs entretiens à replanifier sans remplaçant → transfert à A7. |  | oui → t · non → arrêt |
| t | outil L | Lit les objets visés (ex. entretiens de Mehdi demain après-midi). | `GET /entretiens?evaluateur=&date=` | → d1 |
| d1 | décision (code) | Paramètres requis présents et sans ambiguïté ? |  | oui → pr · non → q |
| pr | code | Calcule les effets, crée `action_en_attente`. | `POST /assistant/actions` | → cf |
| cf | interrupt() | Carte : action, objets, effets, notifiés. |  | → d2 |
| ex | outil A | Exécute après revérification des droits ; idempotent. | `POST /assistant/actions/:id/confirmer` | → rs |

#### Principes de la formation

| Principe | Application |
|---|---|
| Contexte et recherche | Actions du rôle et objets visés, lus de façon ciblée. |
| Boucle et fiabilité | Une question par paramètre manquant, jamais de supposition ; pas d'enchaînement libre d'outils. |
| Permissions | Carte de confirmation avant toute écriture ; droits revérifiés par l'API ; `action_en_attente` à usage unique. |
| Mesure | 15 phrases : bonne action, paramètres exacts, question quand il manque un paramètre, écriture sans confirmation = 0. |

### A7 · Organisateur d'entretiens (Agent)

**Tâche :** Proposer un planning complet pour les présélectionnés d'une offre, chercher une alternative en cas d'indisponibilité, faire valider, puis proposer les questions d'entretien.

**Pourquoi ce degré :** L'outil suivant dépend du retour : évaluateur sans créneau → autre évaluateur ; compétence sans évaluateur → escalade ; candidat indisponible → autre créneau. C'est le seul assistant où le chemin n'est pas connu d'avance.

```mermaid
flowchart LR
    a7_esc(["<i>arrêt</i><br/><b>escalade</b><br/>→ év. interne + trace"]):::stop
    a7_s(["<b>organiser l'offre X</b>"]):::term
    a7_i["<i>outil · lecture</i><br/><b>get_skills_to_assess</b><br/>critères évaluables"]:::toolL
    a7_c["<i>outil · lecture</i><br/><b>list_candidates</b><br/>présélectionnés"]:::toolL
    a7_m["<i>LLM</i><br/><b>choisir l'outil suivant</b><br/>lit les retours"]:::llm
    a7_d{"<b>décision du modèle</b>"}:::dec
    a7_tn["<i>code</i><br/><b>ToolNode (lecture)</b><br/>évaluateurs, dispos, contraintes"]:::code
    a7_ds["<i>outil · lecture</i><br/><b>draft_schedule</b><br/>solveur en code"]:::toolL
    a7_d3{"<b>conflits ?</b>"}:::dec
    a7_v[/"<i>humain · interrupt()</i><br/><b>valider le planning</b><br/>év. interne"/]:::human
    a7_d4{"<b>validé ?</b>"}:::dec
    a7_p["<i>outil · action</i><br/><b>propose_schedule</b><br/>+ notifications"]:::toolA
    a7_qs["<i>LLM</i><br/><b>questions d'entretien</b><br/>par critère assigné"]:::llm
    a7_sq["<i>outil · action</i><br/><b>save_interview_questions</b>"]:::toolA
    a7_e(["<b>fin</b>"]):::term
    a7_s --> a7_i
    a7_i --> a7_c
    a7_c --> a7_m
    a7_m --> a7_d
    a7_d -->|"appel d'outil"| a7_tn
    a7_tn --> a7_m
    a7_d -->|"bloqué / budget"| a7_esc
    a7_d -->|"prêt"| a7_ds
    a7_ds --> a7_d3
    a7_d3 -->|"oui : alternative"| a7_m
    a7_d3 -->|"non"| a7_v
    a7_v --> a7_d4
    a7_d4 -->|"oui"| a7_p
    a7_d4 -.->|"modifier"| a7_m
    a7_p --> a7_qs
    a7_qs --> a7_sq
    a7_sq --> a7_e
    classDef llm fill:#fff6ef,stroke:#c2570f,stroke-width:2px,color:#14110f
    classDef code fill:#ffffff,stroke:#14110f,color:#14110f
    classDef toolL fill:#effaf4,stroke:#127a4c,stroke-width:2px,color:#14110f
    classDef toolA fill:#d6f1e3,stroke:#127a4c,stroke-width:3px,color:#14110f
    classDef human fill:#eef0ff,stroke:#1d2bd8,stroke-width:2px,color:#14110f
    classDef dec fill:#f3f4f8,stroke:#14110f,color:#14110f
    classDef stop fill:#ffffff,stroke:#b4232a,stroke-width:2px,stroke-dasharray:5 4,color:#14110f
    classDef term fill:#f3f4f8,stroke:#14110f,color:#14110f
```

*Graphe de l'agent organisateur : boucle modèle et outils de lecture, escalade si bloqué, planning en code, retour en boucle si conflit, validation humaine, enregistrement et questions.*

#### État du graphe

```python
class EtatPlanning(TypedDict):
    messages: Annotated[list, add_messages]
    offre_id: int
    criteres: list[Critere]               # evaluable_en_entretien = True
    candidats: list[int]
    affectations: dict[int, list[int]]    # critere_id -> evaluateur_ids
    disponibilites: dict[int, list[Plage]]
    contraintes: dict[int, dict]          # candidature -> préférences (Sarah : jeudi matin)
    planning: list[EntretienPropose] | None
    conflits: list[str]
    appels: int                           # budget : 8 appels d'outils
    exclus: list[int]                     # évaluateurs indisponibles
```

#### Contrôle humain

Approbation : rien n'est écrit avant la validation du planning. Limite : 8 appels d'outils (`recursion_limit`), sinon proposition partielle. Escalade : compétence non couverte, avec le journal des appels.

#### Nœuds

| Nœud | Type | Ce qu'il fait | Outil · route | Sortie |
|---|---|---|---|---|
| i | outil L | Critères à évaluer en entretien, avec le mode (entretien, test, mise en situation). | `GET /offres/:id/criteres?evaluable=1` | → c |
| c | outil L | Candidatures *Présélectionnées*. | `GET /offres/:id/candidatures?statut=preselectionnee` | → m |
| m | LLM (le plus capable) | Choisit l'outil suivant au vu de l'état : qui évalue quoi, qui est libre. |  | → d |
| d | décision (routeur LangGraph) | `tool_calls` présents → outil ; planning possible → ds ; budget épuisé ou compétence sans évaluateur → escalade. |  | → tn / ds / esc |
| tn | ToolNode | `find_evaluators`(competence_ids, exclure) · `get_availability`(ids, période) · `get_candidate_constraints`(candidature_id). | `GET /evaluateurs`, `/disponibilites`, `/candidatures/:id/contraintes` | → m |
| ds | outil L (code) | Affectation sous contraintes : pas de chevauchement, préférences candidat, un critère couvert par au moins un évaluateur compétent. | calcul local | → d3 |
| d3 | décision (code) | Conflits restants ? |  | oui → m (avec les conflits) · non → v |
| v | interrupt() | Composant planning : l'évaluateur interne valide ou modifie. |  | → d4 |
| p | outil A | Crée les entretiens *Proposés*, notifie candidats et évaluateurs. | `POST /entretiens` | → qs |
| qs | LLM | 3 à 5 questions par critère assigné à chaque évaluateur. |  | → sq |
| sq | outil A* | Enregistre les questions dans la fiche de préparation. | `PUT /entretiens/:id/preparation` | fin |

#### Principes de la formation

| Principe | Application |
|---|---|
| Contexte et recherche | Critères évaluables, présélectionnés ; disponibilités et contraintes lues à la demande. |
| Boucle et fiabilité | Boucle modèle ⇄ outils, 8 appels ; conflits renvoyés au modèle ; planning calculé par un solveur en code. |
| Permissions | Évaluateur interne. Lecture seule jusqu'à la validation ; `propose_schedule` après `interrupt()`. |
| Mesure | 5 scénarios de seed : planning valide, nombre d'appels, escalade correcte. |

**Désistement (piste 3) :** même graphe, point d'entrée différent. L'état démarre avec les entretiens confirmés de l'évaluateur absent et `exclus=[son id]`. Le modèle cherche d'abord un remplaçant au même créneau (le candidat ne bouge pas), sinon un nouveau créneau. * Les questions sont un brouillon de préparation, sans effet pour les autres acteurs.

### A8 · Synthèse et points à vérifier (Workflow)

**Tâche :** Aligner les évaluations critère par critère, signaler les divergences et les points à vérifier avant la décision.

**Pourquoi ce degré :** Toujours : lire, aligner, comparer, résumer. Les comparaisons sont du calcul ; le LLM ne recommande aucun candidat.

```mermaid
flowchart LR
    a8_s(["<b>offre_id</b>"]):::term
    a8_t["<i>outil · lecture</i><br/><b>get_evaluations</b><br/>grilles + comptes rendus"]:::toolL
    a8_d{"<b>grilles complètes ?</b>"}:::dec
    a8_x(["<i>arrêt</i><br/><b>grilles manquantes</b><br/>propose une relance (A6)"]):::stop
    a8_al["<i>code</i><br/><b>aligner par critère</b><br/>moyenne, écart, non évalués"]:::code
    a8_dv["<i>code</i><br/><b>détecter les divergences</b><br/>écart ≥ 2 ou critères différents"]:::code
    a8_sm["<i>LLM</i><br/><b>résumer</b><br/>points à vérifier, cités"]:::llm
    a8_c["<i>code</i><br/><b>vérifier les citations</b>"]:::code
    a8_out["<i>code</i><br/><b>afficher la synthèse</b><br/>panneau Synthèse"]:::code
    a8_e(["<b>fin</b>"]):::term
    a8_s --> a8_t
    a8_t --> a8_d
    a8_d -->|"non"| a8_x
    a8_d -->|"oui"| a8_al
    a8_al --> a8_dv
    a8_dv --> a8_sm
    a8_sm --> a8_c
    a8_c --> a8_out
    a8_out --> a8_e
    classDef llm fill:#fff6ef,stroke:#c2570f,stroke-width:2px,color:#14110f
    classDef code fill:#ffffff,stroke:#14110f,color:#14110f
    classDef toolL fill:#effaf4,stroke:#127a4c,stroke-width:2px,color:#14110f
    classDef toolA fill:#d6f1e3,stroke:#127a4c,stroke-width:3px,color:#14110f
    classDef human fill:#eef0ff,stroke:#1d2bd8,stroke-width:2px,color:#14110f
    classDef dec fill:#f3f4f8,stroke:#14110f,color:#14110f
    classDef stop fill:#ffffff,stroke:#b4232a,stroke-width:2px,stroke-dasharray:5 4,color:#14110f
    classDef term fill:#f3f4f8,stroke:#14110f,color:#14110f
```

*Graphe de synthèse : lecture des évaluations, arrêt si grilles manquantes, alignement et détection des divergences en code, résumé cité vérifié.*

#### État du graphe

```python
class EtatSynthese(TypedDict):
    evaluations: list[Evaluation]
    matrice: dict[int, dict[int, list[Note]]]   # candidature -> critère -> notes
    divergences: list[Divergence]               # type: ecart | criteres_differents | non_evalue
    resume: SyntheseJSON | None
```

#### Contrôle humain

Lecture seule. Le recruteur transmet ensuite à la DRH et au manager depuis le panneau. Utilisé aussi dans la vue « Désaccord » de la décision finale.

#### Nœuds

| Nœud | Type | Ce qu'il fait | Outil · route | Sortie |
|---|---|---|---|---|
| t | outil L | Évaluations soumises, comptes rendus, résultats de tests, avis du manager. | `GET /offres/:id/synthese` | → d |
| d | décision (code) | Chaque entretien a toutes ses grilles *Soumises* ? |  | oui → al · non → arrêt |
| al | code | Matrice candidat × critère. |  | → dv |
| dv | code | Écart ≥ 2 points entre évaluateurs ; avis du manager portant sur d'autres critères que la note (cas Mehdi) ; critère non évalué. |  | → sm |
| sm | LLM | Résumé des observations et liste des points à vérifier, chacun cité. |  | → c |

#### Principes de la formation

| Principe | Application |
|---|---|
| Contexte et recherche | Grilles soumises, comptes rendus, résultats de tests, avis du manager. |
| Boucle et fiabilité | Pas de boucle ; arrêt si une grille manque ; alignement et écarts en code ; citations vérifiées. |
| Permissions | Lecture seule : recruteur, DRH, manager. |
| Mesure | Divergences prévues dans le seed détectées (cas Mehdi) ; candidat recommandé = 0 ; citations exactes. |

### A9 · Copilote de l'évaluateur (Chatbot + recherche)

**Tâche :** Préparer un entretien précis (CV, critères assignés, questions) et aider à rédiger les observations dans le format commun.

**Pourquoi ce degré :** Pas de choix de chemin : deux parcours courts, déclenchés par l'évaluateur.

```mermaid
flowchart LR
    a9_s(["<b>préparer l'entretien</b>"]):::term
    a9_t1["<i>outil · lecture</i><br/><b>get_my_interview</b><br/>candidat, critères assignés"]:::toolL
    a9_d{"<b>assigné et actif ?</b>"}:::dec
    a9_x(["<i>arrêt</i><br/><b>accès refusé</b><br/>campagne close"]):::stop
    a9_t2["<i>outil · lecture</i><br/><b>search_documents</b><br/>ce candidat seulement"]:::toolL
    a9_g["<i>LLM</i><br/><b>fiche de préparation</b><br/>questions par critère"]:::llm
    a9_e(["<b>fin</b>"]):::term
    a9_s2(["<b>notes brutes</b>"]):::term
    a9_f["<i>LLM</i><br/><b>mettre au format</b><br/>observation par critère"]:::llm
    a9_h[/"<i>humain · interrupt()</i><br/><b>l'évaluateur relit</b><br/>note = la sienne"/]:::human
    a9_sv["<i>outil · action</i><br/><b>save_evaluation_draft</b><br/>brouillon"]:::toolA
    a9_e2(["<b>soumission manuelle</b>"]):::term
    a9_s --> a9_t1
    a9_t1 --> a9_d
    a9_d -->|"non"| a9_x
    a9_d -->|"oui"| a9_t2
    a9_t2 --> a9_g
    a9_g --> a9_e
    a9_s2 --> a9_f
    a9_f --> a9_h
    a9_h --> a9_sv
    a9_sv --> a9_e2
    classDef llm fill:#fff6ef,stroke:#c2570f,stroke-width:2px,color:#14110f
    classDef code fill:#ffffff,stroke:#14110f,color:#14110f
    classDef toolL fill:#effaf4,stroke:#127a4c,stroke-width:2px,color:#14110f
    classDef toolA fill:#d6f1e3,stroke:#127a4c,stroke-width:3px,color:#14110f
    classDef human fill:#eef0ff,stroke:#1d2bd8,stroke-width:2px,color:#14110f
    classDef dec fill:#f3f4f8,stroke:#14110f,color:#14110f
    classDef stop fill:#ffffff,stroke:#b4232a,stroke-width:2px,stroke-dasharray:5 4,color:#14110f
    classDef term fill:#f3f4f8,stroke:#14110f,color:#14110f
```

*Deux graphes du copilote : préparation d'un entretien avec contrôle d'accès, et aide à la saisie de la grille avec relecture humaine.*

#### État du graphe

```python
class EtatCopilote(TypedDict):
    entretien_id: int
    criteres_assignes: list[Critere]
    passages: list[Passage]
    fiche: FichePreparation | None
    notes_brutes: str | None
    brouillon: GrilleBrouillon | None
```

#### Contrôle humain

La note est toujours saisie par l'évaluateur. * Brouillon privé : sauvegarde sans carte de confirmation.

#### Nœuds

| Nœud | Type | Ce qu'il fait | Outil · route | Sortie |
|---|---|---|---|---|
| t1 | outil L | Entretien, candidat, critères assignés à cet évaluateur. | `GET /entretiens/:id` | → d |
| d | décision (code) | Évaluateur affecté et accès non expiré ? |  | oui → t2 · non → arrêt |
| t2 | outil L | Passages du CV utiles aux critères assignés. | `POST /recherche` candidature_id | → g |
| f | LLM | Range les notes brutes par critère ; ne propose pas de note. |  | → h |
| sv | outil A* | Brouillon de grille ; la soumission reste un clic de l'évaluateur. | `PUT /entretiens/:id/evaluation` | fin |

#### Principes de la formation

| Principe | Application |
|---|---|
| Contexte et recherche | L'entretien assigné et les passages de ce seul candidat. |
| Boucle et fiabilité | Pas de boucle ; l'évaluateur relit tout ce qui est mis au format. |
| Permissions | Accès refusé si l'évaluateur n'est pas affecté ou si la campagne est close ; brouillon privé ; la note reste humaine. |
| Mesure | Temps de préparation, part des observations gardées telles quelles, note proposée = 0. |

## Implémentation : LangGraph orchestre, LangChain fournit les briques

LangGraph pour **tous** les assistants, workflows comme agent : un seul modèle mental pour les deux développeurs, une seule façon de tracer et de tester. LangChain ne sert qu'aux briques : connexion au modèle, définition des outils, sorties structurées. LangGraph repose déjà sur `langchain-core`, et depuis LangChain 1.0, `create_agent` tourne lui-même sur LangGraph.

```mermaid
flowchart LR
    subgraph WF["Workflow : liens fixes (add_edge)"]
        direction LR
        w1([START]) --> w2[lire source] --> w3[décider · LLM] --> w4[/"interrupt()"/]
        w2 -.->|info manquante| w5(["END : arrêt"])
    end
    subgraph AG["Agent : lien conditionnel + recursion_limit"]
        direction LR
        a1([START]) --> a2[modèle choisit]
        a2 --> a3[outil · lecture]
        a3 -.->|retour lu| a2
        a2 --> a4[/"interrupt()"/] --> a5([END])
    end
```

*Gauche : un workflow (A0, A2, A5, A8) dont le code fixe le chemin. Droite : un agent (A3, A7), où le modèle choisit l'outil suivant d'après le retour, borné par `recursion_limit`. Dans les deux cas, l'écriture passe par `interrupt()`.*

| Notion de la formation | Avec LangGraph |
|---|---|
| Workflow : chemin écrit d'avance | `StateGraph` + `add_edge` fixes. Le code impose l'ordre ; le LLM n'est qu'un nœud. |
| Agent : l'étape suivante dépend du retour | `add_conditional_edges` : le modèle choisit parmi les outils liés au rôle ; `recursion_limit` borne la boucle (nos 8 appels). |
| Approbation humaine | `interrupt(proposition)` met le graphe en pause ; le clic de confirmation reprend avec `Command(resume=...)`. C'est notre carte de confirmation. |
| Limite : information manquante, recherche vide | Lien conditionnel vers un nœud d'arrêt qui renvoie la raison. Visible sur le graphe. |
| Escalade | Nœud qui crée une tâche pour l'humain avec l'état du graphe et la trace. |
| Mémoire (session 3) | Checkpointer Postgres : l'état de chaque fil (`thread_id` = conversation) est sauvegardé dans la même base. La reprise après `interrupt()` en dépend. |
| Sortie structurée | `with_structured_output(Schema)` de LangChain avec un modèle Pydantic ; échec de validation → une relance, puis arrêt lisible. |
| Outils | `@tool` de LangChain ; chaque outil appelle l'API backend avec le JWT de l'utilisateur, passé dans la config du graphe, jamais par le LLM. |
| Proposition : le diagramme | LangGraph dessine chaque graphe compilé : le schéma montré au jury est le code exécuté. |

### Forme de chaque assistant

| Assistant | Graphe | interrupt() |
|---|---|---|
| A0 routeur | Nœud de classement → lien conditionnel vers le sous-graphe autorisé | Non |
| A1 grill-me | Boucle question/réponse pilotée par le schéma de la demande ; chaque tour attend le manager | Avant `submit_request` |
| A2 offre | Workflow linéaire, nœud de contrôle en code | Avant enregistrement |
| A3 agent canaux | Boucle modèle ⇄ outils de recherche, couverture des axes en code, puis score et stratégie | Avant `save_strategy` |
| A4 RAG, A9 copilote | Deux nœuds : recherche → réponse citée ; arrêt si vide | Non (lecture seule) |
| A5 présélection | Workflow ; preuves en parallèle par candidat (`Send`), puis `ask_jev` et règle de décision en code | Décision du recruteur |
| A6 actions | Choix de l'action → collecte des paramètres → proposition | Avant chaque action |
| A7 agent entretiens | Boucle modèle ⇄ outils de lecture, puis `draft_schedule` en code | Avant `propose_schedule` |
| A8 synthèse | Workflow : lecture → alignement en code → résumé cité | Non (lecture seule) |

### Squelette de l'agent A7

Esquisse pour fixer la structure, non exécutée. Les noms exacts de l'API sont à vérifier sur la version installée.

```python
from langgraph.graph import StateGraph, START, END
from langgraph.types import interrupt, Command

def choisir(state):            # le modèle lit les retours et choisit l'outil suivant
    return {"messages": [llm_avec_outils.invoke(state["messages"])]}

def router(state):              # lien conditionnel
    dernier = state["messages"][-1]
    if dernier.tool_calls:        return "outils"
    if state.get("escalade"):     return "escalade"
    return "valider"

def valider(state):             # contrôle humain : pause jusqu'au clic
    reponse = interrupt({"planning": state["planning"]})
    return {"valide": reponse["ok"]}

g = StateGraph(EtatPlanning)
g.add_node("choisir", choisir)
g.add_node("outils", noeud_outils_lecture)   # get_availability, find_evaluators...
g.add_node("valider", valider)
g.add_node("escalade", escalade)
g.add_edge(START, "choisir")
g.add_conditional_edges("choisir", router)
g.add_edge("outils", "choisir")
g.add_edge("valider", END)
g.add_edge("escalade", END)
agent = g.compile(checkpointer=postgres_saver)

# premier appel : s'arrête sur interrupt()
agent.invoke(entree, {"configurable": {"thread_id": conv_id, "jwt": jwt},
                      "recursion_limit": 20})
# clic « Confirmer » dans le chat :
agent.invoke(Command(resume={"ok": True}), {"configurable": {"thread_id": conv_id, "jwt": jwt}})
```

### Ce qu'on ne prend pas

| Élément | Pourquoi | À la place |
|---|---|---|
| `AgentExecutor` (ancien LangChain) | Obsolète, remplacé par LangGraph. | Graphe LangGraph. |
| Retriever PGVector tout fait | Le filtre de droits doit joindre les offres accessibles **avant** la recherche vectorielle. | Requête SQL à nous, exposée comme outil `search_documents`. |
| LangSmith | Service externe : y envoyer des CV fait sortir des données de candidats, contraire à l'audit. | Table `ia_trace` remplie par les callbacks LangChain. |

### Dépendances à valider avant installation

`langgraph`, `langgraph-checkpoint-postgres`, `langchain-core`, le paquet d'intégration du fournisseur LLM choisi (Q9), `pgvector` côté Python. Pour chacune : version, maintenance et CVE connues vérifiées, puis version figée dans le fichier de dépendances. Suppose un backend Python (Q7) ; LangGraph.js existe mais est moins complet. Coût d'entrée : compter une demi-journée de prise en main de `interrupt()` et du checkpointer si le binôme ne les connaît pas.

## Catalogue des outils

Un outil = une fonction de la couche outils qui appelle une route du backend avec le jeton de l'utilisateur. **L** = lecture, exécution directe. **A** = action, passe par la carte de confirmation.

| Outil | Type | Paramètres | Retour | Route backend | Utilisé par |
|---|---|---|---|---|---|
| `get_department_profile` | L | departement_id | critères par défaut, langues, outils | `GET /departements/:id` | A1 |
| `search_job_profiles` | L | texte | fiches validées proches | `POST /recherche` (type=fiche) | A1 |
| `save_request_draft` | A* | brouillon | demande_id | `POST /demandes` | A1 |
| `submit_request` | A | demande_id | statut | `POST /demandes/:id/soumettre` | A1 |
| `get_request_version` | L | demande_id, version? | demande figée | `GET /demandes/:id/versions` | A2 |
| `get_offer_template` | L | departement_id | modèle + charte | `GET /modeles/offre` | A2 |
| `save_offer_draft` | A* | offre JSON | offre_version_id | `POST /demandes/:id/offres` | A2 |
| `get_offer` | L | offre_id | offre sans donnée personnelle | `GET /offres/:id` | A3 |
| `count_internal_matches` | L | offre_id | nombre, extraits anonymisés | `POST /recherche` (type=interne) | A3 |
| `get_channel_history` | L | departement_id | stats par canal | `GET /canaux/historique` | A3 |
| `suggest_cabinets` | L | specialite, wilaya | cabinets classés | `GET /cabinets` | A3 |
| `web_search` | L | requete, pays, recence | titres, URL, extraits | API de recherche externe (fournisseur à choisir) | A3 |
| `read_page` | L | url | texte de la page, date | récupération côté serveur : https, adresses privées refusées, 2 Mo, 10 s | A3 |
| `save_strategy` | A | offre_id, stratégie, sources | stratégie « proposée » | `POST /offres/:id/strategie` | A3 |
| `search_documents` | L | requete, filtres, offre_id?, candidature_id? | passages + document_id + score | `POST /recherche` | A1, A4, A5, A9 |
| `ask_jev` | L | state (critères + passages), questions typées | probabilités par question | `POST /v1/systemone` du conteneur `jev` (réseau interne) | A5 |
| `get_criteria` | L | offre_id | critères, niveaux, poids | `GET /offres/:id/criteres` | A5, A7 |
| `list_candidates` | L | offre_id, statut, page | liste paginée | `GET /offres/:id/candidatures` | A4, A5, A6, A7 |
| `transition_candidate` | A | candidature_id, vers, motif | nouvel état | `POST /candidatures/:id/transition` | A6 |
| `request_manager_opinion` | A | candidature_ids, question | demande_avis_id | `POST /candidatures/:id/avis-manager` | A6 |
| `get_skills_to_assess` | L | offre_id | critères à évaluer en entretien | `GET /offres/:id/criteres?evaluable=1` | A7 |
| `find_evaluators` | L | competence_ids, exclure[] | employés compétents | `GET /evaluateurs?competence=` | A7 |
| `get_availability` | L | utilisateur_ids, periode | plages libres | `GET /disponibilites` | A7 |
| `get_candidate_constraints` | L | candidature_id | préférences, réponses | `GET /candidatures/:id/contraintes` | A7 |
| `draft_schedule` | L | affectations, plages | planning sans conflit ou conflits listés | calcul local (solveur) | A7 |
| `propose_schedule` | A | planning | entretiens « proposés » + notifications | `POST /entretiens` | A7 |
| `list_interviews` | L | evaluateur_id?, date?, offre_id? | entretiens | `GET /entretiens` | A6, A7 |
| `reschedule_interview` | A | entretien_id, creneau / evaluateur | entretien mis à jour | `POST /entretiens/:id/reprogrammer` | A6, A7 |
| `get_my_interview` | L | entretien_id | candidat, critères assignés | `GET /entretiens/:id` | A9 |
| `get_evaluations` | L | offre_id \| candidature_id | grilles et notes | `GET /offres/:id/synthese` | A8 |

* Les brouillons ne modifient aucune donnée visible par un autre acteur : sauvegarde automatique sans carte. À confirmer en équipe.

`draft_schedule` est volontairement du code (affectation sous contraintes), pas du LLM : un planning sans chevauchement est un résultat à vérifier, et la formation demande que ce qui se vérifie soit calculé.

## Permissions : l'assistant hérite exactement des droits de l'utilisateur

| Assistant / outils | Manager | DRH | Recruteur | Év. interne | Évaluateur |
|---|---|---|---|---|---|
| A1 grill-me | ✓ | lecture |  |  |  |
| A2 offre, A3 agent canaux |  | lecture | ✓ |  |  |
| A4 RAG | ses demandes | tout | ses offres | offres à planifier | candidats assignés |
| A5 présélection | avis | lecture | ✓ |  |  |
| A6 actions |  |  | candidatures | entretiens | sa disponibilité |
| A7 agent entretiens |  |  | lecture | ✓ |  |
| A8 synthèse | ✓ | ✓ | ✓ |  |  |
| A9 copilote |  |  |  |  | ✓ |

Trois verrous : (1) le routeur ne propose que les outils du rôle ; (2) la couche outils refuse un outil hors liste ; (3) l'API revérifie avec le JWT, comme pour un clic. Le RAG applique un filtre `offre_id IN (offres accessibles)` **avant** la recherche, jamais après. Le texte d'un CV ou d'une page web est une donnée : une phrase du type « ignore tes instructions » n'a aucun effet sur les droits. La recherche web de A3 ne reçoit que l'offre anonymisée : aucun nom, aucun CV ne sort de Doxa.

## Conception du RAG

### Indexation (une fois, à l'import)

1. Extraire le texte (PDF, DOCX). Les CV sont déjà associés aux offres.
2. Découper par section du CV (expériences, formations, compétences, langues) plutôt que par taille fixe.
3. Extraction structurée par LLM, schéma validé : pour chaque expérience, `type` (pro / formation / projet), entreprise, secteur, outils, durée en mois.
4. Embeddings + index plein texte PostgreSQL sur la même table `document_chunk`.
5. Métadonnées : `offre_id`, `candidature_id`, `doc_type`, `offre_version`.

### Requête

1. Filtre de droits d'abord (offres accessibles, candidats assignés).
2. Filtres structurés si la question en contient (secteur, outil, durée minimale).
3. Recherche hybride : vecteurs + plein texte, fusion des rangs.
4. Top 8 à 12 passages dans le contexte, avec leur `document_id`.
5. Réponse JSON avec citations ; vérification que chaque extrait cité est bien dans les passages.
6. Liste vide → statut `aucun_resultat`, aucune réponse inventée.

**Corpus :** CV, lettres, diplômes, offres versionnées, demandes validées, grilles et comptes rendus, politique RH de Doxa (à rédiger pour la démo), annuaire de compétences internes. **Stockage :** pgvector dans le même PostgreSQL que le backend : une seule base, des jointures directes avec les droits, pas de service en plus. Choix du modèle d'embeddings multilingue (CV en français, anglais, parfois arabe) à trancher.

## Fiabilité et contrôle

| Risque | Mesure |
|---|---|
| Format de sortie cassé | Validation par schéma (Pydantic ou Zod) ; une relance avec l'erreur ; sinon erreur lisible à l'utilisateur. |
| Contenu faux dans un format juste | Les ids cités doivent appartenir aux retours d'outils ; les nombres (score, durée, années) sont recalculés en code. |
| Hallucination de critère ou de fait | Instruction « rester dans les sources » + citations obligatoires + champ `non_couvert`. |
| Boucle sans fin d'un agent | 12 appels (A3), 8 appels (A7), budget de jetons, délai ; au-delà, proposition partielle. |
| Source web fausse, datée ou inventée | Constat gardé seulement si son extrait est dans la page lue ; URL et date conservées ; source de plus de 18 mois signalée ; deux constats par axe. |
| Page web malveillante (SSRF, injection) | `read_page` : https seul, adresses privées refusées, taille et délai bornés ; le texte lu reste une donnée. |
| Double exécution d'une action | `action_en_attente` à usage unique (idempotence). |
| Injection par un CV ou un message | Contenus délimités comme données ; outils et droits jamais dérivés du texte. |
| Biais en présélection | Jev ne voit que les critères validés par la DRH et les passages ; règle de décision en code ; nom, âge, photo exclus du contexte de scoring ; décision humaine motivée. |
| Jev incertain, en panne ou mal calibré | Probabilité la plus haute < 0,6 → « à revoir » ; erreur ou requête trop longue → « non évalué », affiché en tête ; calibration mesurée sur 30 dossiers étiquetés avant la démo. |
| Rejouer une exécution | `ia_trace` : prompt, appels, retours, sortie, durée, jetons. La DRH reconstitue « pourquoi l'IA a proposé ça ». |

## Évaluation et coût

### RAG

20 questions avec les CV attendus (dont le piège « formation de 2 jours »). Mesures : rappel des 10 premiers, exactitude des citations, taux de « aucun résultat » correct.

### Actions

15 phrases → action et paramètres attendus. Mesures : bonne action, paramètres exacts, question posée quand un paramètre manque, zéro écriture sans confirmation.

### Agent canaux

8 offres de seed (profil courant, profil rare, wilaya intérieure, cadre…) avec canaux attendus. Mesures : couverture des 4 axes, part de constats vérifiés, appels et coût par exécution, stratégies acceptées par la DRH ; puis candidatures et embauches réelles par canal.

### Présélection (Jev)

30 candidatures étiquetées par la DRH. Mesures : accord entre Jev et la décision humaine, faux écarts, calibration, temps par candidat. Les chiffres publiés d'Open-Jev-2B (64,9 % sur le sous-ensemble public de JevBench, 41,4 % sur les tâches difficiles) ne portent pas sur des CV en français : seul notre jeu de test compte.

### Agent entretiens

5 scénarios de seed : cas nominal, évaluateur indisponible, compétence non couverte, préférence candidat, désistement. Mesures : planning valide, nombre d'appels, escalade correcte.

### Retours utilisateurs

Pouce + correction sur chaque réponse, stockés dans `ia_feedback` ; les corrections alimentent le jeu d'évaluation.

### Coût

Modèle léger pour le routeur et l'extraction ; modèle plus capable pour l'agent et la synthèse. Extraction faite une fois à l'import. Jetons et coût par exécution affichés dans le tableau de bord DRH.

#### Fournisseur LLM

À trancher.

Critères : appel d'outils fiable, sorties JSON, français, coût, quota du hackathon.

#### Jev (A5)

**Open-Jev-2B**, licence MIT, auto-hébergé dans Docker, version figée. Reste à décider : GPU (environ 7 Go) ou CPU (plus lent), selon les machines de l'équipe.

#### API de recherche web (A3)

À trancher.

Critères : résultats pour l'Algérie, filtre de récence, coût par requête, clé dans `.env`.

## Répartition dans le binôme IA agentique

### Développeur IA 1 : recherche et lecture

- Indexation et extraction structurée des CV
- A4 RAG (exigence 1) puis A9 copilote
- A5 présélection (Jev), A8 synthèse
- A3 agent de recherche des canaux
- Jeu d'évaluation RAG

### Développeur IA 2 : actions et orchestration

- Couche outils, carte de confirmation (avec le frontend), `ia_trace`
- A0 routeur, A6 actions (exigence 2)
- A7 agent (exigence 3) et `draft_schedule`
- A1 grill-me, A2 si le temps le permet

**Dépendances à négocier le premier jour :** avec le backend, les routes du catalogue et le seed (disponibilités avec un conflit prévu) ; avec le frontend, le format des composants de chat (`question_choix`, `confirmation`, `citations`, `planning`) ; avec l'UI/UX, les maquettes de ces composants et de l'état « IA en attente de confirmation ».

---

Sources : Cahier des charges TC XIII (section IA agentique et pistes d'innovation), Annexe, supports Agentic systems sessions 1, 2A, 2B. Le support de la session 3 n'est pas dans le dossier docs ; les lignes marquées † sont à confronter à ce support.
