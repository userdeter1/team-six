import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { resetHttpAuthState } from '@/shared/api/http';
import { resetPanel, usePanelState } from '@/shared/panelStore';

import { CandidaturesPanel } from './CandidaturesPanel';
import { SynthesisPanel } from './SynthesisPanel';

function parseRequestJson(init?: RequestInit): Record<string, unknown> {
  if (typeof init?.body !== 'string') return {};
  return JSON.parse(init.body) as Record<string, unknown>;
}

function ActivePanelSpy() {
  const { activePanel } = usePanelState();
  return <output data-testid="active-panel-kind">{activePanel?.kind ?? 'none'}</output>;
}

function renderWithQuery(ui: React.ReactElement) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return render(
    <QueryClientProvider client={client}>
      <ActivePanelSpy />
      {ui}
    </QueryClientProvider>,
  );
}

describe('CandidaturesPanel & SynthesisPanel (FE-06)', () => {
  afterEach(() => {
    vi.restoreAllMocks();
    resetPanel();
    resetHttpAuthState();
  });

  it('filtre par canal/statut, trie par scores séparés, ouvre DocumentViewerDrawer et impose le motif sur RejectReasonModal', async () => {
    const requestedUrls: string[] = [];
    const transitionCalls: Array<Record<string, unknown>> = [];

    vi.stubGlobal(
      'fetch',
      vi.fn((input: string | URL, init?: RequestInit) => {
        const url = String(input);
        requestedUrls.push(url);

        if (url.startsWith('/api/offres/55/candidatures')) {
          return Promise.resolve(
            new Response(
              JSON.stringify({
                items: [
                  {
                    id: 801,
                    offre_id: 55,
                    candidat: {
                      id: 11,
                      email: 'rania.h@exemple.dz',
                      nom: 'Haddad',
                      prenom: 'Rania',
                      telephone: null,
                    },
                    canal_source: 'plateforme',
                    statut: 'EN_ANALYSE',
                    pieces_manquantes: [],
                    score_indispensables: 95,
                    score_formables: 80,
                    score_total: 91,
                    recue_le: '2026-12-03T10:00:00Z',
                  },
                ],
                total: 42,
                page: 1,
                page_size: 20,
                total_pages: 3,
                counts_by_statut: { EN_ANALYSE: 20, PRESELECTIONNEE: 12 },
              }),
              { status: 200 },
            ),
          );
        }
        if (url.startsWith('/api/motifs')) {
          return Promise.resolve(
            new Response(
              JSON.stringify([
                {
                  id: 3,
                  code: 'COMP_MANQUANTE',
                  libelle: 'Compétence indispensable absente',
                  applicable_a: 'ECART',
                },
              ]),
              { status: 200 },
            ),
          );
        }
        if (url === '/api/candidatures/801/transition' && init?.method === 'POST') {
          const body = parseRequestJson(init);
          transitionCalls.push(body);
          return Promise.resolve(
            new Response(
              JSON.stringify({
                id: 900,
                candidature_id: 801,
                de: 'EN_ANALYSE',
                vers: typeof body.vers === 'string' ? body.vers : 'ECARTEE',
                motif_id: body.motif_id ?? null,
                commentaire: body.commentaire ?? null,
                actor_id: 4,
                via_ia: false,
                created_at: '2026-12-04T10:00:00Z',
              }),
              { status: 201 },
            ),
          );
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
                    statut: 'OUVERTE_PRESELECTION',
                    statut_libelle: 'Ouverte · présélection',
                    version_courante: 1,
                    intitule_courant: 'Analyste Données Commerciales',
                    lieu_courant: 'Alger',
                    canaux_courants: ['PLATEFORME_EMPLOI'],
                    strategie_statut: 'VALIDEE',
                    created_at: '2026-12-01T09:00:00Z',
                  },
                ],
                total: 1,
                limit: 100,
                offset: 0,
                counts_by_status: { OUVERTE_PRESELECTION: 1 },
              }),
              { status: 200 },
            ),
          );
        }
        return Promise.resolve(new Response(JSON.stringify({}), { status: 404 }));
      }),
    );

    renderWithQuery(<CandidaturesPanel initialOffreId={55} />);

    // Scores séparés Indispensables (95 %), Formables (80 %), Total (91 %)
    const detailSection = await screen.findByRole('region', { name: /Actions pour Rania Haddad/i });
    expect(within(detailSection).getByText('95 %')).toBeInTheDocument();
    expect(within(detailSection).getByText('80 %')).toBeInTheDocument();
    expect(within(detailSection).getByText('91 %')).toBeInTheDocument();

    // Filtre canal_source + tri par score_indispensables + pagination
    fireEvent.change(screen.getByLabelText('Canal'), { target: { value: 'plateforme' } });
    fireEvent.click(screen.getByRole('button', { name: /Indisp\./i }));
    fireEvent.click(screen.getByRole('button', { name: 'Suivant' }));

    await waitFor(() => {
      expect(requestedUrls.some((url) => url.includes('canal_source=plateforme'))).toBe(true);
      expect(requestedUrls.some((url) => url.includes('sort_by=score_indispensables'))).toBe(true);
      expect(requestedUrls.some((url) => url.includes('page=2'))).toBe(true);
    });

    // Ouvre DocumentViewerDrawer via "Voir CV"
    fireEvent.click(within(detailSection).getByRole('button', { name: 'Voir CV' }));
    expect(screen.getByTestId('active-panel-kind')).toHaveTextContent('document-viewer');

    // Modale RejectReasonModal : bloque sans motif, puis valide avec motif
    fireEvent.click(within(detailSection).getByRole('button', { name: 'Écarter' }));
    const dialog = await screen.findByRole('dialog', { name: /Écarter Rania Haddad/i });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Confirmer l’écart' }));
    expect(
      await within(dialog).findByText(/Sélectionnez un motif de référence ou saisissez un motif/i),
    ).toBeInTheDocument();
    expect(transitionCalls).toHaveLength(0);

    fireEvent.change(within(dialog).getByLabelText(/Motif explicite/i), {
      target: { value: 'Expérience Power BI insuffisante sur projets réels.' },
    });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Confirmer l’écart' }));

    await waitFor(() => {
      expect(transitionCalls).toHaveLength(1);
    });
    expect(transitionCalls[0]?.vers).toBe('ECARTEE');
    expect(transitionCalls[0]?.motif_explicite).toBe(
      'Expérience Power BI insuffisante sur projets réels.',
    );
  });

  it('signale les grilles manquantes et l’alerte v1/v2 dans SynthesisPanel puis transmet quand prêt', async () => {
    let pret = false;
    let transmitCalls = 0;

    vi.stubGlobal(
      'fetch',
      vi.fn((input: string | URL, init?: RequestInit) => {
        const url = String(input);
        if (url === '/api/offres/55/synthese/transmettre' && init?.method === 'POST') {
          transmitCalls += 1;
          return Promise.resolve(
            new Response(
              JSON.stringify({
                synthese_id: 19,
                decision_id: 88,
                offre_id: 55,
                offre_statut: 'EN_DECISION_FINALE',
                decision_statut: 'EN_DECISION_FINALE',
                version_mismatch_detected: true,
                versions_comparees: [1, 2],
                transmise_le: '2026-12-10T12:00:00Z',
              }),
              { status: 201 },
            ),
          );
        }
        if (url === '/api/offres/55/synthese') {
          return Promise.resolve(
            new Response(
              JSON.stringify({
                offre_id: 55,
                offre_titre: 'Superviseur Logistique',
                nb_postes: 1,
                offre_statut: 'EN_SYNTHESE',
                synthese_id: null,
                transmise_le: null,
                preparee_par: null,
                version_mismatch_detected: true,
                versions_comparees: [1, 2],
                version_mismatch_details: [],
                nb_evaluations_soumises: pret ? 2 : 1,
                entretiens_realises_total: 2,
                entretiens_sans_grille_ids: pret ? [] : [402],
                pret_pour_transmission: pret,
                criteres: [],
                candidats: [
                  {
                    candidature_id: 801,
                    candidat_nom: 'Amel R.',
                    grille_version_ids: [1],
                    nb_evaluations: 1,
                    moyenne_globale: 4.4,
                    moyenne_ponderee: 4.5,
                    recommandations: { RETENIR: 1 },
                    criteres: [
                      {
                        critere_id: 1,
                        critere_libelle: 'Planification',
                        categorie: 'INDISPENSABLE',
                        poids: 60,
                        moyenne: 4.5,
                        note_min: 4,
                        note_max: 5,
                        ecart: 1,
                      },
                    ],
                  },
                ],
              }),
              { status: 200 },
            ),
          );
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
                    statut: 'EN_SYNTHESE',
                    statut_libelle: 'En synthèse',
                    version_courante: 2,
                    intitule_courant: 'Superviseur Logistique',
                    lieu_courant: 'Alger',
                    canaux_courants: ['DIFFUSION_INTERNE'],
                    strategie_statut: 'VALIDEE',
                    created_at: '2026-12-01T09:00:00Z',
                  },
                ],
                total: 1,
                limit: 100,
                offset: 0,
                counts_by_status: { EN_SYNTHESE: 1 },
              }),
              { status: 200 },
            ),
          );
        }
        return Promise.resolve(new Response(JSON.stringify({}), { status: 404 }));
      }),
    );

    const first = renderWithQuery(<SynthesisPanel initialOffreId={55} />);
    expect(
      await screen.findByText(/Transmission bloquée : 1 grille d’évaluation manquante/i),
    ).toBeInTheDocument();
    expect(screen.getByText(/Alerte divergence versioning \(v1 vs v2\)/i)).toBeInTheDocument();
    expect(
      screen.getByRole('button', { name: 'Transmettre à la DRH et au Manager' }),
    ).toBeDisabled();
    first.unmount();

    // Lorsque toutes les grilles sont soumises -> transmission active
    pret = true;
    renderWithQuery(<SynthesisPanel initialOffreId={55} />);
    const transmitBtn = await screen.findByRole('button', {
      name: 'Transmettre à la DRH et au Manager',
    });
    expect(transmitBtn).not.toBeDisabled();
    fireEvent.click(transmitBtn);

    await waitFor(() => {
      expect(transmitCalls).toBe(1);
    });
    expect(
      await screen.findByText(/Synthèse #19 transmise à la DRH et au Manager/i),
    ).toBeInTheDocument();
  });
});
