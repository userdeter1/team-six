import { afterEach, describe, expect, it, vi } from 'vitest';
import { z } from 'zod';

import {
  ApiError,
  apiGet,
  registerAuthFailureHandler,
  registerTokenRefresher,
  resetHttpAuthState,
  setAccessToken,
} from './http';

const okSchema = z.object({ ok: z.boolean() });

describe('shared/api/http', () => {
  afterEach(() => {
    resetHttpAuthState();
  });

  it('ajoute le JWT Bearer et envoie credentials same-origin', async () => {
    setAccessToken('jwt-initial');
    const fetchMock = vi
      .fn()
      .mockResolvedValue(new Response(JSON.stringify({ ok: true }), { status: 200 }));
    vi.stubGlobal('fetch', fetchMock);

    const result = await apiGet('/ping', okSchema);

    expect(result).toEqual({ ok: true });
    expect(fetchMock).toHaveBeenCalledTimes(1);
    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(url).toBe('/api/ping');
    expect(init.credentials).toBe('same-origin');
    expect(new Headers(init.headers).get('Authorization')).toBe('Bearer jwt-initial');
  });

  it('extrait le message et le code depuis un detail structuré FastAPI', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue(
        new Response(
          JSON.stringify({
            detail: { error: 'Identifiants invalides.', code: 'INVALID_CREDENTIALS' },
          }),
          { status: 401 },
        ),
      ),
    );

    await expect(apiGet('/protected', okSchema, { skipRefresh: true })).rejects.toMatchObject({
      name: 'ApiError',
      status: 401,
      code: 'INVALID_CREDENTIALS',
      detail: 'Identifiants invalides.',
    } satisfies Partial<ApiError>);
  });

  it('effectue un seul refresh (single-flight) sur plusieurs 401 simultanés', async () => {
    setAccessToken('jwt-expire');
    const refresher = vi.fn(async () => {
      await Promise.resolve();
      setAccessToken('jwt-neuf');
      return 'jwt-neuf';
    });
    registerTokenRefresher(refresher);

    const fetchMock = vi.fn((_url: string, init?: RequestInit) => {
      const auth = new Headers(init?.headers).get('Authorization');
      if (auth === 'Bearer jwt-expire') {
        return Promise.resolve(new Response(JSON.stringify({ detail: 'Expiré' }), { status: 401 }));
      }
      return Promise.resolve(new Response(JSON.stringify({ ok: true }), { status: 200 }));
    });
    vi.stubGlobal('fetch', fetchMock);

    const [r1, r2] = await Promise.all([apiGet('/a', okSchema), apiGet('/b', okSchema)]);

    expect(r1).toEqual({ ok: true });
    expect(r2).toEqual({ ok: true });
    expect(refresher).toHaveBeenCalledTimes(1);
    expect(fetchMock).toHaveBeenCalledTimes(4);
  });

  it('notifie le gestionnaire d’échec auth si le refresh échoue', async () => {
    setAccessToken('jwt-expire');
    const onFailure = vi.fn();
    registerTokenRefresher(() => Promise.resolve(null));
    registerAuthFailureHandler(onFailure);
    vi.stubGlobal(
      'fetch',
      vi
        .fn()
        .mockResolvedValue(new Response(JSON.stringify({ detail: 'Expiré' }), { status: 401 })),
    );

    await expect(apiGet('/secret', okSchema)).rejects.toBeInstanceOf(ApiError);
    expect(onFailure).toHaveBeenCalledTimes(1);
  });
});
