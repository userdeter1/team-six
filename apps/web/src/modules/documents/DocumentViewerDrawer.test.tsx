import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { render, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { resetHttpAuthState, setAccessToken } from '@/shared/api/http';

import { DocumentViewerDrawer } from './DocumentViewerDrawer';
import { parseDocumentViewerPayload } from './schemas';

function renderWithQuery(ui: React.ReactElement) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(<QueryClientProvider client={client}>{ui}</QueryClientProvider>);
}

describe('DocumentViewerDrawer', () => {
  afterEach(() => {
    vi.restoreAllMocks();
    resetHttpAuthState();
  });

  it('charge le PDF authentifié (200), affiche le bandeau citation RAG et libère le blob URL', async () => {
    setAccessToken('jwt-ines');

    const createObjectUrlSpy = vi
      .spyOn(URL, 'createObjectURL')
      .mockReturnValue('blob:https://doxa.local/cv-amina');
    const revokeObjectUrlSpy = vi.spyOn(URL, 'revokeObjectURL').mockImplementation(() => {});

    const fetchMock = vi.fn(() => {
      const pdfBytes = new Uint8Array([0x25, 0x50, 0x44, 0x46]);
      return Promise.resolve(
        new Response(pdfBytes, {
          status: 200,
          headers: {
            'Content-Type': 'application/pdf',
            'Content-Disposition': 'attachment; filename="cv_amina_boudiaf.pdf"',
            'Content-Length': '4',
          },
        }),
      );
    });
    vi.stubGlobal('fetch', fetchMock);

    const { unmount } = renderWithQuery(
      <DocumentViewerDrawer
        documentId={42}
        citation={{
          documentId: 42,
          filename: 'cv_amina_boudiaf.pdf',
          section: 'Expériences professionnelles',
          page: 2,
          score: 0.94,
          candidateLabel: 'Amina Boudiaf',
          excerpt: 'Mise en place de 12 tableaux de bord Power BI en production (2024–2026).',
        }}
      />,
    );

    // Bandeau citation RAG visible immédiatement
    expect(screen.getByText('Extrait cité (RAG sourcé)')).toBeInTheDocument();
    expect(screen.getByText('Expériences professionnelles')).toBeInTheDocument();
    expect(screen.getByText('Pertinence 94 %')).toBeInTheDocument();
    expect(
      screen.getByText('Mise en place de 12 tableaux de bord Power BI en production (2024–2026).'),
    ).toBeInTheDocument();

    // Aperçu PDF chargé avec ancre #page=2
    const frame = await screen.findByTitle('Aperçu PDF — cv_amina_boudiaf.pdf');
    expect(frame).toHaveAttribute('src', 'blob:https://doxa.local/cv-amina#page=2');

    // Vérifie que l'en-tête JWT a bien été envoyé
    expect(fetchMock).toHaveBeenCalledTimes(1);
    const callArgs = fetchMock.mock.calls[0] as unknown as [string, RequestInit | undefined];
    expect(callArgs[0]).toBe('/api/documents/42/download');
    const headers = new Headers(callArgs[1]?.headers);
    expect(headers.get('Authorization')).toBe('Bearer jwt-ines');

    expect(createObjectUrlSpy).toHaveBeenCalledTimes(1);
    unmount();
    expect(revokeObjectUrlSpy).toHaveBeenCalledWith('blob:https://doxa.local/cv-amina');
  });

  it('affiche l’écran dédié 403 Forbidden (cas Mehdi — accès révoqué ou hors périmètre)', async () => {
    setAccessToken('jwt-mehdi');

    vi.stubGlobal(
      'fetch',
      vi.fn(() =>
        Promise.resolve(
          new Response(
            JSON.stringify({
              detail: {
                error: 'Accès révoqué : vous n’êtes plus affecté à cet entretien.',
                code: 'DOCUMENT_ACCESS_DENIED',
              },
            }),
            { status: 403, headers: { 'Content-Type': 'application/json' } },
          ),
        ),
      ),
    );

    renderWithQuery(<DocumentViewerDrawer documentId={99} />);

    expect(
      await screen.findByText(
        'Accès révoqué ou hors périmètre — vos droits sur ce dossier ont expiré.',
      ),
    ).toBeInTheDocument();
    expect(screen.getByText(/HTTP 403/i)).toBeInTheDocument();
    expect(screen.getByText('document.access_denied')).toBeInTheDocument();

    await waitFor(() => {
      expect(screen.queryByTitle(/Aperçu PDF/i)).not.toBeInTheDocument();
    });
  });

  it('parse proprement un payload rag_results_card (snake_case) pour RightPanelHost', () => {
    const parsed = parseDocumentViewerPayload({
      document_id: 77,
      candidature_id: 12,
      filename: 'cv_karim.pdf',
      section: 'Projets',
      excerpt: 'Migration PostgreSQL pgvector.',
      page: 1,
      score: 0.88,
      candidate_label: 'Karim Mansouri',
    });

    expect(parsed).toEqual({
      documentId: 77,
      candidatureId: 12,
      filename: 'cv_karim.pdf',
      citation: {
        documentId: 77,
        filename: 'cv_karim.pdf',
        section: 'Projets',
        excerpt: 'Migration PostgreSQL pgvector.',
        page: 1,
        score: 0.88,
        candidateLabel: 'Karim Mansouri',
        query: null,
      },
    });
  });
});
