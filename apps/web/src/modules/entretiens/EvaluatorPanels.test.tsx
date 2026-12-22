import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { AuthProvider } from '@/modules/auth';
import { resetHttpAuthState } from '@/shared/api/http';
import { resetPanel, usePanelState } from '@/shared/panelStore';

import { AvailabilityWithdrawalPanel } from './AvailabilityWithdrawalPanel';
import { EvaluatorDirectoryPanel } from './EvaluatorDirectoryPanel';
import { InternalEvaluatorPlanningPanel } from './InternalEvaluatorPlanningPanel';
import { OperationalInterviewsPanel } from './OperationalInterviewsPanel';

function PanelAndChatSpy() {
  const { activePanel, pendingChatPrompt } = usePanelState();
  return (
    <div>
      <output data-testid="spy-panel-kind">{activePanel?.kind ?? 'none'}</output>
      <output data-testid="spy-chat-prompt">{pendingChatPrompt ?? ''}</output>
    </div>
  );
}

function renderWithProviders(ui: React.ReactElement) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return render(
    <QueryClientProvider client={client}>
      <AuthProvider>
        <PanelAndChatSpy />
        {ui}
      </AuthProvider>
    </QueryClientProvider>,
  );
}

describe('Panneaux Évaluateurs (FE-07)', () => {
  afterEach(() => {
    vi.restoreAllMocks();
    resetPanel();
    resetHttpAuthState();
  });

  it('affiche les badges Conflit / Désistement / REPORT_A_TRAITER et pré-remplit le chat depuis le planning', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn((input: string | URL) => {
        const url = String(input);
        if (url === '/api/auth/refresh') {
          return Promise.resolve(new Response(JSON.stringify({}), { status: 401 }));
        }
        if (url.startsWith('/api/disponibilites')) {
          return Promise.resolve(
            new Response(
              JSON.stringify({
                items: [
                  {
                    id: 1,
                    user_id: 7,
                    debut: '2027-01-12T13:00:00Z',
                    fin: '2027-01-12T17:00:00Z',
                    disponible: false,
                    created_at: '2027-01-10T08:00:00Z',
                  },
                ],
                total: 1,
                limit: 100,
                offset: 0,
              }),
              { status: 200 },
            ),
          );
        }
        if (url.startsWith('/api/entretiens')) {
          return Promise.resolve(
            new Response(
              JSON.stringify({
                items: [
                  {
                    id: 401,
                    candidature_id: 201,
                    offre_id: 11,
                    offre_version_id: 21,
                    type: 'technique',
                    duree_minutes: 60,
                    modalite: 'visio',
                    lieu_ou_lien: 'https://visio.doxa.example/401',
                    debut: '2027-01-12T14:00:00Z',
                    fin: '2027-01-12T15:00:00Z',
                    statut: 'REPORT_A_TRAITER',
                    consignes_candidat: null,
                    commentaire_candidat: 'Aucune plage ne convient cette semaine.',
                    organise_par: 5,
                    created_at: '2027-01-05T10:00:00Z',
                    proposed_slots: [],
                    assignments: [
                      {
                        id: 1,
                        entretien_id: 401,
                        evaluator_id: 7,
                        critere_ids: [10],
                        questions_json: [],
                        status: 'ASSIGNEE',
                      },
                    ],
                  },
                  {
                    id: 402,
                    candidature_id: 202,
                    offre_id: 11,
                    offre_version_id: 21,
                    type: 'technique',
                    duree_minutes: 60,
                    modalite: 'visio',
                    lieu_ou_lien: 'https://visio.doxa.example/402',
                    debut: '2027-01-12T14:30:00Z',
                    fin: '2027-01-12T15:30:00Z',
                    statut: 'CONFIRME',
                    consignes_candidat: null,
                    commentaire_candidat: null,
                    organise_par: 5,
                    created_at: '2027-01-05T10:00:00Z',
                    proposed_slots: [],
                    assignments: [
                      {
                        id: 2,
                        entretien_id: 402,
                        evaluator_id: 7,
                        critere_ids: [10],
                        questions_json: [],
                        status: 'ASSIGNEE',
                      },
                    ],
                  },
                ],
                total: 2,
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

    renderWithProviders(<InternalEvaluatorPlanningPanel />);

    expect(
      await screen.findByText(/Note candidat : « Aucune plage ne convient/i),
    ).toBeInTheDocument();
    expect(screen.getAllByText('Conflit').length).toBeGreaterThanOrEqual(1);
    expect(screen.getAllByText('Désistement').length).toBeGreaterThanOrEqual(1);

    const replanBtns = screen.getAllByRole('button', { name: 'Replanifier dans le chat' });
    const firstBtn = replanBtns[0];
    expect(firstBtn).toBeDefined();
    if (firstBtn) {
      fireEvent.click(firstBtn);
    }
    expect(screen.getByTestId('spy-chat-prompt')).toHaveTextContent(
      /Replanifier l’entretien #401/i,
    );
  });

  it('filtre l’annuaire évaluateurs par compétence (niveau >= 4) et affiche les questions IA (A9) chez Mehdi', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn((input: string | URL) => {
        const url = String(input);
        if (url === '/api/auth/refresh') {
          return Promise.resolve(new Response(JSON.stringify({}), { status: 401 }));
        }
        if (url.startsWith('/api/organisation/evaluateurs')) {
          return Promise.resolve(
            new Response(
              JSON.stringify({
                items: [
                  {
                    id: 7,
                    email: 'mehdi@doxa.dz',
                    nom: 'Bensaid',
                    prenom: 'Mehdi',
                    role: 'evaluateur',
                    department_id: 1,
                    competences: [
                      {
                        competence_id: 10,
                        libelle: 'Architecture logicielle',
                        categorie: 'tech',
                        niveau: 5,
                      },
                    ],
                  },
                ],
                total: 1,
                limit: 100,
                offset: 0,
              }),
              { status: 200 },
            ),
          );
        }
        if (url.startsWith('/api/disponibilites')) {
          return Promise.resolve(
            new Response(JSON.stringify({ items: [], total: 0, limit: 100, offset: 0 }), {
              status: 200,
            }),
          );
        }
        if (url.startsWith('/api/entretiens')) {
          return Promise.resolve(
            new Response(
              JSON.stringify({
                items: [
                  {
                    id: 500,
                    candidature_id: 300,
                    offre_id: 11,
                    offre_version_id: 21,
                    type: 'technique',
                    duree_minutes: 60,
                    modalite: 'presentiel',
                    lieu_ou_lien: 'Salle Atlas, Alger',
                    debut: '2027-01-12T14:00:00Z',
                    fin: '2027-01-12T15:00:00Z',
                    statut: 'CONFIRME',
                    consignes_candidat: null,
                    commentaire_candidat: null,
                    organise_par: 5,
                    created_at: '2027-01-05T10:00:00Z',
                    proposed_slots: [],
                    assignments: [
                      {
                        id: 15,
                        entretien_id: 500,
                        evaluator_id: 7,
                        critere_ids: [10],
                        questions_json: [
                          {
                            categorie: 'TECHNIQUE',
                            question: 'Comment isoler un verrou PostgreSQL sur forte concurrence ?',
                            critere_libelle: 'Architecture',
                          },
                          {
                            categorie: 'RAISONNEMENT',
                            question: 'Quels compromis entre latence et cohérence stricte ?',
                          },
                          {
                            categorie: 'MISE_EN_SITUATION',
                            question: 'Diagnostiquez une fuite de connexions en production.',
                          },
                        ],
                        status: 'ASSIGNEE',
                      },
                    ],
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

    const dir = renderWithProviders(<EvaluatorDirectoryPanel />);
    expect(await screen.findByText('Mehdi Bensaid')).toBeInTheDocument();
    expect(screen.getByText('Architecture logicielle · niv. 5')).toBeInTheDocument();
    dir.unmount();

    const ops = renderWithProviders(<OperationalInterviewsPanel />);
    expect(
      await screen.findByText('Comment isoler un verrou PostgreSQL sur forte concurrence ?'),
    ).toBeInTheDocument();
    expect(screen.getByText('Technique')).toBeInTheDocument();
    expect(screen.getByText('Raisonnement')).toBeInTheDocument();
    expect(screen.getByText('Mise en situation')).toBeInTheDocument();

    // Test d'ouverture directe du CV hors périmètre (403)
    fireEvent.click(screen.getByRole('button', { name: 'Tester l’accès CV (403)' }));
    expect(screen.getByTestId('spy-panel-kind')).toHaveTextContent('document-viewer');
    ops.unmount();

    // Bouton d'urgence pré-remplissant le chat A6
    renderWithProviders(<AvailabilityWithdrawalPanel />);
    await waitFor(() => {
      expect(
        screen.getByRole('button', { name: 'Pré-remplir le désistement dans le chat (A6)' }),
      ).toBeInTheDocument();
    });
    fireEvent.click(
      screen.getByRole('button', { name: 'Pré-remplir le désistement dans le chat (A6)' }),
    );
    expect(screen.getByTestId('spy-chat-prompt')).toHaveTextContent(/Désistement d’urgence/i);
  });
});
