import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { AuthProvider } from '@/modules/auth';
import { resetHttpAuthState } from '@/shared/api/http';

import { CandidateGuidedView } from './CandidateGuidedView';
import type { EntretienRead } from './schemas';

function parseRequestJson(init?: RequestInit): Record<string, unknown> {
  if (typeof init?.body !== 'string') return {};
  return JSON.parse(init.body) as Record<string, unknown>;
}

function makeInterview(overrides: Partial<EntretienRead> = {}): EntretienRead {
  return {
    id: 42,
    candidature_id: 101,
    offre_id: 11,
    offre_version_id: 21,
    type: 'manager',
    duree_minutes: 45,
    modalite: 'presentiel',
    lieu_ou_lien: 'Siège de Doxa, Alger',
    debut: '2027-01-12T09:00:00Z',
    fin: '2027-01-12T09:45:00Z',
    statut: 'PROPOSE',
    consignes_candidat: 'Préparez un exemple de campagne digitale que vous avez menée.',
    commentaire_candidat: null,
    organise_par: 5,
    created_at: '2027-01-05T10:00:00Z',
    proposed_slots: [
      {
        id: 501,
        entretien_id: 42,
        debut: '2027-01-12T09:00:00Z',
        fin: '2027-01-12T09:45:00Z',
        statut: 'PROPOSE',
        is_primary: true,
      },
      {
        id: 502,
        entretien_id: 42,
        debut: '2027-01-13T13:00:00Z',
        fin: '2027-01-13T13:45:00Z',
        statut: 'PROPOSE',
        is_primary: false,
      },
      {
        id: 503,
        entretien_id: 42,
        debut: '2027-01-14T10:00:00Z',
        fin: '2027-01-14T10:45:00Z',
        statut: 'PROPOSE',
        is_primary: false,
      },
    ],
    assignments: [],
    ...overrides,
  };
}

