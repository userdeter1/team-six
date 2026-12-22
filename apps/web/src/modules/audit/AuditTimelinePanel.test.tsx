import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { resetHttpAuthState } from '@/shared/api/http';

import { AuditTimelinePanel } from './AuditTimelinePanel';
import type { AuditLogRead } from './schemas';

const HISTORICAL_AUDIT_ITEMS: AuditLogRead[] = [
  {
    id: 1,
    demande_id: 4,
    offre_id: 99,
    entity_type: 'demande',
    entity_id: 4,
    action: 'demande.validated',
    actor_id: 1,
    actor_role: 'drh',
    old_status: 'EN_EXAMEN_DRH',
    new_status: 'OFFRE_EN_PREPARATION',
    decision_mode: null,
    motif: 'Besoin validé au plan annuel.',
    fiche_version_id: 41,
    via_ia: false,
    metadata_json: {},
    created_at: '2026-06-02T09:00:00Z',
  },
  {
    id: 2,
    demande_id: 4,
    offre_id: 99,
    entity_type: 'document',
    entity_id: 805,
    action: 'document.access_denied',
    actor_id: 7,
    actor_role: 'evaluateur',
    old_status: null,
    new_status: null,
    decision_mode: null,
    motif: 'Candidature hors périmètre d’affectation.',
    fiche_version_id: null,
    via_ia: false,
    metadata_json: { status_code: 403 },
    created_at: '2026-06-15T14:22:00Z',
  },
  {
    id: 3,
    demande_id: 4,
    offre_id: 99,
    entity_type: 'decision',
    entity_id: 12,
    action: 'decision.closed',
    actor_id: 1,
    actor_role: 'drh',
    old_status: 'DESACCORD_A_ARBITRER',
    new_status: 'CLOTUREE_RETENUE',
    decision_mode: 'DRH_UNILATERAL_OVERRIDE',
    motif: 'Arbitrage DRH documenté après synthèse.',
    fiche_version_id: 41,
    via_ia: true,
    metadata_json: {},
    created_at: '2026-06-28T16:40:00Z',
  },
];

function renderPanel() {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(
    <QueryClientProvider client={client}>
      <AuditTimelinePanel />
    </QueryClientProvider>,
  );
}

describe('AuditTimelinePanel', () => {
  afterEach(() => {
    vi.restoreAllMocks();
    resetHttpAuthState();
  });

  it('reconstitue en un clic la timeline d’un dossier historique clôturé et filtre par origine IA / rôle', async () => {
    const requestedUrls: string[] = [];

    vi.stubGlobal(
      'fetch',
      vi.fn((input: string | URL) => {
        const url = String(input);
        requestedUrls.push(url);

        if (url.startsWith('/api/offres')) {
          return Promise.resolve(
            new Response(
              JSON.stringify({
                items: [
                  {
                    id: 99,
                    demande_id: 4,
                    department_id: 1,
                    recruteur_id: 4,
                    fiche_version_id: 41,
                    statut: 'CLOTUREE_RETENUE',
                    statut_libelle: 'Clôturée · retenue',
                    version_courante: 1,
                    intitule_courant: 'Architecte Data (Campagne 6 mois)',
                    lieu_courant: 'Alger',
                    canaux_courants: ['DIFFUSION_INTERNE'],
                    strategie_statut: 'VALIDEE',
                    created_at: '2026-06-01T08:00:00Z',
                  },
                ],
                total: 1,
                limit: 100,
                offset: 0,
                counts_by_status: { CLOTUREE_RETENUE: 1 },
              }),
              { status: 200 },
            ),
          );
        }

        if (url.startsWith('/api/audit/timeline')) {
          const parsed = new URL(url, 'http://localhost');
          const viaIa = parsed.searchParams.get('via_ia');
          const filtered =
            viaIa === 'true'
              ? HISTORICAL_AUDIT_ITEMS.filter((item) => item.via_ia)
              : HISTORICAL_AUDIT_ITEMS;

          return Promise.resolve(
            new Response(
              JSON.stringify({
                items: filtered,
                total: filtered.length,
                limit: 25,
                offset: 0,
                order: parsed.searchParams.get('order') === 'asc' ? 'asc' : 'desc',
              }),
              { status: 200 },
            ),
          );
        }

        return Promise.resolve(new Response(JSON.stringify({}), { status: 404 }));
      }),
    );

    renderPanel();

    // Un clic sur la campagne historique clôturée déclenche offre_id=99&order=asc
    const quickBtn = await screen.findByRole('button', {
      name: /#99 · Architecte Data \(Campagne 6 mois\)/i,
    });
    fireEvent.click(quickBtn);

    await waitFor(() => {
      expect(
        requestedUrls.some(
          (url) =>
            url.includes('/api/audit/timeline') &&
            url.includes('offre_id=99') &&
            url.includes('order=asc'),
        ),
      ).toBe(true);
    });

    // Vérifie le rendu immuable : 403 access_denied + arbitrage unilatéral DRH + Assistant IA
    const timeline = await screen.findByRole('list', { name: 'Timeline chronologique d’audit' });
    expect(within(timeline).getByText('Accès document refusé (403)')).toBeInTheDocument();
    expect(within(timeline).getByText('Arbitrage unilatéral DRH')).toBeInTheDocument();
    expect(
      within(timeline).getByText('Arbitrage DRH documenté après synthèse.'),
    ).toBeInTheDocument();

    // Filtrage via_ia=true
    fireEvent.change(screen.getByLabelText('Origine'), { target: { value: 'true' } });

    await waitFor(() => {
      expect(requestedUrls.some((url) => url.includes('via_ia=true'))).toBe(true);
    });
    const filteredTimeline = await screen.findByRole('list', {
      name: 'Timeline chronologique d’audit',
    });
    expect(
      within(filteredTimeline).queryByText('Accès document refusé (403)'),
    ).not.toBeInTheDocument();
    expect(within(filteredTimeline).getByText('Décision finale clôturée')).toBeInTheDocument();
  });
});
