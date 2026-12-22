import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { resetHttpAuthState } from '@/shared/api/http';
import { resetPanel } from '@/shared/panelStore';

import { DrhStrategyReviewPanel } from './DrhStrategyReviewPanel';
import type { OffreDetailRead } from './schemas';

function parseRequestJson(init?: RequestInit): Record<string, unknown> {
  if (typeof init?.body !== 'string') return {};
  return JSON.parse(init.body) as Record<string, unknown>;
}

function makeOffreDetail(overrides: Partial<OffreDetailRead> = {}): OffreDetailRead {
  const strategie = {
    id: 77,
    offre_id: 21,
    canaux: ['RESEAUX_PROFESSIONNELS', 'CABINET_SPECIALISE'] as const,
    justification: 'Profil Cybersécurité pénurique sur le marché algérien.',
    cabinet_id: 3,
    cabinet_nom_ou_type: 'Atlas Executive Search (IT & Cyber)',
    motif_penurie: 'Moins de 15 profils seniors disponibles en local.',
    delai_budget_indicatif: '6 semaines · 1,2 mois de salaire brut',
    statut: 'PROPOSEE' as const,
    motif_revision: null,
    proposee_par: 4,
    validee_par: null,
    validee_le: null,
    created_at: '2026-12-05T09:00:00Z',
  };

  const version = {
    id: 201,
    offre_id: 21,
    numero: 1,
    fiche_version_id: 101,
    intitule: 'Ingénieur Sécurité Cloud',
    missions: 'Durcir l’infrastructure Kubernetes et piloter le SOC.',
    lieu: 'Alger',
    qualifications: 'Bac+5 Cybersécurité, 5 ans d’expérience.',
    conditions: 'CDI, hybride 2j/semaine.',
    pieces_requises: ['cv', 'certificat'] as ('cv' | 'certificat')[],
    motif_modification: null,
    author_id: 4,
    created_at: '2026-12-04T09:00:00Z',
  };

  return {
    id: 21,
    demande_id: 10,
    department_id: 1,
    recruteur_id: 4,
    fiche_version_id: 101,
    statut: 'STRATEGIE_A_VALIDER',
    statut_libelle: 'Stratégie à valider',
    version_courante: 1,
    created_at: '2026-12-04T09:00:00Z',
    current_version: version,
    versions: [version],
    strategie_courante: {
      ...strategie,
      canaux: [...strategie.canaux],
    },
    strategies: [
      {
        ...strategie,
        canaux: [...strategie.canaux],
      },
    ],
    ...overrides,
  };
}

function renderPanel() {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return render(
    <QueryClientProvider client={client}>
      <DrhStrategyReviewPanel />
    </QueryClientProvider>,
  );
}

describe('DrhStrategyReviewPanel', () => {
  afterEach(() => {
    vi.restoreAllMocks();
    resetPanel();
    resetHttpAuthState();
  });

  it('affiche le bloc conditionnel Cabinet spécialisé, exige un motif en révision et valide en OUVERTE_PRESELECTION', async () => {
    let detail = makeOffreDetail();
    const strategyCalls: Array<Record<string, unknown>> = [];

    vi.stubGlobal(
      'fetch',
      vi.fn((input: string | URL, init?: RequestInit) => {
        const url = String(input);
        if (url === '/api/offres/21/strategie/valider' && init?.method === 'POST') {
          const body = parseRequestJson(init);
          strategyCalls.push(body);
          detail = makeOffreDetail({
            statut: 'OUVERTE_PRESELECTION',
            statut_libelle: 'Ouverte · présélection',
            strategie_courante: detail.strategie_courante
              ? {
                  ...detail.strategie_courante,
                  statut: 'VALIDEE',
                  validee_par: 1,
                  validee_le: '2026-12-06T10:30:00Z',
                }
              : null,
          });
          return Promise.resolve(new Response(JSON.stringify(detail), { status: 200 }));
        }
        if (url === '/api/offres/21') {
          return Promise.resolve(new Response(JSON.stringify(detail), { status: 200 }));
        }
        if (url.startsWith('/api/offres')) {
          return Promise.resolve(
            new Response(
              JSON.stringify({
                items: [
                  {
                    id: 21,
                    demande_id: 10,
                    department_id: 1,
                    recruteur_id: 4,
                    fiche_version_id: 101,
                    statut: detail.statut,
                    statut_libelle: detail.statut_libelle,
                    version_courante: 1,
                    intitule_courant: 'Ingénieur Sécurité Cloud',
                    lieu_courant: 'Alger',
                    canaux_courants: ['RESEAUX_PROFESSIONNELS', 'CABINET_SPECIALISE'],
                    strategie_statut: detail.strategie_courante?.statut ?? null,
                    created_at: detail.created_at,
                  },
                ],
                total: 1,
                limit: 50,
                offset: 0,
                counts_by_status: { [detail.statut]: 1 },
              }),
              { status: 200 },
            ),
          );
        }
        return Promise.resolve(new Response(JSON.stringify({}), { status: 404 }));
      }),
    );

    renderPanel();

    // Bloc conditionnel Cabinet spécialisé bien visible
    expect(await screen.findByText('Atlas Executive Search (IT & Cyber)')).toBeInTheDocument();
    expect(
      screen.getByText('Moins de 15 profils seniors disponibles en local.'),
    ).toBeInTheDocument();
    expect(screen.getByText('6 semaines · 1,2 mois de salaire brut')).toBeInTheDocument();

    // Demander révision sans motif -> bloqué
    fireEvent.click(screen.getByRole('radio', { name: /Demander une révision/i }));
    fireEvent.click(screen.getByRole('button', { name: 'Demander la révision au recruteur' }));
    expect(await screen.findByText(/Le motif de révision est obligatoire/i)).toBeInTheDocument();
    expect(strategyCalls).toHaveLength(0);

    // Validation -> passe l'offre en OUVERTE_PRESELECTION
    fireEvent.click(screen.getByRole('radio', { name: /Valider la stratégie/i }));
    fireEvent.click(screen.getByRole('button', { name: 'Valider et ouvrir la présélection' }));

    await waitFor(() => {
      expect(strategyCalls).toHaveLength(1);
    });
    expect(strategyCalls[0]?.decision).toBe('VALIDER');
    expect(
      await screen.findByText(
        /Stratégie validée : l’offre #21 passe au statut « Ouverte · présélection »\./i,
      ),
    ).toBeInTheDocument();
  });
});
