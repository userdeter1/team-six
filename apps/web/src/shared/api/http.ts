import type { z } from 'zod';

/** Erreur levée quand l'API répond hors 2xx ou avec un contenu non conforme au contrat. */
export class ApiError extends Error {
  readonly status: number;
  readonly body: unknown;
  readonly code: string | null;
  readonly detail: string;

  constructor(message: string, status: number, body: unknown, code: string | null = null) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.body = body;
    this.code = code;
    this.detail = message;
  }
}

type TokenRefresher = () => Promise<string | null>;
type AuthFailureHandler = () => void;

// Access token conservé UNIQUEMENT en mémoire (jamais dans localStorage / sessionStorage).
let accessToken: string | null = null;
let tokenRefresher: TokenRefresher | null = null;
let authFailureHandler: AuthFailureHandler | null = null;
// Refresh single-flight : évite la réutilisation concurrente du cookie rotatif côté serveur.
let refreshInFlight: Promise<string | null> | null = null;

export function setAccessToken(token: string | null): void {
  accessToken = token;
}

export function getAccessToken(): string | null {
  return accessToken;
}

export function registerTokenRefresher(refresher: TokenRefresher | null): void {
  tokenRefresher = refresher;
}

export function registerAuthFailureHandler(handler: AuthFailureHandler | null): void {
  authFailureHandler = handler;
}

export function runSingleFlightRefresh(): Promise<string | null> {
  if (!tokenRefresher) {
    return Promise.resolve(null);
  }
  if (!refreshInFlight) {
    refreshInFlight = tokenRefresher().finally(() => {
      refreshInFlight = null;
    });
  }
  return refreshInFlight;
}

/** Utilitaire dédié aux tests unitaires pour repartir d'un état propre. */
export function resetHttpAuthState(): void {
  accessToken = null;
  tokenRefresher = null;
  authFailureHandler = null;
  refreshInFlight = null;
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null;
}

function extractErrorDetails(
  body: unknown,
  status: number,
): { message: string; code: string | null } {
  if (isRecord(body)) {
    const detail = body.detail;
    if (typeof detail === 'string' && detail.trim().length > 0) {
      return { message: detail, code: null };
    }
    if (isRecord(detail)) {
      const errorText = detail.error;
      const codeText = detail.code;
      if (typeof errorText === 'string' && errorText.trim().length > 0) {
        return {
          message: errorText,
          code: typeof codeText === 'string' ? codeText : null,
        };
      }
    }
    const message = body.message;
    if (typeof message === 'string' && message.trim().length > 0) {
      return { message, code: null };
    }
  }
  return { message: `L’API a répondu ${String(status)}.`, code: null };
}

async function readJson(response: Response): Promise<unknown> {
  const text = await response.text();
  if (text === '') return null;
  try {
    return JSON.parse(text) as unknown;
  } catch {
    throw new ApiError('Réponse non JSON reçue de l’API.', response.status, text);
  }
}

export interface RequestOptions {
  acceptedStatuses?: readonly number[];
  signal?: AbortSignal;
  /** Ne pas joindre l'en-tête Authorization (ex. login, demo-login). */
  skipAuth?: boolean;
  /** Ne pas tenter de refresh automatique sur 401 (ex. /auth/login, /auth/refresh). */
  skipRefresh?: boolean;
  headers?: Readonly<Record<string, string>>;
}

type HttpMethod = 'GET' | 'POST' | 'PUT' | 'PATCH' | 'DELETE';

function buildHeaders(options: RequestOptions, hasBody: boolean): Headers {
  const headers = new Headers(options.headers);
  if (!headers.has('Accept')) {
    headers.set('Accept', 'application/json');
  }
  if (hasBody && !headers.has('Content-Type')) {
    headers.set('Content-Type', 'application/json');
  }
  if (!options.skipAuth && accessToken !== null) {
    headers.set('Authorization', `Bearer ${accessToken}`);
  }
  return headers;
}

async function sendRequest(
  method: HttpMethod,
  path: string,
  body: unknown,
  options: RequestOptions,
  hasRetried = false,
): Promise<Response> {
  const hasBody = body !== undefined;
  const response = await fetch(`/api${path}`, {
    method,
    headers: buildHeaders(options, hasBody),
    credentials: 'same-origin',
    body: hasBody ? JSON.stringify(body) : undefined,
    signal: options.signal,
  });

  if (
    response.status === 401 &&
    !hasRetried &&
    !options.skipAuth &&
    !options.skipRefresh &&
    tokenRefresher !== null
  ) {
    const newToken = await runSingleFlightRefresh();
    if (newToken !== null) {
      return sendRequest(method, path, body, options, true);
    }
    authFailureHandler?.();
  }

  return response;
}

