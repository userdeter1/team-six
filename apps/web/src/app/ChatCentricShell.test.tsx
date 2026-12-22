import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { act, fireEvent, render, screen, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { AuthProvider, type UserRole } from '@/modules/auth';
import { resetHttpAuthState } from '@/shared/api/http';
import { openPanel, resetPanel } from '@/shared/panelStore';

import { ChatCentricShell } from './ChatCentricShell';

function mockSessionForRole(role: UserRole, prenom = 'Samira') {
  vi.stubGlobal(
    'fetch',
    vi.fn((url: string) => {
      if (url === '/api/auth/refresh') {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              access_token: `jwt-${role}`,
              token_type: 'bearer',
              expires_in: 900,
              user: {
                id: 1,
                email: `${prenom.toLowerCase()}@doxa.dz`,
                nom: 'Test',
                prenom,
                role,
                department_id: 1,
                actif: true,
                created_at: '2026-12-01T10:00:00Z',
              },
            }),
            { status: 200 },
          ),
        );
      }
      if (url === '/api/assistant/chat') {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              conversation_id: 101,
              run_id: 'run-shell-test-1',
              assistant: 'A1',
              status: 'OK',
              message: 'Je peux vous accompagner sur votre demande Data Analyst.',
              ui_blocks: [],
              open_panel: {
                panel_id: 'demande_form',
                params: {},
                title: 'Nouvelle demande',
              },
              run_log: [],
            }),
            { status: 200 },
          ),
        );
      }
      return Promise.resolve(
        new Response(JSON.stringify({ status: 'ok', database: 'ok' }), { status: 200 }),
      );
    }),
  );
}

async function renderShell(role: UserRole, prenom = 'Samira') {
  mockSessionForRole(role, prenom);
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });

  const result = render(
    <QueryClientProvider client={client}>
      <AuthProvider>
        <MemoryRouter>
          <ChatCentricShell />
        </MemoryRouter>
      </AuthProvider>
    </QueryClientProvider>,
  );

  await screen.findByRole('complementary', { name: 'Navigation principale' });
  return result;
}

