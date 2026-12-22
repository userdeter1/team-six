import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { resetHttpAuthState } from '@/shared/api/http';
import { resetPanel, usePanelState } from '@/shared/panelStore';

import { JsonUiRenderer } from './renderer/JsonUiRenderer';

function PanelObserver() {
  const { activePanel } = usePanelState();
  return (
    <output data-testid="panel-state">
      {activePanel
        ? JSON.stringify({
            kind: activePanel.kind,
            title: activePanel.title,
            payload: activePanel.payload,
          })
        : 'none'}
    </output>
  );
}

function renderWithQuery(ui: React.ReactElement, client?: QueryClient) {
  const queryClient = client ?? new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return {
    queryClient,
    ...render(
      <QueryClientProvider client={queryClient}>
        {ui}
        <PanelObserver />
      </QueryClientProvider>,
    ),
  };
}

describe('JsonUiRenderer (FE-08)', () => {
  afterEach(() => {
    resetPanel();
    resetHttpAuthState();
    vi.restoreAllMocks();
  });

  it('rend les 7 cartes Zod autorisées et couple les clics au Panneau Droit', async () => {
    const onSelectPrompt = vi.fn();
    const fetchMock = vi.fn((url: string) => {
      if (url === '/api/assistant/actions/act-42/approve') {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              action_id: 'act-42',
              status: 'CONFIRMEE',
              message: '5 entretiens replanifiés et candidats notifiés.',
              run_id: 'run-approve-42',
              ui_blocks: [],
              open_panel: null,
            }),
            { status: 200 },
          ),
        );
      }
      return Promise.resolve(new Response(JSON.stringify({}), { status: 200 }));
    });
    vi.stubGlobal('fetch', fetchMock);

    const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const invalidateSpy = vi.spyOn(queryClient, 'invalidateQueries');

    const blocks = [
      {
        type: 'rag_results_card',
        props: {
          query: 'Power BI en contexte bancaire',
          offre_id: 7,
          candidates: [
            {
              candidature_id: 12,
              candidate_label: 'Amina Boudiaf',
              summary: '3 ans de reporting réglementaire Power BI chez BNA.',
              experience_type: 'experience_pro',
              citations: [
                {
                  document_id: 88,
                  chunk_id: 3,
                  filename: 'cv_amina_boudiaf.pdf',
                  page: 2,
                  section: 'Expériences',
                  excerpt: 'Pilotage des tableaux de bord Power BI pour la direction risques BNA.',
                  score: 0.94,
                },
              ],
            },
          ],
          weak_mentions_excluded: [
            {
              candidature_id: 19,
              candidate_label: 'Karim Mansouri',
              reason: 'Formation courte Power BI de 2 jours sans pratique bancaire',
            },
          ],
          uncovered_points: [],
        },
      },
      {
        type: 'approval_card',
        props: {
          action_id: 'act-42',
          action_type: 'reschedule_interview',
          title: 'Replanifier 5 entretiens suite au désistement de Mehdi',
          summary: 'Déplace les entretiens du mardi après-midi vers jeudi matin.',
          effects: ['5 entretiens déplacés', '5 candidats notifiés par email'],
          notified_recipients: ['sarah.benali@example.dz', 'mehdi@doxa.dz'],
          parameters: { offre_id: 7 },
          status: 'EN_ATTENTE',
          confirm_label: 'Confirmer',
          reject_label: 'Refuser',
        },
      },
      {
        type: 'schedule_table_card',
        props: {
          offre_id: 7,
          offre_title: 'Data Analyst Senior',
          entries: [
            {
              candidature_id: 12,
              candidate_label: 'Amina Boudiaf',
              interview_type: 'TECHNIQUE',
              evaluator_ids: [4],
              evaluator_names: ['Mehdi Benali'],
              assigned_criteria: ['Power BI', 'SQL'],
              proposed_slots: [
                {
                  start_at: '2026-12-23T09:00:00Z',
                  end_at: '2026-12-23T10:00:00Z',
                  modalite: 'visio',
                  location_or_link: 'Salle Visio A',
                },
                {
                  start_at: '2026-12-24T14:00:00Z',
                  end_at: '2026-12-24T15:00:00Z',
                  modalite: 'presentiel',
                  location_or_link: 'Alger Hydra',
                },
              ],
            },
          ],
          conflicts: [],
        },
      },
      {
        type: 'interview_questions_card',
        props: {
          entretien_id: 31,
          candidature_id: 12,
          candidate_label: 'Amina Boudiaf',
          groups: [
            {
              competence: 'Power BI & DAX',
              category: 'TECHNIQUE',
              questions: [
                {
                  question: 'Comment gérez-vous la sécurité au niveau des lignes (RLS) ?',
                  expected_signal: 'Rôles dynamiques USERPRINCIPALNAME et gouvernance',
                },
              ],
            },
          ],
        },
      },
      {
        type: 'channel_strategy_card',
        props: {
          offre_id: 7,
          recommended_channels: [
            {
              channel_code: 'CABINET_SPECIALISE',
              label: 'Cabinet spécialisé Data & Banque',
              priority: 1,
              score: 91,
              guidance: 'Pénurie forte sur profils Data Analyst bancaires à Alger.',
              sources: [
                {
                  axis: 'marche',
                  claim: 'Tension recrutement BI bancaire T4 2026',
                  url: 'https://example.com/etude-marche',
                  excerpt: 'Délai moyen de recrutement supérieur à 75 jours.',
                  consulted_at: '2026-12-15',
                  stale_warning: false,
                },
              ],
            },
          ],
          use_cabinet: true,
          cabinet_justification: 'Profil rare avec double compétence banque + Power BI.',
          suggested_cabinets: ['Maghreb Talents Data'],
          missing_axes: [],
        },
      },
      {
        type: 'status_alert_card',
        props: {
          code: 'CLARIFICATION_REQUIRED',
          severity: 'warning',
          title: 'Précisez votre demande',
          reason: 'Souhaitez-vous filtrer les CV ou planifier les entretiens ?',
          recommended_actions: ['Sélectionnez une des deux options ci-dessous.'],
          missing_parameters: [],
          clarification_choices: ['Filtrer les CV Power BI', 'Organiser les entretiens'],
        },
      },
      {
        type: 'run_log_drawer',
        props: {
          run_id: 'run-demo-999',
          assistant: 'A4',
          total_duration_ms: 420,
          total_tokens_in: 610,
          total_tokens_out: 180,
          steps: [
            {
              run_id: 'run-demo-999',
              assistant: 'A4',
              node: 'rag_retrieval',
              tool_name: 'search_documents',
              duration_ms: 190,
              tokens_in: 0,
              tokens_out: 0,
              status: 'OK',
            },
          ],
        },
      },
    ];

    renderWithQuery(
      <JsonUiRenderer blocks={blocks} userRole="recruteur" onSelectPrompt={onSelectPrompt} />,
      queryClient,
    );

    // 1. rag_results_card + mentions faibles + citation -> DocumentViewerDrawer
    expect(
      screen.getByText(/Mentions faibles \/ formations courtes écartées/i),
    ).toBeInTheDocument();
    expect(screen.getByText(/Formation courte Power BI de 2 jours/i)).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: /cv_amina_boudiaf\.pdf/i }));
    expect(screen.getByTestId('panel-state').textContent).toContain('"kind":"document-viewer"');
    expect(screen.getByTestId('panel-state').textContent).toContain('"document_id":88');

    // 2. schedule_table_card -> panneau Planning
    fireEvent.click(screen.getByRole('button', { name: /Ouvrir dans le panneau Planning/i }));
    expect(screen.getByTestId('panel-state').textContent).toContain(
      '"kind":"eval-interne-planning"',
    );
    expect(screen.getByTestId('panel-state').textContent).toContain('"offre_id":7');

    // 3. interview_questions_card -> panneau Grille
    fireEvent.click(screen.getByRole('button', { name: /Ouvrir la grille d’évaluation/i }));
    expect(screen.getByTestId('panel-state').textContent).toContain('"kind":"evaluation-grille"');
    expect(screen.getByTestId('panel-state').textContent).toContain('"entretien_id":31');

    // 4. channel_strategy_card -> pré-remplissage Stratégie
    fireEvent.click(screen.getByRole('button', { name: /Pré-remplir le panneau Stratégie/i }));
    expect(screen.getByTestId('panel-state').textContent).toContain('"kind":"recruteur-offres"');
    expect(screen.getByTestId('panel-state').textContent).toContain('CABINET_SPECIALISE');

    // 5. status_alert_card clarification choice
    fireEvent.click(screen.getByRole('button', { name: 'Filtrer les CV Power BI' }));
    expect(onSelectPrompt).toHaveBeenCalledWith('Filtrer les CV Power BI');

    // 6. run_log_drawer dépliable
    const logBtn = screen.getByRole('button', { name: /Étapes exécutées/i });
    expect(logBtn).toHaveAttribute('aria-expanded', 'false');
    fireEvent.click(logBtn);
    expect(logBtn).toHaveAttribute('aria-expanded', 'true');
    expect(screen.getByText(/search_documents/i)).toBeInTheDocument();

    // 7. approval_card confirmation (usage unique + invalidation TanStack Query)
    fireEvent.click(screen.getByRole('button', { name: 'Confirmer' }));
    await waitFor(() => {
      expect(
        screen.getByText(/5 entretiens replanifiés et candidats notifiés/i),
      ).toBeInTheDocument();
    });
    expect(fetchMock).toHaveBeenCalledWith(
      '/api/assistant/actions/act-42/approve',
      expect.objectContaining({ method: 'POST' }),
    );
    expect(screen.queryByRole('button', { name: 'Confirmer' })).not.toBeInTheDocument();
    expect(invalidateSpy).toHaveBeenCalled();
  });

  it('rejette tout type de carte inconnu ou malformé avec un fallback texte échappé sans XSS', () => {
    const maliciousBlocks = [
      {
        type: 'raw_html_card',
        props: {
          title: '<script>window.__xss=1</script><img src=x onerror=alert(1)>',
        },
      },
      {
        type: 'rag_results_card',
        props: {
          // query manquant -> invalide selon Zod
          offre_id: 'not-a-number',
        },
      },
    ];

    const { container } = renderWithQuery(
      <JsonUiRenderer blocks={maliciousBlocks} userRole="recruteur" />,
    );

    expect(container.querySelector('script')).toBeNull();
    expect(container.querySelector('img')).toBeNull();
    expect(screen.getByText(/Type de carte non autorisé/i)).toBeInTheDocument();
    expect(screen.getByText(/<script>window\.__xss=1<\/script>/i)).toBeInTheDocument();
    expect(screen.getByText(/non conforme au contrat Zod/i)).toBeInTheDocument();
  });
});
