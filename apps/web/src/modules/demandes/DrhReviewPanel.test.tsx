import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { resetHttpAuthState } from '@/shared/api/http';
import { resetPanel } from '@/shared/panelStore';

import { DrhReviewPanel } from './DrhReviewPanel';
import type { DemandeDetailRead, DemandeSummaryRead } from './drhSchemas';

function parseRequestJson(init?: RequestInit): Record<string, unknown> {
  if (typeof init?.body !== 'string') return {};
  return JSON.parse(init.body) as Record<string, unknown>;
}

function makeDemandeDetail(overrides: Partial<DemandeDetailRead> = {}): DemandeDetailRead {
  return {
    id: 10,
    department_id: 1,
    manager_id: 2,
    statut: 'EN_EXAMEN_DRH',
    statut_libelle: 'En examen DRH',
    est_refusee: false,
    version_courante: 1,
    created_at: '2026-12-01T09:00:00Z',
    versions: [
      {
        id: 101,
        demande_id: 10,
        numero: 1,
        cause: 'creation_poste',
        poste_remplace: null,
        justification: 'Renforcement de l’équipe Data & BI pour 2027.',
        intitule: 'Data Analyst Senior',
        missions: 'Construire les tableaux de bord direction et automatiser les pipelines.',
        responsabilites: 'Qualité des données et gouvernance KPI.',
        nb_postes: 2,
        lieux_json: [{ wilaya: 'Alger', nb_postes: 2 }],
        experience_min_mois: 36,
        langues_json: [{ langue: 'Français', niveau: 'C1', categorie: 'INDISPENSABLE' }],
        date_souhaitee: '2027-02-01',
        type_contrat: 'CDI',
        locked_at: null,
        author_id: 2,
        created_at: '2026-12-01T09:00:00Z',
        criteres: [
          {
            id: 1,
            fiche_version_id: 101,
            libelle: 'SQL & PostgreSQL',
            competence_id: 5,
            categorie: 'INDISPENSABLE',
            rang: 1,
            poids: 60,
            mode_verification: 'test',
            description: null,
          },
          {
            id: 2,
            fiche_version_id: 101,
            libelle: 'Power BI',
            competence_id: 6,
            categorie: 'FORMABLE',
            rang: 2,
            poids: 40,
            mode_verification: 'entretien',
            description: null,
          },
        ],
      },
    ],
    precisions: [],
    ...overrides,
  };
}

function renderPanel() {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return render(
    <QueryClientProvider client={client}>
      <DrhReviewPanel />
    </QueryClientProvider>,
  );
}