async function requestValidated<T>(
  method: HttpMethod,
  path: string,
  schema: z.ZodType<T>,
  body: unknown,
  options: RequestOptions = {},
): Promise<T> {
  const response = await sendRequest(method, path, body, options);
  const responseBody = await readJson(response);
  const accepted = response.ok || (options.acceptedStatuses ?? []).includes(response.status);
  if (!accepted) {
    const { message, code } = extractErrorDetails(responseBody, response.status);
    throw new ApiError(message, response.status, responseBody, code);
  }
  const parsed = schema.safeParse(responseBody);
  if (!parsed.success) {
    throw new ApiError('Réponse de l’API non conforme au contrat.', response.status, responseBody);
  }
  return parsed.data;
}

async function requestVoid(
  method: HttpMethod,
  path: string,
  body: unknown,
  options: RequestOptions = {},
): Promise<void> {
  const response = await sendRequest(method, path, body, options);
  const accepted = response.ok || (options.acceptedStatuses ?? []).includes(response.status);
  if (!accepted) {
    const responseBody = await readJson(response);
    const { message, code } = extractErrorDetails(responseBody, response.status);
    throw new ApiError(message, response.status, responseBody, code);
  }
}

/**
 * GET sur l'API (préfixe /api, même origine) avec validation du contrat par un schéma zod.
 * `acceptedStatuses` permet de lire le corps d'un statut d'erreur documenté (ex. 503 de /health).
 */
export interface BlobResponse {
  blob: Blob;
  contentType: string;
  filename: string | null;
  sizeBytes: number;
}

function extractFilenameFromDisposition(header: string | null): string | null {
  if (!header) return null;
  const utf8Match = /filename\*=UTF-8''([^;]+)/i.exec(header);
  if (utf8Match?.[1]) {
    try {
      return decodeURIComponent(utf8Match[1].trim());
    } catch {
      return utf8Match[1].trim();
    }
  }
  const plainMatch = /filename="?([^";]+)"?/i.exec(header);
  return plainMatch?.[1]?.trim() ?? null;
}

export function apiGet<T>(
  path: string,
  schema: z.ZodType<T>,
  options: RequestOptions = {},
): Promise<T> {
  return requestValidated('GET', path, schema, undefined, options);
}

export function apiPost<T>(
  path: string,
  body: unknown,
  schema: z.ZodType<T>,
  options: RequestOptions = {},
): Promise<T> {
  return requestValidated('POST', path, schema, body, options);
}

export function apiPostNoContent(
  path: string,
  body?: unknown,
  options: RequestOptions = {},
): Promise<void> {
  return requestVoid('POST', path, body, options);
}

export function apiPut<T>(
  path: string,
  body: unknown,
  schema: z.ZodType<T>,
  options: RequestOptions = {},
): Promise<T> {
  return requestValidated('PUT', path, schema, body, options);
}

export function apiPatch<T>(
  path: string,
  body: unknown,
  schema: z.ZodType<T>,
  options: RequestOptions = {},
): Promise<T> {
  return requestValidated('PATCH', path, schema, body, options);
}

export function apiDelete(path: string, options: RequestOptions = {}): Promise<void> {
  return requestVoid('DELETE', path, undefined, options);
}

/**
 * Télécharge un flux binaire authentifié (PDF, image, DOCX) avec gestion 401 refresh
 * et traduction des réponses d'erreur JSON (403 ABAC, 404, etc.) en `ApiError`.
 */
export async function apiGetBlob(
  path: string,
  options: RequestOptions = {},
): Promise<BlobResponse> {
  const mergedOptions: RequestOptions = {
    ...options,
    headers: {
      Accept: '*/*',
      ...options.headers,
    },
  };
  const response = await sendRequest('GET', path, undefined, mergedOptions);
  if (!response.ok) {
    const responseBody = await readJson(response).catch(() => null);
    const { message, code } = extractErrorDetails(responseBody, response.status);
    throw new ApiError(message, response.status, responseBody, code);
  }
  const blob = await response.blob();
  const contentType =
    response.headers.get('Content-Type') ?? (blob.type || 'application/octet-stream');
  const filename = extractFilenameFromDisposition(response.headers.get('Content-Disposition'));
  const lengthHeader = response.headers.get('Content-Length');
  const parsedLength = lengthHeader ? Number(lengthHeader) : Number.NaN;
  const sizeBytes = Number.isFinite(parsedLength) && parsedLength >= 0 ? parsedLength : blob.size;
  return {
    blob,
    contentType,
    filename,
    sizeBytes,
  };
}
