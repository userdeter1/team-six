import { useState } from 'react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import type { User } from '@/modules/auth';
import { resetHttpAuthState } from '@/shared/api/http';
import { resetPanel, setActiveOffreContext } from '@/shared/panelStore';
import { BriefcaseIcon } from '@/shared/ui/Icons';

import { type ChatConversationThread, ChatWorkspace } from './ChatWorkspace';

const RECRUITER_USER: User = {
  id: 3,
  email: 'ines@doxa.dz',
  nom: 'Benali',
  prenom: 'Inès',
  role: 'recruteur',
  department_id: 1,
  actif: true,
  created_at: '2026-12-01T08:00:00Z',
};

function WorkspaceHarness() {
  const [threads, setThreads] = useState<ChatConversationThread[]>([]);
  const [activeId, setActiveId] = useState<string | null>(null);
  const activeThread = threads.find((t) => t.id === activeId) ?? null;

  return (
    <ChatWorkspace
      user={RECRUITER_USER}
      tagline="Pilotez vos offres et votre assistant RAG."
      composerPlaceholder="Interrogez vos CV…"
      panels={[
        {
          id: 'recruteur-offres',
          kind: 'recruteur-offres',
          label: 'Mes offres',
          subtitle: 'Pipelines actifs',
          icon: BriefcaseIcon,
        },
      ]}
      samplePrompts={['Quels candidats maîtrisent Power BI en contexte bancaire ?']}
      activeThread={activeThread}
      onCreateThread={(thread) => {
        setThreads((prev) => [thread, ...prev]);
        setActiveId(thread.id);
      }}
      onUpdateThread={(threadId, updater) => {
        setThreads((prev) => prev.map((t) => (t.id === threadId ? updater(t) : t)));
      }}
    />
  );
}

describe('ChatWorkspace (FE-08)', () => {
  afterEach(() => {
    resetPanel();
    resetHttpAuthState();
    vi.restoreAllMocks();
  });

  it('envoie le contexte offre_id au chat, affiche la réponse structurée et enregistre le feedback 👍/👎', async () => {
    setActiveOffreContext(14, 'Data Analyst BI');
    const capturedRequests: { url: string; body: unknown }[] = [];

    vi.stubGlobal(
      'fetch',
      vi.fn((url: string, init?: RequestInit) => {
        const body: unknown = typeof init?.body === 'string' ? JSON.parse(init.body) : null;
        capturedRequests.push({ url, body });

        if (url === '/api/assistant/chat') {
          return Promise.resolve(
            new Response(
              JSON.stringify({
                conversation_id: 55,
                run_id: 'run-chat-55',
                assistant: 'A4',
                status: 'OK',
                message: '1 candidat correspond aux critères Power BI banque.',
                ui_blocks: [
                  {
                    type: 'run_log_drawer',
                    props: {
                      run_id: 'run-chat-55',
                      assistant: 'A4',
                      total_duration_ms: 210,
                      total_tokens_in: 300,
                      total_tokens_out: 90,
                      steps: [],
                    },
                  },
                ],
                open_panel: null,
                run_log: [],
              }),
              { status: 200 },
            ),
          );
        }

        if (url === '/api/assistant/feedback') {
          return Promise.resolve(
            new Response(
              JSON.stringify({
                id: 9,
                conversation_id: 55,
                message_id: null,
                run_id: 'run-chat-55',
                rating: -1,
                correction: 'Manque un extrait de page 2',
                created_at: '2026-12-21T22:00:00Z',
              }),
              { status: 201 },
            ),
          );
        }

        return Promise.resolve(new Response(JSON.stringify({}), { status: 200 }));
      }),
    );

    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={client}>
        <WorkspaceHarness />
      </QueryClientProvider>,
    );

    expect(screen.getByText(/Contexte actif :/i)).toBeInTheDocument();
    expect(screen.getByText(/Offre #14/i)).toBeInTheDocument();

    fireEvent.click(
      screen.getByRole('button', {
        name: 'Quels candidats maîtrisent Power BI en contexte bancaire ?',
      }),
    );

    expect(
      await screen.findByText(/1 candidat correspond aux critères Power BI banque/i),
    ).toBeInTheDocument();
    // La trace technique d'exécution ne doit jamais être exposée dans le fil de chat
    expect(screen.queryByRole('button', { name: /Étapes exécutées/i })).not.toBeInTheDocument();

    expect(capturedRequests[0]?.url).toBe('/api/assistant/chat');
    expect(capturedRequests[0]?.body).toMatchObject({
      offre_id: 14,
      message: 'Quels candidats maîtrisent Power BI en contexte bancaire ?',
    });
    // Les raccourcis de fenêtres de la sidebar ne doivent pas être dupliqués dans l'accueil du chat
    expect(screen.queryByRole('button', { name: /Mes offres/i })).not.toBeInTheDocument();

    // Test feedback négatif avec correction
    fireEvent.click(screen.getByRole('button', { name: 'Réponse à améliorer' }));
    const noteInput = screen.getByLabelText('Précision ou correction souhaitée');
    fireEvent.change(noteInput, { target: { value: 'Manque un extrait de page 2' } });
    fireEvent.click(screen.getByRole('button', { name: 'Envoyer le retour' }));

    await waitFor(() => {
      expect(screen.getByText(/Retour enregistré dans ia_feedback/i)).toBeInTheDocument();
    });
    expect(capturedRequests[1]).toEqual({
      url: '/api/assistant/feedback',
      body: {
        conversation_id: 55,
        run_id: 'run-chat-55',
        rating: -1,
        correction: 'Manque un extrait de page 2',
      },
    });
  });

  it('affiche un bandeau d’erreur réseau avec bouton Réessayer fonctionnel', async () => {
    let attempt = 0;
    vi.stubGlobal(
      'fetch',
      vi.fn(() => {
        attempt += 1;
        if (attempt === 1) {
          return Promise.reject(new Error('Network down'));
        }
        return Promise.resolve(
          new Response(
            JSON.stringify({
              conversation_id: 77,
              run_id: 'run-retry-77',
              assistant: 'A0',
              status: 'OK',
              message: 'Connexion rétablie avec succès.',
              ui_blocks: [],
              open_panel: null,
              run_log: [],
            }),
            { status: 200 },
          ),
        );
      }),
    );

    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={client}>
        <WorkspaceHarness />
      </QueryClientProvider>,
    );

    const input = screen.getByLabelText('Message à l’assistant Doxa');
    fireEvent.change(input, { target: { value: 'Bonjour Doxa' } });
    fireEvent.keyDown(input, { key: 'Enter' });

    expect(await screen.findByRole('alert')).toHaveTextContent(
      /Impossible de joindre l’assistant/i,
    );

    fireEvent.click(screen.getByRole('button', { name: /Réessayer/i }));
    expect(await screen.findByText('Connexion rétablie avec succès.')).toBeInTheDocument();
  });
});
