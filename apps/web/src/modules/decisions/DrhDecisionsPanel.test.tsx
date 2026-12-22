import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { resetHttpAuthState } from '@/shared/api/http';
import { resetPanel } from '@/shared/panelStore';

import { DrhDecisionsPanel } from './DrhDecisionsPanel';
import type { DecisionRead, SyntheseRead } from './schemas';

function parseRequestJson(init?: RequestInit): Record<string, unknown> {
  if (typeof init?.body !== 'string') return {};
  return JSON.parse(init.body) as Record<string, unknown>;
}

function makeSynthese(overrides: Partial<SyntheseRead> = {}): SyntheseRead {
  return {
    offre_id: 30,
    offre_titre: 'Lead Développeur Fullstack',
    nb_postes: 1,
    offre_statut: 'DESACCORD_A_ARBITRER',
    synthese_id: 8,
    transmise_le: '2026-12-10T10:00:00Z',
    preparee_par: 4,
    version_mismatch_detected: true,
    versions_comparees: [1, 2],
    version_mismatch_details: [
      {
        grille_version_id: 301,
        grille_version_numero: 1,
        candidature_ids: [1001],
        evaluation_ids: [501],
      },
      {
        grille_version_id: 302,
        grille_version_numero: 2,
        candidature_ids: [1002],
        evaluation_ids: [502],
      },
    ],
    nb_evaluations_soumises: 2,
    entretiens_realises_total: 2,
    entretiens_sans_grille_ids: [],
    pret_pour_transmission: true,
    criteres: [
      {
        critere_id: 1,
        critere_libelle: 'Architecture',
        categorie: 'INDISPENSABLE',
        poids: 60,
        nb_notes: 2,
        moyenne: 4.0,
        note_min: 3,
        note_max: 5,
        ecart: 2,
        divergence_detectee: true,
      },
    ],
    candidats: [
      {
        candidature_id: 1001,
        candidat_nom: 'Amina Boudiaf',
        grille_version_ids: [301],
        nb_evaluations: 1,
        moyenne_globale: 4.5,
        moyenne_ponderee: 4.6,
        recommandations: { RETENIR: 1 },
        criteres: [
          {
            critere_id: 1,
            critere_libelle: 'Architecture',
            categorie: 'INDISPENSABLE',
            poids: 60,
            moyenne: 4.6,
            note_min: 4,
            note_max: 5,
            ecart: 1,
          },
        ],
      },
      {
        candidature_id: 1002,
        candidat_nom: 'Yacine Khelifi',
        grille_version_ids: [302],
        nb_evaluations: 1,
        moyenne_globale: 3.9,
        moyenne_ponderee: 4.0,
        recommandations: { RESERVES: 1 },
        criteres: [
          {
            critere_id: 1,
            critere_libelle: 'Architecture',
            categorie: 'INDISPENSABLE',
            poids: 60,
            moyenne: 3.8,
            note_min: 3,
            note_max: 5,
            ecart: 2,
          },
        ],
      },
    ],
    ...overrides,
  };
}

function makeDisagreementDecision(): DecisionRead {
  return {
    id: 90,
    offre_id: 30,
    statut: 'DESACCORD_A_ARBITRER',
    decision_mode: null,
    candidature_ids_retenues: [],
    motif_arbitrage: null,
    cloturee_par: null,
    cloturee_le: null,
    created_at: '2026-12-10T10:05:00Z',
    aligned: false,
    closure_ready_double_validation: false,
    opinions: [
      {
        id: 1,
        decision_id: 90,
        role: 'manager',
        actor_id: 2,
        revision_number: 1,
        avis: 'RETENIR',
        candidature_ids: [1002],
        motif: 'Très bon fit opérationnel.',
        created_at: '2026-12-10T11:00:00Z',
      },
      {
        id: 2,
        decision_id: 90,
        role: 'drh',
        actor_id: 1,
        revision_number: 1,
        avis: 'RETENIR',
        candidature_ids: [1001],
        motif: 'Score pondéré supérieur et maîtrise architecture.',
        created_at: '2026-12-10T12:00:00Z',
      },
    ],
  };
}

