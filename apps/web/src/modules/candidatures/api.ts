import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { z } from 'zod';

import { apiGet, apiPost } from '@/shared/api/http';

import {
  type AvisManagerCreatePayload,
  type AvisManagerRead,
  type CandidatureDetailRead,
  type CandidaturePageRead,
  type CandidatureSortField,
  type CandidatureTransitionRead,
  type CanalSource,
  type MotifRead,
  type RejectCandidaturePayload,
  type StatutCandidature,
  avisManagerCreatePayloadSchema,
  avisManagerReadSchema,
  candidatureDetailReadSchema,
  candidaturePageReadSchema,
  candidatureTransitionReadSchema,
  motifReadSchema,
  rejectCandidaturePayloadSchema,
} from './schemas';

export interface OffreCandidaturesFilters {
  q?: string;
  statut?: StatutCandidature | '';
  canalSource?: CanalSource | '';
  sortBy?: CandidatureSortField;
  sortDir?: 'asc' | 'desc';
  page?: number;
  pageSize?: number;
}

export const candidaturesKeys = {
  all: ['candidatures'] as const,
  byOffre: (offreId: number, filters: OffreCandidaturesFilters) =>
    ['candidatures', 'offre', offreId, filters] as const,
  detail: (candidatureId: number) => ['candidatures', 'detail', candidatureId] as const,
  motifs: (applicableA: string) => ['candidatures', 'motifs', applicableA] as const,
};

function buildCandidaturesQueryString(filters: OffreCandidaturesFilters): string {
  const params = new URLSearchParams();
  if (filters.q && filters.q.trim().length > 0) {
    params.set('q', filters.q.trim());
  }
  if (filters.statut) {
    params.set('statut', filters.statut);
  }
  if (filters.canalSource) {
    params.set('canal_source', filters.canalSource);
  }
  if (filters.sortBy) {
    params.set('sort_by', filters.sortBy);
  }
  if (filters.sortDir) {
    params.set('sort_dir', filters.sortDir);
  }
  params.set('page', String(filters.page ?? 1));
  params.set('page_size', String(filters.pageSize ?? 20));
  return `?${params.toString()}`;
}

export function fetchOffreCandidatures(
  offreId: number,
  filters: OffreCandidaturesFilters = {},
  signal?: AbortSignal,
): Promise<CandidaturePageRead> {
  return apiGet(
    `/offres/${String(offreId)}/candidatures${buildCandidaturesQueryString(filters)}`,
    candidaturePageReadSchema,
    { signal },
  );
}

export function fetchCandidatureDetail(
  candidatureId: number,
  signal?: AbortSignal,
): Promise<CandidatureDetailRead> {
  return apiGet(`/candidatures/${String(candidatureId)}`, candidatureDetailReadSchema, { signal });
}

export function fetchMotifsEcart(signal?: AbortSignal): Promise<MotifRead[]> {
  return apiGet('/motifs?applicable_a=ECART', z.array(motifReadSchema), { signal });
}

export function postTransitionCandidature(
  candidatureId: number,
  payload: {
    vers: StatutCandidature;
    motif_id?: number | null;
    motif_explicite?: string | null;
    commentaire?: string | null;
  },
): Promise<CandidatureTransitionRead> {
  if (payload.vers === 'ECARTEE') {
    rejectCandidaturePayloadSchema.parse({
      motif_id: payload.motif_id ?? null,
      motif_explicite: payload.motif_explicite ?? null,
      commentaire: payload.commentaire ?? null,
    });
  }
  return apiPost(
    `/candidatures/${String(candidatureId)}/transition`,
    {
      vers: payload.vers,
      motif_id: payload.motif_id ?? null,
      motif_explicite: payload.motif_explicite || null,
      commentaire: payload.commentaire || null,
      via_ia: false,
    },
    candidatureTransitionReadSchema,
  );
}

export function postAvisManager(
  candidatureId: number,
  payload: AvisManagerCreatePayload,
): Promise<AvisManagerRead> {
  const validated = avisManagerCreatePayloadSchema.parse(payload);
  return apiPost(
    `/candidatures/${String(candidatureId)}/avis-manager`,
    validated,
    avisManagerReadSchema,
  );
}

export function useOffreCandidaturesQuery(
  offreId: number | null,
  filters: OffreCandidaturesFilters,
) {
  return useQuery({
    queryKey: candidaturesKeys.byOffre(offreId ?? 0, filters),
    queryFn: ({ signal }) => {
      if (offreId === null) {
        return Promise.reject(new Error('Identifiant d’offre manquant.'));
      }
      return fetchOffreCandidatures(offreId, filters, signal);
    },
    enabled: offreId !== null,
    placeholderData: (previousData) => previousData,
    staleTime: 10_000,
  });
}

export function useCandidatureDetailQuery(candidatureId: number | null) {
  return useQuery({
    queryKey: candidaturesKeys.detail(candidatureId ?? 0),
    queryFn: ({ signal }) => {
      if (candidatureId === null) {
        return Promise.reject(new Error('Identifiant de candidature manquant.'));
      }
      return fetchCandidatureDetail(candidatureId, signal);
    },
    enabled: candidatureId !== null,
    staleTime: 10_000,
  });
}

export function useMotifsEcartQuery(enabled = true) {
  return useQuery({
    queryKey: candidaturesKeys.motifs('ECART'),
    queryFn: ({ signal }) => fetchMotifsEcart(signal),
    enabled,
    staleTime: 60_000,
  });
}

export function useTransitionCandidatureMutation() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({
      candidatureId,
      vers,
      motif_id,
      motif_explicite,
      commentaire,
    }: {
      candidatureId: number;
      vers: StatutCandidature;
      motif_id?: number | null;
      motif_explicite?: string | null;
      commentaire?: string | null;
    }) =>
      postTransitionCandidature(candidatureId, {
        vers,
        motif_id,
        motif_explicite,
        commentaire,
      }),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: candidaturesKeys.all });
      void queryClient.invalidateQueries({ queryKey: ['offres'] });
    },
  });
}

export function useRejectCandidatureMutation(candidatureId: number) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (payload: RejectCandidaturePayload) =>
      postTransitionCandidature(candidatureId, {
        vers: 'ECARTEE',
        motif_id: payload.motif_id ?? null,
        motif_explicite: payload.motif_explicite ?? null,
        commentaire: payload.commentaire ?? null,
      }),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: candidaturesKeys.all });
      void queryClient.invalidateQueries({ queryKey: ['offres'] });
    },
  });
}

export function useRequestAvisManagerMutation(candidatureId: number) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (payload: AvisManagerCreatePayload) => postAvisManager(candidatureId, payload),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: candidaturesKeys.all });
    },
  });
}