function stubCandidateApi(
  interviewRef: { current: EntretienRead },
  responseCalls: Array<Record<string, unknown>>,
) {
  vi.stubGlobal(
    'fetch',
    vi.fn((input: string | URL, init?: RequestInit) => {
      const url = String(input);
      if (url === '/api/auth/refresh') {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              access_token: 'jwt-sarah',
              token_type: 'bearer',
              expires_in: 900,
              user: {
                id: 9,
                email: 'sarah.b@exemple.dz',
                nom: 'Benali',
                prenom: 'Sarah',
                role: 'candidat',
                department_id: null,
                actif: true,
                created_at: '2026-12-01T10:00:00Z',
              },
            }),
            { status: 200 },
          ),
        );
      }
      if (url.startsWith('/api/me/candidatures')) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              items: [
                {
                  id: 101,
                  offre_id: 11,
                  offre_titre: 'Marketing Digital',
                  canal_source: 'plateforme',
                  statut:
                    interviewRef.current.statut === 'REPORT_A_TRAITER'
                      ? 'REPORT_A_TRAITER'
                      : 'ENTRETIEN_PLANIFIE',
                  pieces_manquantes: [],
                  recue_le: '2026-12-01T08:00:00Z',
                  derniere_mise_a_jour: '2027-01-05T10:00:00Z',
                },
                {
                  id: 102,
                  offre_id: 12,
                  offre_titre: 'Communication',
                  canal_source: 'reseau_pro',
                  statut: 'EN_ANALYSE',
                  pieces_manquantes: [],
                  recue_le: '2026-12-03T08:00:00Z',
                  derniere_mise_a_jour: '2026-12-04T09:00:00Z',
                },
              ],
              total: 2,
              page: 1,
              page_size: 50,
              total_pages: 1,
            }),
            { status: 200 },
          ),
        );
      }
      if (url === '/api/entretiens/42/candidat-reponse' && init?.method === 'POST') {
        const body = parseRequestJson(init);
        responseCalls.push(body);
        if (body.action === 'AUCUNE_PLAGE') {
          interviewRef.current = makeInterview({
            statut: 'REPORT_A_TRAITER',
            proposed_slots: interviewRef.current.proposed_slots.map((slot) => ({
              ...slot,
              statut: 'REFUSE',
            })),
          });
        } else if (body.action === 'CHOISIR_PLAGE') {
          const chosen = interviewRef.current.proposed_slots.find(
            (slot) => slot.id === body.proposed_slot_id,
          );
          interviewRef.current = makeInterview({
            statut: 'CONFIRME',
            debut: chosen?.debut ?? interviewRef.current.debut,
            fin: chosen?.fin ?? interviewRef.current.fin,
            proposed_slots: interviewRef.current.proposed_slots.map((slot) => ({
              ...slot,
              statut: slot.id === body.proposed_slot_id ? 'ACCEPTE' : 'REFUSE',
            })),
          });
        } else {
          interviewRef.current = makeInterview({ statut: 'CONFIRME' });
        }
        return Promise.resolve(new Response(JSON.stringify(interviewRef.current), { status: 200 }));
      }
      if (url.startsWith('/api/entretiens')) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              items: [interviewRef.current],
              total: 1,
              limit: 50,
              offset: 0,
            }),
            { status: 200 },
          ),
        );
      }
      if (url.startsWith('/api/notifications/me')) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              items: [
                {
                  id: 301,
                  user_id: 9,
                  candidat_id: 90,
                  recipient_email: 'sarah.b@exemple.dz',
                  canal: 'email',
                  event_type: 'entretien.convocation',
                  subject: 'Convocation entretien — Marketing Digital',
                  body_html: '<p>Bonjour Sarah</p>',
                  body_text: 'Bonjour Sarah, votre entretien Marketing Digital est prêt.',
                  status: 'SENT',
                  idempotency_key: 'conv-42',
                  sent_at: '2027-01-05T10:01:00Z',
                  created_at: '2027-01-05T10:01:00Z',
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
}

function renderView() {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return render(
    <QueryClientProvider client={client}>
      <AuthProvider>
        <MemoryRouter initialEntries={['/candidat']}>
          <CandidateGuidedView />
        </MemoryRouter>
      </AuthProvider>
    </QueryClientProvider>,
  );
}

describe('CandidateGuidedView', () => {
  afterEach(() => {
    vi.restoreAllMocks();
    resetHttpAuthState();
  });

  it('affiche les candidatures indépendantes sans LLM ni saisie de date libre et permet CHOISIR_PLAGE Option B', async () => {
    const interviewRef = { current: makeInterview() };
    const responseCalls: Array<Record<string, unknown>> = [];
    stubCandidateApi(interviewRef, responseCalls);

    const { container } = renderView();

    expect(
      await screen.findByRole('article', { name: 'Candidature Marketing Digital' }),
    ).toBeInTheDocument();
    expect(screen.getByRole('article', { name: 'Candidature Communication' })).toBeInTheDocument();
    expect(screen.getByText('En cours d’examen')).toBeInTheDocument();
    expect(
      screen.getByText('Préparez un exemple de campagne digitale que vous avez menée.'),
    ).toBeInTheDocument();

    // Zéro champ date/heure libre (Option B stricte) et zéro chat LLM
    expect(container.querySelector('input[type="date"]')).toBeNull();
    expect(container.querySelector('input[type="time"]')).toBeNull();
    expect(container.querySelector('input[type="datetime-local"]')).toBeNull();
    expect(screen.queryByLabelText(/assistant/i)).not.toBeInTheDocument();

    // Choix d'une autre plage proposée (#503)
    fireEvent.click(screen.getByLabelText(/Choisir une autre plage proposée/i));
    const altSlotsGroup = screen.getByRole('radiogroup', { name: 'Autres plages proposées' });
    const slotRadios = within(altSlotsGroup).getAllByRole('radio');
    expect(slotRadios).toHaveLength(2);
    const secondSlot = slotRadios[1];
    expect(secondSlot).toBeDefined();
    if (secondSlot) {
      fireEvent.click(secondSlot);
    }

    fireEvent.click(screen.getByRole('button', { name: 'Valider cette plage' }));

    await waitFor(() => {
      expect(responseCalls).toHaveLength(1);
    });
    expect(responseCalls[0]).toEqual({
      action: 'CHOISIR_PLAGE',
      proposed_slot_id: 503,
    });
    expect(
      await screen.findByText(/Un e-mail récapitulatif vient de vous être envoyé/i),
    ).toBeInTheDocument();

    // Ouverture de l'historique des e-mails reçus
    fireEvent.click(
      screen.getByRole('button', { name: /Convocation entretien — Marketing Digital/i }),
    );
    expect(
      await screen.findByText('Bonjour Sarah, votre entretien Marketing Digital est prêt.'),
    ).toBeInTheDocument();
  });

  it('permet de signaler « Aucune plage ne convient » et passe en REPORT_A_TRAITER', async () => {
    const interviewRef = { current: makeInterview() };
    const responseCalls: Array<Record<string, unknown>> = [];
    stubCandidateApi(interviewRef, responseCalls);

    renderView();
    await screen.findByRole('article', { name: 'Candidature Marketing Digital' });

    fireEvent.click(screen.getByLabelText(/Aucune plage ne convient/i));
    fireEvent.change(screen.getByLabelText(/Message complémentaire/i), {
      target: { value: 'Disponible uniquement le matin.' },
    });
    fireEvent.click(screen.getByRole('button', { name: 'Signaler qu’aucune plage ne convient' }));

    await waitFor(() => {
      expect(responseCalls).toHaveLength(1);
    });
    expect(responseCalls[0]).toEqual({
      action: 'AUCUNE_PLAGE',
      commentaire: 'Disponible uniquement le matin.',
    });
    expect(await screen.findByText('Demande de report enregistrée')).toBeInTheDocument();
    expect(
      screen.getByText(/Notre évaluateur interne a été immédiatement alerté/i),
    ).toBeInTheDocument();
  });
});