describe('ChatCentricShell', () => {
  afterEach(() => {
    resetPanel();
    resetHttpAuthState();
  });

  it('filtre la barre latérale selon le rôle RBAC (manager)', async () => {
    await renderShell('manager', 'Nassim');
    const sidebar = screen.getByRole('complementary', { name: 'Navigation principale' });

    expect(within(sidebar).getByRole('button', { name: 'Suivi des demandes' })).toBeInTheDocument();
    expect(within(sidebar).getByRole('button', { name: 'Mes demandes' })).toBeInTheDocument();
    expect(within(sidebar).getByRole('button', { name: 'Nouvelle demande' })).toBeInTheDocument();
    expect(within(sidebar).getByRole('button', { name: 'Décisions' })).toBeInTheDocument();
    expect(
      within(sidebar).queryByRole('button', { name: 'Journal d’audit' }),
    ).not.toBeInTheDocument();
    expect(within(sidebar).queryByRole('button', { name: 'Candidatures' })).not.toBeInTheDocument();
  });

  it('filtre la barre latérale selon le rôle RBAC (drh, recruteur, évaluateurs)', async () => {
    const r1 = await renderShell('drh', 'Samira');
    let sidebar = screen.getByRole('complementary', { name: 'Navigation principale' });
    expect(within(sidebar).getByRole('button', { name: 'Suivi des demandes' })).toBeInTheDocument();
    expect(
      within(sidebar).getByRole('button', { name: 'Demandes à examiner' }),
    ).toBeInTheDocument();
    expect(within(sidebar).getByRole('button', { name: 'Stratégies' })).toBeInTheDocument();
    expect(within(sidebar).getByRole('button', { name: 'Décisions' })).toBeInTheDocument();
    expect(within(sidebar).getByRole('button', { name: 'Journal d’audit' })).toBeInTheDocument();
    expect(
      within(sidebar).getByRole('button', { name: 'Comptes & Organisation' }),
    ).toBeInTheDocument();
    r1.unmount();

    const r2 = await renderShell('recruteur', 'Inès');
    sidebar = screen.getByRole('complementary', { name: 'Navigation principale' });
    expect(within(sidebar).getByRole('button', { name: 'Suivi des demandes' })).toBeInTheDocument();
    expect(within(sidebar).getByRole('button', { name: 'Mes offres' })).toBeInTheDocument();
    expect(within(sidebar).getByRole('button', { name: 'Candidatures' })).toBeInTheDocument();
    expect(within(sidebar).getByRole('button', { name: 'Synthèse' })).toBeInTheDocument();
    r2.unmount();

    const r3 = await renderShell('evaluateur_interne', 'Karim');
    sidebar = screen.getByRole('complementary', { name: 'Navigation principale' });
    expect(within(sidebar).getByRole('button', { name: 'Suivi des demandes' })).toBeInTheDocument();
    expect(within(sidebar).getByRole('button', { name: 'Planning' })).toBeInTheDocument();
    expect(within(sidebar).getByRole('button', { name: 'Affectations' })).toBeInTheDocument();
    r3.unmount();

    await renderShell('evaluateur', 'Mehdi');
    sidebar = screen.getByRole('complementary', { name: 'Navigation principale' });
    expect(within(sidebar).getByRole('button', { name: 'Suivi des demandes' })).toBeInTheDocument();
    expect(within(sidebar).getByRole('button', { name: 'Mes entretiens' })).toBeInTheDocument();
    expect(within(sidebar).getByRole('button', { name: 'Disponibilités' })).toBeInTheDocument();
  });

  it('ouvre et ferme le panneau latéral droit depuis la sidebar, Échap et programmatiquement', async () => {
    await renderShell('recruteur', 'Inès');
    const sidebar = screen.getByRole('complementary', { name: 'Navigation principale' });

    fireEvent.click(within(sidebar).getByRole('button', { name: 'Candidatures' }));
    expect(screen.getByRole('complementary', { name: 'Candidatures' })).toBeInTheDocument();

    fireEvent.keyDown(document, { key: 'Escape' });
    expect(screen.queryByRole('complementary', { name: 'Candidatures' })).not.toBeInTheDocument();

    // Ouverture programmatique simulant un clic sur une carte `JsonUiRenderer`.
    act(() => {
      openPanel({
        id: 'dossier-42',
        kind: 'candidat-dossier',
        title: 'Dossier Amina Boudiaf',
        payload: { statut: 'PRECISION_DEMANDEE' },
      });
    });
    const panel = screen.getByRole('complementary', { name: 'Dossier Amina Boudiaf' });
    expect(within(panel).getByText('À préciser')).toBeInTheDocument();

    fireEvent.click(within(panel).getByRole('button', { name: 'Fermer le panneau' }));
    expect(
      screen.queryByRole('complementary', { name: 'Dossier Amina Boudiaf' }),
    ).not.toBeInTheDocument();
  });

  it('ajoute un fil au chat et permet de revenir à une nouvelle conversation', async () => {
    await renderShell('manager', 'Nassim');
    const textarea = screen.getByLabelText('Message à l’assistant Doxa');

    fireEvent.change(textarea, { target: { value: 'Créer une demande Data Analyst' } });
    fireEvent.keyDown(textarea, { key: 'Enter' });

    expect(screen.getByRole('log')).toHaveTextContent('Créer une demande Data Analyst');
    // Le formulaire interactif de demande s'affiche directement inline dans le chat (Intelligent UI)
    expect(
      await screen.findByRole('region', {
        name: /Interface interactive : Nouvelle demande/i,
      }),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole('button', { name: /Ajuster et soumettre dans le tiroir Demande/i }),
    ).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Nouvelle conversation' }));
    expect(screen.getByRole('heading', { name: 'Bonjour, Nassim' })).toBeInTheDocument();
  });
});
