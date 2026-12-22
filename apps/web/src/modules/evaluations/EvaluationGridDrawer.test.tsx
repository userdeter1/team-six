import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { resetHttpAuthState } from '@/shared/api/http';
import { resetPanel, usePanelState } from '@/shared/panelStore';

import { EvaluationGridDrawer } from './EvaluationGridDrawer';
import type { EvaluationRead } from './schemas';

function parseRequestJson(init?: RequestInit): Record<string, unknown> {
  if (typeof init?.body !== 'string') return {};
  return JSON.parse(init.body) as Record<string, unknown>;
}

function PanelSpy() {
  const { activePanel } = usePanelState();
  return <output data-testid="eval-panel-kind">{activePanel?.kind ?? 'none'}</output>;
}

function makeEvaluation(overrides: Partial<EvaluationRead> = {}): EvaluationRead {
  return {
    id: 61,
    entretien_id: 500,
    candidature_id: 300,
    offre_id: 11,
    evaluator_id: 7,
    grille_version_id: 22,
    grille_version_numero: 2,
    statut: 'BROUILLON',
    appreciation_generale: null,
    recommandation: null,
    soumise_le: null,
    created_at: '2027-01-12T15:00:00Z',
    updated_at: '2027-01-12T15:00:00Z',
    assigned_critere_ids: [10],
    notes: [
      {
        critere_id: 10,
        critere_libelle: 'Architecture logicielle',
        categorie: 'INDISPENSABLE',
        poids: 60,
        rang: 1,
        note: null,
        observation: '',
      },
    ],
    cv_access_revoked: false,
    ...overrides,
  };
}

function renderDrawer() {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return render(
    <QueryClientProvider client={client}>
      <PanelSpy />
      <EvaluationGridDrawer entretienId={500} candidatureId={300} />
    </QueryClientProvider>,
  );
}

describe('EvaluationGridDrawer (FE-07)', () => {
  afterEach(() => {
    vi.restoreAllMocks();
    resetPanel();
    resetHttpAuthState();
  });

  it('bloque la soumission si note (1..5) ou observation manque, puis soumet, verrouille et révoque l’accès CV', async () => {
    let evaluation = makeEvaluation();
    const submitCalls: Array<Record<string, unknown>> = [];

    vi.stubGlobal(
      'fetch',
      vi.fn((input: string | URL, init?: RequestInit) => {
        const url = String(input);
        if (url === '/api/entretiens/500/evaluation/soumettre' && init?.method === 'POST') {
          const body = parseRequestJson(init);
          submitCalls.push(body);
          evaluation = makeEvaluation({
            statut: 'SOUMISE',
            appreciation_generale:
              typeof body.appreciation_generale === 'string' ? body.appreciation_generale : null,
            recommandation: 'favorable',
            soumise_le: '2027-01-12T16:10:00Z',
            cv_access_revoked: true,
            notes: [
              {
                critere_id: 10,
                critere_libelle: 'Architecture logicielle',
                categorie: 'INDISPENSABLE',
                poids: 60,
                rang: 1,
                note: 5,
                observation: 'Maîtrise solide des architectures distribuées.',
              },
            ],
          });
          return Promise.resolve(new Response(JSON.stringify(evaluation), { status: 200 }));
        }
        if (url === '/api/entretiens/500/evaluation') {
          return Promise.resolve(new Response(JSON.stringify(evaluation), { status: 200 }));
        }
        return Promise.resolve(new Response(JSON.stringify({}), { status: 404 }));
      }),
    );

    renderDrawer();

    expect(await screen.findByText('Grille v2')).toBeInTheDocument();
    expect(screen.getByText('Architecture logicielle')).toBeInTheDocument();

    // Tentative de soumission vide -> bloquée par Zod (note 1..5 manquante)
    fireEvent.click(screen.getByRole('button', { name: 'Soumettre la grille' }));
    expect(
      await screen.findByText(/Renseignez une note comprise entre 1 et 5/i),
    ).toBeInTheDocument();
    expect(submitCalls).toHaveLength(0);

    // Note = 5 mais observation vide -> toujours bloquée
    const scaleGroup = screen.getByRole('radiogroup', {
      name: /Note de 1 à 5 pour Architecture logicielle/i,
    });
    fireEvent.click(within(scaleGroup).getByRole('radio', { name: '5' }));
    fireEvent.click(screen.getByRole('button', { name: 'Soumettre la grille' }));
    expect(
      await screen.findByText(/Une observation explicite est obligatoire/i),
    ).toBeInTheDocument();
    expect(submitCalls).toHaveLength(0);

    // Complète observation + appréciation + recommandation -> soumission réussie
    fireEvent.change(screen.getByLabelText(/Observation obligatoire/i), {
      target: { value: 'Maîtrise solide des architectures distribuées.' },
    });
    fireEvent.change(screen.getByLabelText(/Appréciation générale/i), {
      target: { value: 'Excellent candidat senior, autonome et rigoureux.' },
    });
    fireEvent.click(screen.getByRole('radio', { name: 'Favorable' }));
    fireEvent.click(screen.getByRole('button', { name: 'Soumettre la grille' }));

    await waitFor(() => {
      expect(submitCalls).toHaveLength(1);
    });
    expect(submitCalls[0]?.recommandation).toBe('favorable');
    expect(
      await screen.findByText(/Grille soumise \(v2\) — lecture seule & accès CV révoqué/i),
    ).toBeInTheDocument();

    // Bouton de vérification 403 ouvre DocumentViewerDrawer
    fireEvent.click(screen.getByRole('button', { name: 'Tenter d’ouvrir le CV (vérifier 403)' }));
    expect(screen.getByTestId('eval-panel-kind')).toHaveTextContent('document-viewer');
  });
});
