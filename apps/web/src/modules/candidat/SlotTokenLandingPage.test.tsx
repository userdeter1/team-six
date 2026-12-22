import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { resetHttpAuthState } from '@/shared/api/http';

import { SlotTokenLandingPage } from './SlotTokenLandingPage';

function parseRequestJson(init?: RequestInit): Record<string, unknown> {
  if (typeof init?.body !== 'string') return {};
  return JSON.parse(init.body) as Record<string, unknown>;
}

function renderAtRoute(initialUrl: string) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[initialUrl]}>
        <Routes>
          <Route path="/candidat/creneau/:token" element={<SlotTokenLandingPage />} />
          <Route path="/candidat/entretiens/:entretienId" element={<SlotTokenLandingPage />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe('SlotTokenLandingPage', () => {
  afterEach(() => {
    vi.restoreAllMocks();
    resetHttpAuthState();
  });

  it('ouvre directement la carte créneau via /candidat/creneau/:token et confirme le créneau principal sans JWT', async () => {
    const token = 'tok_sarah_secure_0123456789abcdef';
    const postCalls: Array<{ url: string; body: Record<string, unknown> }> = [];

    const entretienFixture = {
      id: 77,
      candidature_id: 101,
      offre_id: 11,
      offre_version_id: 21,
      type: 'technique',
      duree_minutes: 60,
      modalite: 'visio',
      lieu_ou_lien: 'https://visio.doxa.example/room-77',
      debut: '2027-01-15T10:00:00Z',
      fin: '2027-01-15T11:00:00Z',
      statut: 'PROPOSE',
      consignes_candidat: 'Prévoir un partage d’écran.',
      commentaire_candidat: null,
      organise_par: 5,
      created_at: '2027-01-05T10:00:00Z',
      proposed_slots: [
        {
          id: 901,
          entretien_id: 77,
          debut: '2027-01-15T10:00:00Z',
          fin: '2027-01-15T11:00:00Z',
          statut: 'PROPOSE',
          is_primary: true,
        },
        {
          id: 902,
          entretien_id: 77,
          debut: '2027-01-16T14:00:00Z',
          fin: '2027-01-16T15:00:00Z',
          statut: 'PROPOSE',
          is_primary: false,
        },
      ],
      assignments: [],
    };

    vi.stubGlobal(
      'fetch',
      vi.fn((input: string | URL, init?: RequestInit) => {
        const url = String(input);
        if (url === `/api/entretiens/slot-token/${token}`) {
          return Promise.resolve(
            new Response(
              JSON.stringify({
                entretien: entretienFixture,
                offre_titre: 'Marketing Digital',
                candidat_prenom: 'Sarah',
                token_expires_at: '2027-01-20T10:00:00Z',
              }),
              { status: 200 },
            ),
          );
        }
        if (url === '/api/entretiens/77/candidat-reponse' && init?.method === 'POST') {
          postCalls.push({ url, body: parseRequestJson(init) });
          return Promise.resolve(
            new Response(
              JSON.stringify({
                ...entretienFixture,
                statut: 'CONFIRME',
              }),
              { status: 200 },
            ),
          );
        }
        return Promise.resolve(new Response(JSON.stringify({}), { status: 404 }));
      }),
    );

    renderAtRoute(`/candidat/creneau/${token}`);

    expect(
      await screen.findByText(/Bonjour Sarah, confirmez votre entretien/i),
    ).toBeInTheDocument();
    expect(screen.getByRole('link', { name: /Rejoindre la visioconférence/i })).toHaveAttribute(
      'href',
      'https://visio.doxa.example/room-77',
    );

    fireEvent.click(screen.getByLabelText(/Confirmer le créneau principal/i));
    fireEvent.click(screen.getByRole('button', { name: 'Confirmer ce créneau' }));

    await waitFor(() => {
      expect(postCalls).toHaveLength(1);
    });
    expect(postCalls[0]?.body).toEqual({
      action: 'CONFIRMER',
      token,
    });
    expect(await screen.findByText(/Votre entretien est confirmé pour le/i)).toBeInTheDocument();
  });

  it('gère proprement un jeton expiré (SLOT_TOKEN_EXPIRED) ou déjà utilisé (SLOT_TOKEN_ALREADY_USED)', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn((input: string | URL) => {
        const url = String(input);
        if (url.includes('expired')) {
          return Promise.resolve(
            new Response(
              JSON.stringify({
                detail: {
                  error: 'Ce lien de sélection de créneau a expiré.',
                  code: 'SLOT_TOKEN_EXPIRED',
                },
              }),
              { status: 401 },
            ),
          );
        }
        return Promise.resolve(
          new Response(
            JSON.stringify({
              detail: {
                error: 'Ce lien de sélection de créneau a déjà été utilisé.',
                code: 'SLOT_TOKEN_ALREADY_USED',
              },
            }),
            { status: 401 },
          ),
        );
      }),
    );

    const first = renderAtRoute('/candidat/creneau/tok_expired_0123456789');
    expect(await screen.findByText('Ce lien sécurisé a expiré')).toBeInTheDocument();
    first.unmount();

    renderAtRoute('/candidat/entretiens/77?token=tok_used_0123456789abcdef');
    expect(await screen.findByText('Vous avez déjà répondu via ce lien')).toBeInTheDocument();
  });
});
