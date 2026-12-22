import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

import { HealthStatus } from './HealthStatus';

// Seul le réseau est simulé : le composant, le hook et le client HTTP sont les vrais.
function mockApi(status: number, body: unknown) {
  const fetchMock = vi.fn().mockResolvedValue(new Response(JSON.stringify(body), { status }));
  vi.stubGlobal('fetch', fetchMock);
  return fetchMock;
}

function renderStatus() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <HealthStatus />
    </QueryClientProvider>,
  );
}

describe('HealthStatus', () => {
  it('interroge GET /api/health', async () => {
    const fetchMock = mockApi(200, { status: 'ok', database: 'ok' });
    renderStatus();

    await screen.findByText('API et base de données opérationnelles.');
    expect(fetchMock).toHaveBeenCalledWith('/api/health', expect.anything());
  });

  it('signale une base injoignable quand l’API répond 503', async () => {
    mockApi(503, { status: 'degraded', database: 'unreachable' });
    renderStatus();

    expect(
      await screen.findByText('API démarrée, base de données injoignable.'),
    ).toBeInTheDocument();
  });

  it('signale une API injoignable sur une erreur inattendue', async () => {
    mockApi(500, { detail: 'Erreur interne du serveur.' });
    renderStatus();

    expect(await screen.findByText('API injoignable.')).toBeInTheDocument();
  });

  it('rejette une réponse hors contrat', async () => {
    mockApi(200, { status: 'inconnu' });
    renderStatus();

    expect(await screen.findByText('API injoignable.')).toBeInTheDocument();
  });
});