function makeAlignedDecision(): DecisionRead {
  return {
    id: 91,
    offre_id: 30,
    statut: 'EN_DECISION_FINALE',
    decision_mode: null,
    candidature_ids_retenues: [],
    motif_arbitrage: null,
    cloturee_par: null,
    cloturee_le: null,
    created_at: '2026-12-10T10:05:00Z',
    aligned: true,
    closure_ready_double_validation: true,
    opinions: [
      {
        id: 1,
        decision_id: 91,
        role: 'manager',
        actor_id: 2,
        revision_number: 1,
        avis: 'RETENIR',
        candidature_ids: [1001],
        motif: null,
        created_at: '2026-12-10T11:00:00Z',
      },
      {
        id: 2,
        decision_id: 91,
        role: 'drh',
        actor_id: 1,
        revision_number: 1,
        avis: 'RETENIR',
        candidature_ids: [1001],
        motif: null,
        created_at: '2026-12-10T12:00:00Z',
      },
    ],
  };
}

function renderPanel() {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return render(
    <QueryClientProvider client={client}>
      <DrhDecisionsPanel />
    </QueryClientProvider>,
  );
}

describe('DrhDecisionsPanel', () => {
  afterEach(() => {
    vi.restoreAllMocks();
    resetPanel();
    resetHttpAuthState();
  });

  it('affiche l’alerte de version mismatch (v1 vs v2) et impose le motif sur DRH_UNILATERAL_OVERRIDE', async () => {
    let decision = makeDisagreementDecision();
    const clotureCalls: Array<Record<string, unknown>> = [];

    vi.stubGlobal(
      'fetch',
      vi.fn((input: string | URL, init?: RequestInit) => {
        const url = String(input);
        if (url === '/api/offres/30/synthese') {
          return Promise.resolve(new Response(JSON.stringify(makeSynthese()), { status: 200 }));
        }
        if (url === '/api/offres/30/decision/cloturer' && init?.method === 'POST') {
          const body = parseRequestJson(init);
          clotureCalls.push(body);
          decision = {
            ...decision,
            statut: 'CLOTUREE_RETENUE',
            decision_mode: 'DRH_UNILATERAL_OVERRIDE',
            candidature_ids_retenues: [1001],
            motif_arbitrage: typeof body.motif_arbitrage === 'string' ? body.motif_arbitrage : null,
            cloturee_par: 1,
            cloturee_le: '2026-12-11T15:00:00Z',
          };
          return Promise.resolve(
            new Response(
              JSON.stringify({
                decision,
                offre_statut: 'CLOTUREE_RETENUE',
                candidatures_retenues_ids: [1001],
                candidatures_non_retenues_ids: [1002],
                acces_evaluateurs_revoques: 2,
                notifications_envoyees: 4,
              }),
              { status: 200 },
            ),
          );
        }
        if (url === '/api/offres/30/decision') {
          return Promise.resolve(new Response(JSON.stringify(decision), { status: 200 }));
        }
        if (url.startsWith('/api/offres')) {
          return Promise.resolve(
            new Response(
              JSON.stringify({
                items: [
                  {
                    id: 30,
                    demande_id: 10,
                    department_id: 1,
                    recruteur_id: 4,
                    fiche_version_id: 101,
                    statut: decision.statut,
                    statut_libelle: 'Désaccord à arbitrer',
                    version_courante: 2,
                    intitule_courant: 'Lead Développeur Fullstack',
                    lieu_courant: 'Alger',
                    canaux_courants: ['PLATEFORME_EMPLOI'],
                    strategie_statut: 'VALIDEE',
                    created_at: '2026-12-01T08:00:00Z',
                  },
                ],
                total: 1,
                limit: 100,
                offset: 0,
                counts_by_status: { [decision.statut]: 1 },
              }),
              { status: 200 },
            ),
          );
        }
        return Promise.resolve(new Response(JSON.stringify({}), { status: 404 }));
      }),
    );

    renderPanel();

    // Alerte versioning v1 vs v2 visible
    expect(
      await screen.findByText(/Alerte versioning : grilles hétérogènes \(v1 vs v2\)/i),
    ).toBeInTheDocument();
    expect(screen.getByText(/Désaccord DRH \/ Manager à arbitrer/i)).toBeInTheDocument();

    // Sélectionne Amina Boudiaf mais oublie le motif_arbitrage -> bloqué
    fireEvent.click(screen.getByLabelText(/Amina Boudiaf/i));
    fireEvent.click(
      screen.getByRole('button', { name: 'Arbitrer & Clôturer (Décision seule DRH)' }),
    );
    expect(
      await screen.findByText(
        /Le motif d’arbitrage DRH \(DRH_UNILATERAL_OVERRIDE\) est obligatoire/i,
      ),
    ).toBeInTheDocument();
    expect(clotureCalls).toHaveLength(0);

    // Renseigne motif_arbitrage -> clôture unilatérale réussie
    fireEvent.change(screen.getByLabelText(/Motif d’arbitrage obligatoire/i), {
      target: {
        value: 'Arbitrage DRH en faveur du score pondéré 4.60 sur les critères indispensables.',
      },
    });
    fireEvent.click(
      screen.getByRole('button', { name: 'Arbitrer & Clôturer (Décision seule DRH)' }),
    );

    await waitFor(() => {
      expect(clotureCalls).toHaveLength(1);
    });
    expect(clotureCalls[0]?.decision_mode).toBe('DRH_UNILATERAL_OVERRIDE');
    expect(clotureCalls[0]?.candidature_ids_retenues).toEqual([1001]);
  });

  it('permet la clôture en Double Validation lorsque DRH et Manager sont alignés', async () => {
    let decision = makeAlignedDecision();
    const clotureCalls: Array<Record<string, unknown>> = [];

    vi.stubGlobal(
      'fetch',
      vi.fn((input: string | URL, init?: RequestInit) => {
        const url = String(input);
        if (url === '/api/offres/30/synthese') {
          return Promise.resolve(
            new Response(
              JSON.stringify(
                makeSynthese({
                  offre_statut: 'EN_DECISION_FINALE',
                  version_mismatch_detected: false,
                  versions_comparees: [1],
                  version_mismatch_details: [],
                }),
              ),
              { status: 200 },
            ),
          );
        }
        if (url === '/api/offres/30/decision/cloturer' && init?.method === 'POST') {
          const body = parseRequestJson(init);
          clotureCalls.push(body);
          decision = {
            ...decision,
            statut: 'CLOTUREE_RETENUE',
            decision_mode: 'DOUBLE_VALIDATION',
            candidature_ids_retenues: [1001],
            cloturee_par: 1,
            cloturee_le: '2026-12-11T16:00:00Z',
          };
          return Promise.resolve(
            new Response(
              JSON.stringify({
                decision,
                offre_statut: 'CLOTUREE_RETENUE',
                candidatures_retenues_ids: [1001],
                candidatures_non_retenues_ids: [1002],
                acces_evaluateurs_revoques: 3,
                notifications_envoyees: 5,
              }),
              { status: 200 },
            ),
          );
        }
        if (url === '/api/offres/30/decision') {
          return Promise.resolve(new Response(JSON.stringify(decision), { status: 200 }));
        }
        if (url.startsWith('/api/offres')) {
          return Promise.resolve(
            new Response(
              JSON.stringify({
                items: [
                  {
                    id: 30,
                    demande_id: 10,
                    department_id: 1,
                    recruteur_id: 4,
                    fiche_version_id: 101,
                    statut: 'EN_DECISION_FINALE',
                    statut_libelle: 'En décision finale',
                    version_courante: 1,
                    intitule_courant: 'Lead Développeur Fullstack',
                    lieu_courant: 'Alger',
                    canaux_courants: ['PLATEFORME_EMPLOI'],
                    strategie_statut: 'VALIDEE',
                    created_at: '2026-12-01T08:00:00Z',
                  },
                ],
                total: 1,
                limit: 100,
                offset: 0,
                counts_by_status: { EN_DECISION_FINALE: 1 },
              }),
              { status: 200 },
            ),
          );
        }
        return Promise.resolve(new Response(JSON.stringify({}), { status: 404 }));
      }),
    );

    renderPanel();

    const closeBtn = await screen.findByRole('button', {
      name: 'Enregistrer & Clôturer (Double Validation)',
    });
    fireEvent.click(closeBtn);

    await waitFor(() => {
      expect(clotureCalls).toHaveLength(1);
    });
    expect(clotureCalls[0]?.decision_mode).toBe('DOUBLE_VALIDATION');
    expect(await screen.findByText(/3 accès évaluateur\(s\) révoqué\(s\)/i)).toBeInTheDocument();
  });
});
