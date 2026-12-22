import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { AuthProvider } from '@/modules/auth';
import { resetHttpAuthState } from '@/shared/api/http';
import { resetPanel } from '@/shared/panelStore';

import { ManagerDecisionsPanel } from './ManagerDecisionsPanel';
import { ManagerDemandeDrawer } from './ManagerDemandeDrawer';
import { ManagerDemandesPanel } from './ManagerDemandesPanel';

function jsonResponse(data: unknown, status = 200): Response {
  return new Response(JSON.stringify(data), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

function parseRequestJson(init?: RequestInit): Record<string, unknown> {
  return JSON.parse(typeof init?.body === 'string' ? init.body : '{}') as Record<string, unknown>;
}

function makeQueryClient(): QueryClient {
  return new QueryClient({
    defaultOptions: {
      queries: { retry: false },
      mutations: { retry: false },
    },
  });
}

const NASSIM_REFRESH = {
  access_token: 'jwt-nassim',
  token_type: 'bearer',
  expires_in: 900,
  user: {
    id: 2,
    email: 'nassim@doxa.dz',
    nom: 'Manager',
    prenom: 'Nassim',
    role: 'manager',
    department_id: 1,
    actif: true,
    created_at: '2026-12-01T08:00:00Z',
  },
};

const DEMANDE_PRECISION_DETAIL = {
  id: 18,
  department_id: 1,
  manager_id: 2,
  statut: 'PRECISION_DEMANDEE',
  statut_libelle: "À préciser (ce n'est pas un refus)",
  est_refusee: false,
  version_courante: 1,
  created_at: '2026-12-15T09:00:00Z',
  versions: [
    {
      id: 101,
      demande_id: 18,
      numero: 1,
      cause: 'hausse_activite',
      poste_remplace: null,
      justification:
        'Hausse importante du portefeuille B2B dans l’Ouest nécessitant un encadrement local.',
      intitule: 'Chargé de clientèle B2B',
      missions: 'Développer le portefeuille clients sur Oran et Tlemcen.',
      responsabilites: 'Suivi objectifs trimestriels et fidélisation grands comptes.',
      nb_postes: 3,
      lieux_json: [
        { wilaya: 'Oran', nb_postes: 2 },
        { wilaya: 'Tlemcen', nb_postes: 1 },
      ],
      experience_min_mois: 24,
      langues_json: [{ langue: 'Français', niveau: 'Courant', categorie: 'INDISPENSABLE' }],
      date_souhaitee: '2027-02-01',
      type_contrat: 'CDI',
      locked_at: '2026-12-15T09:05:00Z',
      author_id: 2,
      created_at: '2026-12-15T09:00:00Z',
      criteres: [
        {
          id: 501,
          fiche_version_id: 101,
          libelle: 'Négociation commerciale B2B',
          competence_id: null,
          categorie: 'INDISPENSABLE',
          rang: 1,
          poids: '60.00',
          mode_verification: 'entretien',
          description: null,
        },
        {
          id: 502,
          fiche_version_id: 101,
          libelle: 'CRM interne',
          competence_id: null,
          categorie: 'FORMABLE',
          rang: 2,
          poids: '40.00',
          mode_verification: 'cv',
          description: null,
        },
      ],
    },
  ],
  precisions: [
    {
      id: 71,
      demande_id: 18,
      fiche_version_id: 101,
      question: 'La maîtrise du CRM interne est-elle vraiment requise dès le premier jour ?',
      champ_vise: 'criteres',
      posee_par: 1,
      reponse: null,
      repondu_le: null,
      created_at: '2026-12-18T11:00:00Z',
    },
  ],
};

const DEMANDE_REFUSEE_DETAIL = {
  ...DEMANDE_PRECISION_DETAIL,
  id: 19,
  statut: 'REFUSEE',
  statut_libelle: 'Refusée (définitive)',
  est_refusee: true,
  precisions: [],
};

describe('FE-02 — Panneaux Manager (Demandes, Précisions DRH & Décisions)', () => {
  afterEach(() => {
    resetPanel();
    resetHttpAuthState();
    vi.restoreAllMocks();
  });

  it('valide les règles métier du formulaire Nouvelle Demande et soumet avec multi-lieux', async () => {
    let postedBody: Record<string, unknown> | null = null;
    const fetchMock = vi.fn((url: string, init?: RequestInit) => {
      if (url === '/api/auth/refresh') return Promise.resolve(jsonResponse(NASSIM_REFRESH));
      if (url.startsWith('/api/organisation/departments?')) {
        return Promise.resolve(
          jsonResponse({
            items: [
              {
                id: 1,
                nom: 'Commercial',
                criteres_defaut: [],
                langues_defaut: ['Français'],
                created_at: '2026-12-01T08:00:00Z',
              },
            ],
            total: 1,
            limit: 100,
            offset: 0,
          }),
        );
      }
      if (url === '/api/organisation/departments/1') {
        return Promise.resolve(
          jsonResponse({
            id: 1,
            nom: 'Commercial',
            criteres_defaut: [],
            langues_defaut: ['Français'],
            created_at: '2026-12-01T08:00:00Z',
            criteria_catalog: [
              {
                id: 10,
                department_id: 1,
                libelle: 'Négociation commerciale B2B',
                categorie_defaut: 'INDISPENSABLE',
                description: null,
                created_at: '2026-12-01T08:00:00Z',
              },
              {
                id: 11,
                department_id: 1,
                libelle: 'CRM & reporting',
                categorie_defaut: 'FORMABLE',
                description: null,
                created_at: '2026-12-01T08:00:00Z',
              },
            ],
          }),
        );
      }
      if (url === '/api/demandes' && init?.method === 'POST') {
        postedBody = parseRequestJson(init);
        return Promise.resolve(
          jsonResponse({ ...DEMANDE_PRECISION_DETAIL, id: 25, statut: 'EN_EXAMEN_DRH' }, 201),
        );
      }
      return Promise.resolve(jsonResponse({ items: [], total: 0, limit: 50, offset: 0 }));
    });
    vi.stubGlobal('fetch', fetchMock);

    const client = makeQueryClient();
    render(
      <QueryClientProvider client={client}>
        <AuthProvider>
          <ManagerDemandeDrawer />
        </AuthProvider>
      </QueryClientProvider>,
    );

    // Attend le chargement du catalogue du département Commercial
    await screen.findByText('Négociation commerciale B2B');
    expect(screen.getByTestId('criteria-weight-total')).toHaveTextContent('100 %');

    // Sélectionne cause 'depart' et tente de soumettre sans poste_remplace ni justification >= 30
    fireEvent.click(screen.getByRole('button', { name: 'Remplacement d’un départ' }));
    fireEvent.click(screen.getByRole('button', { name: 'Soumettre à la DRH' }));

    expect(await screen.findByText(/poste remplacé est obligatoire/i)).toBeInTheDocument();
    expect(screen.getByText(/au moins 30 caractères/i)).toBeInTheDocument();
    expect(postedBody).toBeNull();

    // Remplit tous les champs requis + multi-lieux Oran (2) + Tlemcen (1) = 3 postes
    fireEvent.change(screen.getByPlaceholderText(/Chargé de clientèle B2B/i), {
      target: { value: 'Chargé de clientèle Ouest' },
    });
    fireEvent.change(screen.getByPlaceholderText(/poste remplacé/i), {
      target: { value: 'Chargé de clientèle Senior' },
    });
    fireEvent.change(screen.getByPlaceholderText(/30 caractères minimum/i), {
      target: {
        value:
          'Remplacement suite au départ du titulaire et extension commerciale sur Oran et Tlemcen.',
      },
    });
    fireEvent.change(screen.getByPlaceholderText(/Principales missions/i), {
      target: { value: 'Prospection B2B, gestion portefeuille et négociation contrats.' },
    });
    fireEvent.change(screen.getByPlaceholderText(/Périmètre, objectifs/i), {
      target: { value: 'Atteinte des objectifs de chiffre d’affaires trimestriel.' },
    });

    fireEvent.change(screen.getByLabelText('Nombre total de postes'), { target: { value: '3' } });
    fireEvent.change(screen.getByLabelText('Lieu 1'), { target: { value: 'Oran' } });
    fireEvent.change(screen.getByLabelText('Postes pour le lieu 1'), { target: { value: '2' } });
    fireEvent.click(screen.getByRole('button', { name: /\+ Ajouter un lieu/i }));
    fireEvent.change(screen.getByLabelText('Lieu 2'), { target: { value: 'Tlemcen' } });
    fireEvent.change(screen.getByLabelText('Postes pour le lieu 2'), { target: { value: '1' } });

    fireEvent.click(screen.getByRole('button', { name: 'Soumettre à la DRH' }));

    await waitFor(() => {
      expect(postedBody).not.toBeNull();
    });
    expect(postedBody).toMatchObject({
      department_id: 1,
      cause: 'depart',
      poste_remplace: 'Chargé de clientèle Senior',
      nb_postes: 3,
      soumettre_immediatement: true,
      lieux: [
        { wilaya: 'Oran', nb_postes: 2 },
        { wilaya: 'Tlemcen', nb_postes: 1 },
      ],
    });
  });

  it('distingue visuellement PRECISION_DEMANDEE (questions DRH + réponse v2) vs REFUSEE', async () => {
    let respondedPayload: Record<string, unknown> | null = null;
    let currentDemande18: Record<string, unknown> = DEMANDE_PRECISION_DETAIL;
    let detailFetchCount = 0;
    const fetchMock = vi.fn((url: string, init?: RequestInit) => {
      if (url.startsWith('/api/demandes?')) {
        return Promise.resolve(
          jsonResponse({
            items: [
              {
                id: 18,
                department_id: 1,
                manager_id: 2,
                statut: 'PRECISION_DEMANDEE',
                statut_libelle: "À préciser (ce n'est pas un refus)",
                est_refusee: false,
                version_courante: 1,
                intitule_courant: 'Chargé de clientèle B2B',
                nb_postes_courant: 3,
                created_at: '2026-12-15T09:00:00Z',
              },
              {
                id: 19,
                department_id: 1,
                manager_id: 2,
                statut: 'REFUSEE',
                statut_libelle: 'Refusée (définitive)',
                est_refusee: true,
                version_courante: 1,
                intitule_courant: 'Poste gelé budget',
                nb_postes_courant: 1,
                created_at: '2026-12-10T09:00:00Z',
              },
            ],
            total: 2,
            limit: 50,
            offset: 0,
          }),
        );
      }
      if (url === '/api/demandes/18') {
        detailFetchCount += 1;
        return Promise.resolve(jsonResponse(currentDemande18));
      }
      if (url === '/api/demandes/19') {
        return Promise.resolve(jsonResponse(DEMANDE_REFUSEE_DETAIL));
      }
      if (url === '/api/demandes/18/repondre-precisions' && init?.method === 'POST') {
        respondedPayload = parseRequestJson(init);
        currentDemande18 = {
          ...DEMANDE_PRECISION_DETAIL,
          statut: 'EN_EXAMEN_DRH',
          version_courante: 2,
          versions: [
            ...DEMANDE_PRECISION_DETAIL.versions,
            { ...DEMANDE_PRECISION_DETAIL.versions[0], id: 102, numero: 2 },
          ],
          precisions: [
            {
              ...DEMANDE_PRECISION_DETAIL.precisions[0],
              reponse: 'Non, le CRM interne est formable en deux semaines.',
              repondu_le: '2026-12-21T10:00:00Z',
            },
          ],
        };
        return Promise.resolve(jsonResponse(currentDemande18));
      }
      return Promise.resolve(jsonResponse({}));
    });
    vi.stubGlobal('fetch', fetchMock);

    const client = makeQueryClient();
    render(
      <QueryClientProvider client={client}>
        <ManagerDemandesPanel />
      </QueryClientProvider>,
    );

    // Liste compacte : 1 badge warning PRECISION_DEMANDEE + 1 badge danger REFUSEE + frise 9 étapes
    await screen.findByText('Chargé de clientèle B2B');
    expect(screen.getByText(/votre demande n’est pas refusée/i)).toBeInTheDocument();
    expect(screen.getByText(/Demande refusée définitivement/i)).toBeInTheDocument();

    // Ouvre la demande refusée -> bandeau danger distinct, pas de formulaire précision
    fireEvent.click(screen.getByRole('button', { name: /Poste gelé budget/i }));
    expect(await screen.findByTestId('demande-refusal-banner')).toBeInTheDocument();
    expect(screen.queryByTestId('precision-response-drawer')).not.toBeInTheDocument();

    // Retour puis ouvre la demande PRECISION_DEMANDEE -> bandeau ambre + questions de Samira
    fireEvent.click(screen.getByRole('button', { name: /Retour à mes demandes/i }));
    fireEvent.click(await screen.findByRole('button', { name: /Chargé de clientèle B2B/i }));

    const precisionDrawer = await screen.findByTestId('precision-response-drawer');
    expect(
      within(precisionDrawer).getByText(
        /Précisions demandées par la DRH \(votre demande n’est pas refusée\)/i,
      ),
    ).toBeInTheDocument();
    expect(within(precisionDrawer).getByText(/maîtrise du CRM interne/i)).toBeInTheDocument();

    const answerInput = within(precisionDrawer).getByPlaceholderText(/Votre réponse précise/i);
    fireEvent.change(answerInput, {
      target: { value: 'Non, le CRM interne est formable en deux semaines.' },
    });
    fireEvent.click(
      within(precisionDrawer).getByRole('button', { name: /Renvoyer la version v2 à la DRH/i }),
    );

    await waitFor(() => {
      expect(respondedPayload).not.toBeNull();
      expect(detailFetchCount).toBeGreaterThanOrEqual(2);
    });
    expect(await screen.findByTestId('demande-version-badge')).toHaveTextContent('v2');
  });

  it('gère les avis présélection d’Inès et la co-validation de décision finale avec motif obligatoire', async () => {
    let patchedAvisBody: Record<string, unknown> | null = null;
    let postedDecisionBody: Record<string, unknown> | null = null;

    const fetchMock = vi.fn((url: string, init?: RequestInit) => {
      if (url.startsWith('/api/offres?')) {
        return Promise.resolve(
          jsonResponse({
            items: [
              {
                id: 9,
                demande_id: 14,
                department_id: 1,
                recruteur_id: 3,
                fiche_version_id: 90,
                statut: 'EN_DECISION_FINALE',
                statut_libelle: 'En décision finale',
                version_courante: 1,
                intitule_courant: 'Analyste de données commerciales',
                lieu_courant: 'Alger',
                canaux_courants: ['RESEAU_PRO'],
                strategie_statut: 'VALIDEE',
                created_at: '2026-11-10T09:00:00Z',
              },
            ],
            total: 1,
            limit: 50,
            offset: 0,
            counts_by_status: { EN_DECISION_FINALE: 1 },
          }),
        );
      }
      if (url.startsWith('/api/offres/9/candidatures')) {
        return Promise.resolve(
          jsonResponse({
            items: [
              {
                id: 412,
                offre_id: 9,
                candidat: { id: 1, email: 'rania@example.com', nom: 'Haddad', prenom: 'Rania' },
                canal_source: 'RESEAU_PRO',
                statut: 'PRESELECTIONNEE',
                pieces_manquantes: [],
                score_total: '88.00',
                recue_le: '2026-12-10T10:00:00Z',
              },
            ],
            total: 1,
            page: 1,
            page_size: 20,
            total_pages: 1,
            counts_by_statut: { PRESELECTIONNEE: 1 },
          }),
        );
      }
      if (url === '/api/candidatures/412') {
        return Promise.resolve(
          jsonResponse({
            id: 412,
            offre_id: 9,
            candidat: { id: 1, email: 'rania@example.com', nom: 'Haddad', prenom: 'Rania' },
            canal_source: 'RESEAU_PRO',
            statut: 'PRESELECTIONNEE',
            pieces_manquantes: [],
            score_total: '88.00',
            recue_le: '2026-12-10T10:00:00Z',
            avis_manager: [
              {
                id: 88,
                candidature_id: 412,
                demande_par: 3,
                question: 'Profil Power BI banque 3 ans, souhaitez-vous la recevoir en entretien ?',
                avis: null,
                commentaire: null,
                repondu_le: null,
                created_at: '2026-12-20T09:00:00Z',
              },
            ],
          }),
        );
      }
      if (url === '/api/candidatures/412/avis-manager/88' && init?.method === 'PATCH') {
        patchedAvisBody = parseRequestJson(init);
        return Promise.resolve(
          jsonResponse({
            id: 88,
            candidature_id: 412,
            demande_par: 3,
            question: 'Profil Power BI banque 3 ans, souhaitez-vous la recevoir en entretien ?',
            avis: 'favorable',
            commentaire: 'Très bon profil bancaire.',
            repondu_le: '2026-12-21T11:00:00Z',
            created_at: '2026-12-20T09:00:00Z',
          }),
        );
      }
      if (url === '/api/offres/9/synthese') {
        return Promise.resolve(
          jsonResponse({
            offre_id: 9,
            offre_titre: 'Analyste de données commerciales',
            nb_postes: 1,
            offre_statut: 'EN_DECISION_FINALE',
            version_mismatch_detected: false,
            versions_comparees: [1],
            nb_evaluations_soumises: 2,
            entretiens_realises_total: 2,
            pret_pour_transmission: true,
            criteres: [],
            candidats: [
              {
                candidature_id: 412,
                candidat_nom: 'Rania Haddad',
                grille_version_ids: [1],
                nb_evaluations: 2,
                moyenne_globale: 4.5,
                moyenne_ponderee: 4.6,
                recommandations: { favorable: 2 },
                criteres: [],
              },
            ],
          }),
        );
      }
      if (url === '/api/offres/9/decision') {
        return Promise.resolve(
          jsonResponse({
            id: 4,
            offre_id: 9,
            statut: 'EN_DECISION_FINALE',
            decision_mode: null,
            candidature_ids_retenues: [],
            motif_arbitrage: null,
            cloturee_par: null,
            cloturee_le: null,
            created_at: '2026-12-19T10:00:00Z',
            aligned: false,
            closure_ready_double_validation: false,
            opinions: [
              {
                id: 1,
                decision_id: 4,
                role: 'drh',
                actor_id: 1,
                revision_number: 1,
                avis: 'RETENIR',
                candidature_ids: [412],
                motif: null,
                created_at: '2026-12-19T12:00:00Z',
              },
            ],
          }),
        );
      }
      if (url === '/api/offres/9/decision/avis' && init?.method === 'POST') {
        postedDecisionBody = parseRequestJson(init);
        return Promise.resolve(
          jsonResponse(
            {
              id: 4,
              offre_id: 9,
              statut: 'DESACCORD_A_ARBITRER',
              decision_mode: null,
              candidature_ids_retenues: [],
              motif_arbitrage: null,
              cloturee_par: null,
              cloturee_le: null,
              created_at: '2026-12-19T10:00:00Z',
              aligned: false,
              closure_ready_double_validation: false,
              opinions: [
                {
                  id: 1,
                  decision_id: 4,
                  role: 'drh',
                  actor_id: 1,
                  revision_number: 1,
                  avis: 'RETENIR',
                  candidature_ids: [412],
                  motif: null,
                  created_at: '2026-12-19T12:00:00Z',
                },
                {
                  id: 2,
                  decision_id: 4,
                  role: 'manager',
                  actor_id: 2,
                  revision_number: 1,
                  avis: 'NE_RETENIR_PERSONNE',
                  candidature_ids: [],
                  motif: 'Besoin d’un profil plus senior sur Power BI.',
                  created_at: '2026-12-21T12:00:00Z',
                },
              ],
            },
            201,
          ),
        );
      }
      return Promise.resolve(jsonResponse({}));
    });
    vi.stubGlobal('fetch', fetchMock);

    const client = makeQueryClient();
    render(
      <QueryClientProvider client={client}>
        <ManagerDecisionsPanel />
      </QueryClientProvider>,
    );

    // 1. Onglet Co-validation finale : vérifie le motif obligatoire en cas de désapprobation
    await screen.findByText('Analyste de données commerciales');
    fireEvent.click(screen.getByRole('button', { name: /Désapprouver/i }));
    fireEvent.click(screen.getByRole('button', { name: 'Envoyer mon avis' }));

    expect(await screen.findByText(/motif explicite.*obligatoire/i)).toBeInTheDocument();
    expect(postedDecisionBody).toBeNull();

    fireEvent.change(screen.getByPlaceholderText(/Précisez les raisons/i), {
      target: { value: 'Besoin d’un profil plus senior sur Power BI.' },
    });
    fireEvent.click(screen.getByRole('button', { name: 'Envoyer mon avis' }));

    await waitFor(() => {
      expect(postedDecisionBody).toMatchObject({
        avis: 'NE_RETENIR_PERSONNE',
        motif: 'Besoin d’un profil plus senior sur Power BI.',
      });
    });

    // 2. Onglet Avis présélection (Inès) : répond Favorable + commentaire
    fireEvent.click(screen.getByRole('tab', { name: /Avis présélection/i }));
    await screen.findByText('Rania Haddad');

    fireEvent.click(screen.getByRole('button', { name: 'Favorable' }));
    fireEvent.change(screen.getByLabelText('Commentaire sur Rania Haddad'), {
      target: { value: 'Très bon profil bancaire.' },
    });
    fireEvent.click(screen.getByRole('button', { name: 'Envoyer l’avis' }));

    await waitFor(() => {
      expect(patchedAvisBody).toEqual({
        avis: 'favorable',
        commentaire: 'Très bon profil bancaire.',
      });
    });
    expect(await screen.findByText(/Avis « Favorable » enregistré/i)).toBeInTheDocument();
  });
});
