import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { resetHttpAuthState } from '@/shared/api/http';
import { resetPanel, usePanelState } from '@/shared/panelStore';

import { RecruiterOffersPanel } from './RecruiterOffersPanel';
import type { OffreDetailRead } from './schemas';

function parseRequestJson(init?: RequestInit): Record<string, unknown> {
  if (typeof init?.body !== 'string') return {};
  return JSON.parse(init.body) as Record<string, unknown>;
}

function ChatContextSpy() {
  const { activeOffreId, activeOffreTitle } = usePanelState();
  return (
    <output data-testid="chat-offre-context">
      {activeOffreId !== null ? `${String(activeOffreId)}:${activeOffreTitle ?? ''}` : 'none'}
    </output>
  );
}

function makeOffreDetail(overrides: Partial<OffreDetailRead> = {}): OffreDetailRead {
  const version = {
    id: 301,
    offre_id: 55,
    numero: 1,
    fiche_version_id: 109,
    intitule: 'Analyste Données Commerciales',
    missions: 'Piloter les dashboards Power BI commerciaux.',
    lieu: 'Alger',
    qualifications: 'Bac+5 Data, 3 ans d’expérience.',
    conditions: 'CDI, hybride.',
    pieces_requises: ['cv', 'lettre'] as ('cv' | 'lettre')[],
    motif_modification: null,
    author_id: 4,
    created_at: '2026-12-01T09:00:00Z',
  };
  return {
    id: 55,
    demande_id: 12,
    department_id: 1,
    recruteur_id: 4,
    fiche_version_id: 109,
    statut: 'REVISION_STRATEGIE_DEMANDEE',
    statut_libelle: 'Révision demandée',
    version_courante: 1,
    created_at: '2026-12-01T09:00:00Z',
    current_version: version,
    versions: [version],
    strategie_courante: {
      id: 12,
      offre_id: 55,
      canaux: ['PLATEFORME_EMPLOI'],
      justification: 'Diffusion initiale trop étroite.',
      cabinet_id: null,
      cabinet_nom_ou_type: null,
      motif_penurie: null,
      delai_budget_indicatif: null,
      statut: 'REVISION_STRATEGIE_DEMANDEE',
      motif_revision: 'Ajoutez un cabinet spécialisé pour ce profil pénurique.',
      proposee_par: 4,
      validee_par: null,
      validee_le: null,
      created_at: '2026-12-02T09:00:00Z',
    },
    strategies: [],
    ...overrides,
  };
}

function renderPanel() {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return render(
    <QueryClientProvider client={client}>
      <ChatContextSpy />
      <RecruiterOffersPanel />
    </QueryClientProvider>,
  );
}

describe('RecruiterOffersPanel & OfferAndStrategyDrawer', () => {
  afterEach(() => {
    vi.restoreAllMocks();
    resetPanel();
    resetHttpAuthState();
  });

  it('met à jour le contexte offre_id du chat au clic et valide le bloc conditionnel CABINET_SPECIALISE en Zod', async () => {
    let detail = makeOffreDetail();
    const strategyCalls: Array<Record<string, unknown>> = [];

    vi.stubGlobal(
      'fetch',
      vi.fn((input: string | URL, init?: RequestInit) => {
        const url = String(input);
        if (url.startsWith('/api/cabinets')) {
          return Promise.resolve(
            new Response(
              JSON.stringify({
                items: [
                  {
                    id: 7,
                    nom: 'Atlas Executive Search',
                    wilaya: 'Alger',
                    specialites: ['Data', 'BI'],
                    contact_email: 'contact@atlas.dz',
                    missions_realisees: 12,
                    taux_reussite: 85,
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
        if (url === '/api/offres/55/strategie' && init?.method === 'POST') {
          const body = parseRequestJson(init);
          strategyCalls.push(body);
          detail = makeOffreDetail({
            statut: 'STRATEGIE_A_VALIDER',
            statut_libelle: 'Stratégie à valider',
          });
          return Promise.resolve(new Response(JSON.stringify(detail), { status: 201 }));
        }
        if (url === '/api/offres/55') {
          return Promise.resolve(new Response(JSON.stringify(detail), { status: 200 }));
        }
        if (url.startsWith('/api/offres')) {
          return Promise.resolve(
            new Response(
              JSON.stringify({
                items: [
                  {
                    id: 55,
                    demande_id: 12,
                    department_id: 1,
                    recruteur_id: 4,
                    fiche_version_id: 109,
                    statut: detail.statut,
                    statut_libelle: detail.statut_libelle,
                    version_courante: 1,
                    intitule_courant: 'Analyste Données Commerciales',
                    lieu_courant: 'Alger',
                    canaux_courants: ['PLATEFORME_EMPLOI'],
                    strategie_statut: detail.strategie_courante?.statut ?? null,
                    created_at: detail.created_at,
                  },
                ],
                total: 1,
                limit: 50,
                offset: 0,
                counts_by_status: { REVISION_STRATEGIE_DEMANDEE: 1 },
              }),
              { status: 200 },
            ),
          );
        }
        return Promise.resolve(new Response(JSON.stringify({}), { status: 404 }));
      }),
    );

    renderPanel();

    const offerBtn = await screen.findByRole('button', {
      name: /Analyste Données Commerciales/i,
    });
    fireEvent.click(offerBtn);
    expect(screen.getByTestId('chat-offre-context')).toHaveTextContent(
      '55:Analyste Données Commerciales',
    );

    // Affiche la fiche_version_id source et le motif de révision DRH
    expect(await screen.findByText('Fiche source #109')).toBeInTheDocument();
    expect(
      screen.getByText('Ajoutez un cabinet spécialisé pour ce profil pénurique.'),
    ).toBeInTheDocument();

    // Coche CABINET_SPECIALISE mais soumet sans remplir les champs cabinet -> bloqué par Zod
    fireEvent.click(screen.getByLabelText('Cabinet spécialisé'));
    fireEvent.click(screen.getByRole('button', { name: 'Soumettre la stratégie à la DRH' }));

    expect(
      await screen.findByText(/Sélectionnez un cabinet ou précisez le nom\/type/i),
    ).toBeInTheDocument();
    expect(strategyCalls).toHaveLength(0);

    // Remplit le bloc conditionnel cabinet -> soumission acceptée
    fireEvent.change(screen.getByLabelText(/Nom ou type de cabinet spécialisé/i), {
      target: { value: 'Atlas Executive Search' },
    });
    fireEvent.change(screen.getByLabelText(/Motif de pénurie/i), {
      target: { value: 'Profils Power BI bancaire très rares sur le marché.' },
    });
    fireEvent.change(screen.getByLabelText(/Délai & budget indicatifs/i), {
      target: { value: '5 semaines · 1 mois brut' },
    });
    fireEvent.change(screen.getByLabelText(/Justification globale de la stratégie/i), {
      target: { value: 'Combinaison plateforme + cabinet recommandée par la DRH.' },
    });

    fireEvent.click(screen.getByRole('button', { name: 'Soumettre la stratégie à la DRH' }));

    await waitFor(() => {
      expect(strategyCalls).toHaveLength(1);
    });
    expect(strategyCalls[0]?.canaux).toEqual(['PLATEFORME_EMPLOI', 'CABINET_SPECIALISE']);
    expect(strategyCalls[0]?.cabinet_nom_ou_type).toBe('Atlas Executive Search');
    expect(await screen.findByText(/Stratégie transmise à la DRH/i)).toBeInTheDocument();
  });
});