describe('DrhReviewPanel', () => {
  afterEach(() => {
    vi.restoreAllMocks();
    resetPanel();
    resetHttpAuthState();
  });

  it('affiche la fiche, bloque PRECISION_DEMANDEE sans question et soumet des questions ciblées', async () => {
    let detail = makeDemandeDetail();
    const examinerCalls: Array<Record<string, unknown>> = [];

    vi.stubGlobal(
      'fetch',
      vi.fn((input: string | URL, init?: RequestInit) => {
        const url = String(input);
        if (url.startsWith('/api/organisation/departments')) {
          return Promise.resolve(
            new Response(
              JSON.stringify({
                items: [{ id: 1, nom: 'Data & Analytics' }],
                total: 1,
                limit: 100,
                offset: 0,
              }),
              { status: 200 },
            ),
          );
        }
        if (url === '/api/demandes/10/examiner' && init?.method === 'POST') {
          const body = parseRequestJson(init);
          examinerCalls.push(body);
          detail = makeDemandeDetail({
            statut: 'PRECISION_DEMANDEE',
            statut_libelle: 'Précisions demandées',
            precisions: [
              {
                id: 50,
                demande_id: 10,
                fiche_version_id: 101,
                question: 'Précisez le niveau Python attendu.',
                champ_vise: 'criteres',
                posee_par: 1,
                reponse: null,
                repondu_le: null,
                created_at: '2026-12-02T10:00:00Z',
              },
            ],
          });
          return Promise.resolve(new Response(JSON.stringify(detail), { status: 200 }));
        }
        if (url === '/api/demandes/10') {
          return Promise.resolve(new Response(JSON.stringify(detail), { status: 200 }));
        }
        if (url.startsWith('/api/demandes')) {
          const summary: DemandeSummaryRead = {
            id: detail.id,
            department_id: detail.department_id,
            manager_id: detail.manager_id,
            statut: detail.statut,
            statut_libelle: detail.statut_libelle,
            est_refusee: detail.est_refusee,
            version_courante: detail.version_courante,
            intitule_courant: 'Data Analyst Senior',
            nb_postes_courant: 2,
            created_at: detail.created_at,
          };
          return Promise.resolve(
            new Response(JSON.stringify({ items: [summary], total: 1, limit: 50, offset: 0 }), {
              status: 200,
            }),
          );
        }
        return Promise.resolve(new Response(JSON.stringify({}), { status: 404 }));
      }),
    );

    renderPanel();

    expect(await screen.findByText('SQL & PostgreSQL')).toBeInTheDocument();
    expect(screen.getByText('60%')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('radio', { name: /Demander des précisions/i }));
    expect(
      screen.getByText(/Le dossier passe en « À préciser »\. Ce n’est pas un refus\./i),
    ).toBeInTheDocument();

    // Soumission sans question -> bloquée par Zod
    fireEvent.click(screen.getByRole('button', { name: 'Envoyer les demandes de précisions' }));
    expect(await screen.findByText(/Ajoutez au moins une question ciblée/i)).toBeInTheDocument();
    expect(examinerCalls).toHaveLength(0);

    // Saisie d'une question ciblée -> soumission réussie
    fireEvent.change(screen.getByLabelText(/Question ciblée #1/i), {
      target: { value: 'Précisez le niveau Python attendu.' },
    });
    fireEvent.click(screen.getByRole('button', { name: 'Envoyer les demandes de précisions' }));

    await waitFor(() => {
      expect(examinerCalls).toHaveLength(1);
    });
    expect(examinerCalls[0]?.decision).toBe('PRECISION_DEMANDEE');
    expect(
      await screen.findByText(/ce n’est pas un refus/i, { selector: 'span' }),
    ).toBeInTheDocument();
  });

  it('impose un motif obligatoire sur REFUSER et permet de VALIDER en figeant v1', async () => {
    let detail = makeDemandeDetail();
    const examinerCalls: Array<Record<string, unknown>> = [];

    vi.stubGlobal(
      'fetch',
      vi.fn((input: string | URL, init?: RequestInit) => {
        const url = String(input);
        if (url.startsWith('/api/organisation/departments')) {
          return Promise.resolve(
            new Response(
              JSON.stringify({
                items: [{ id: 1, nom: 'Data & Analytics' }],
                total: 1,
                limit: 100,
                offset: 0,
              }),
              { status: 200 },
            ),
          );
        }
        if (url === '/api/demandes/10/examiner' && init?.method === 'POST') {
          const body = parseRequestJson(init);
          examinerCalls.push(body);
          detail = makeDemandeDetail({
            statut: 'OFFRE_EN_PREPARATION',
            statut_libelle: 'Offre en préparation',
            versions: detail.versions.map((version) => ({
              ...version,
              locked_at: '2026-12-03T11:00:00Z',
            })),
          });
          return Promise.resolve(new Response(JSON.stringify(detail), { status: 200 }));
        }
        if (url === '/api/demandes/10') {
          return Promise.resolve(new Response(JSON.stringify(detail), { status: 200 }));
        }
        if (url.startsWith('/api/demandes')) {
          return Promise.resolve(
            new Response(
              JSON.stringify({
                items: [
                  {
                    id: 10,
                    department_id: 1,
                    manager_id: 2,
                    statut: detail.statut,
                    statut_libelle: detail.statut_libelle,
                    est_refusee: false,
                    version_courante: 1,
                    intitule_courant: 'Data Analyst Senior',
                    nb_postes_courant: 2,
                    created_at: detail.created_at,
                  },
                ],
                total: 1,
                limit: 50,
                offset: 0,
              }),
              { status: 200 },
            ),
          );
        }
        return Promise.resolve(new Response(JSON.stringify({}), { status: 404 }));
      }),
    );

    renderPanel();
    await screen.findByText('SQL & PostgreSQL');

    // Choix REFUSER sans motif -> erreur
    fireEvent.click(screen.getByRole('radio', { name: /Non, refuser/i }));
    fireEvent.click(screen.getByRole('button', { name: 'Confirmer le refus' }));
    expect(await screen.findByText(/Le motif de refus est obligatoire/i)).toBeInTheDocument();
    expect(examinerCalls).toHaveLength(0);

    // Bascule sur VALIDER -> fige v1
    fireEvent.click(screen.getByRole('radio', { name: /Oui, valider/i }));
    fireEvent.click(screen.getByRole('button', { name: /Valider et figer v1/i }));

    await waitFor(() => {
      expect(examinerCalls).toHaveLength(1);
    });
    expect(examinerCalls[0]?.decision).toBe('VALIDER');
    expect(await screen.findByText(/fiche v1 est figée/i)).toBeInTheDocument();
  });
});
