import { useQuery } from '@tanstack/react-query';

import { ApiError, type BlobResponse, apiGet, apiGetBlob } from '@/shared/api/http';

import { type DocumentListRead, documentListReadSchema } from './schemas';

export const documentsKeys = {
  all: ['documents'] as const,
  byCandidature: (candidatureId: number) => ['documents', 'candidature', candidatureId] as const,
  download: (documentId: number) => ['documents', 'download', documentId] as const,
};

export function fetchCandidatureDocuments(
  candidatureId: number,
  signal?: AbortSignal,
): Promise<DocumentListRead> {
  return apiGet(
    `/candidatures/${String(candidatureId)}/documents?limit=50`,
    documentListReadSchema,
    {
      signal,
    },
  );
}

export function downloadDocumentBlob(
  documentId: number,
  signal?: AbortSignal,
): Promise<BlobResponse> {
  return apiGetBlob(`/documents/${String(documentId)}/download`, { signal });
}

export function useCandidatureDocumentsQuery(candidatureId: number | null) {
  return useQuery({
    queryKey: documentsKeys.byCandidature(candidatureId ?? 0),
    queryFn: ({ signal }) => {
      if (candidatureId === null) {
        return Promise.reject(new Error('Identifiant de candidature manquant.'));
      }
      return fetchCandidatureDocuments(candidatureId, signal);
    },
    enabled: candidatureId !== null,
    retry: (_count, error) =>
      !(error instanceof ApiError && (error.status === 403 || error.status === 404)),
    staleTime: 15_000,
  });
}

export function useDocumentDownloadQuery(documentId: number | null) {
  return useQuery({
    queryKey: documentsKeys.download(documentId ?? 0),
    queryFn: ({ signal }) => {
      if (documentId === null) {
        return Promise.reject(new Error('Identifiant de document manquant.'));
      }
      return downloadDocumentBlob(documentId, signal);
    },
    enabled: documentId !== null,
    retry: (_count, error) =>
      !(error instanceof ApiError && (error.status === 403 || error.status === 404)),
    staleTime: 0,
    gcTime: 60_000,
  });
}
