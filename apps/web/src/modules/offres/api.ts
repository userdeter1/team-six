import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';

import { apiGet, apiPost } from '@/shared/api/http';

import {
  type CabinetListRead,
  type DiffusionStrategyCreatePayload,
  type OffreCreatePayload,
  type OffreDetailRead,
  type OffreListRead,
  type OffreStatus,
  type OffreVersionCreatePayload,
  type ValiderStrategiePayload,
  cabinetListReadSchema,
  diffusionStrategyCreateSchema,
  offreCreateSchema,
  offreDetailReadSchema,
  offreListReadSchema,
  offreVersionCreateSchema,
  validerStrategiePayloadSchema,
} from './schemas';

export interface OffresListFilters {
  statut?: OffreStatus | '';
  demandeId?: number | null;
  q?: string;
  limit?: number;
  offset?: number;
}

export const offresKeys = {
  all: ['offres'] as const,
  list: (filters: OffresListFilters) => ['offres', 'list', filters] as const,
  detail: (offreId: number) => ['offres', 'detail', offreId] as const,
  cabinets: ['offres', 'cabinets'] as const,
};

function buildOffresQueryString(filters: OffresListFilters): string {
  const params = new URLSearchParams();
  if (filters.statut) {
    params.set('statut', filters.statut);
  }
  if (filters.demandeId !== undefined && filters.demandeId !== null) {
    params.set('demande_id', String(filters.demandeId));
  }
  if (filters.q && filters.q.trim().length > 0) {
    params.set('q', filters.q.trim());
  }
  params.set('limit', String(filters.limit ?? 50));
  if (filters.offset && filters.offset > 0) {
    params.set('offset', String(filters.offset));
  }
  const qs = params.toString();
  return qs ? `?${qs}` : '';
}

export function fetchOffres(
  filters: OffresListFilters = {},
  signal?: AbortSignal,
): Promise<OffreListRead> {
  return apiGet(`/offres${buildOffresQueryString(filters)}`, offreListReadSchema, { signal });
}

export function fetchOffreDetail(offreId: number, signal?: AbortSignal): Promise<OffreDetailRead> {
  return apiGet(`/offres/${String(offreId)}`, offreDetailReadSchema, { signal });
}

export function postValiderStrategie(
  offreId: number,
  payload: ValiderStrategiePayload,
): Promise<OffreDetailRead> {
  const validated = validerStrategiePayloadSchema.parse(payload);
  return apiPost(
    `/offres/${String(offreId)}/strategie/valider`,
    {
      decision: validated.decision,
      motif_revision:
        validated.motif_revision && validated.motif_revision.length > 0
          ? validated.motif_revision
          : null,
    },
    offreDetailReadSchema,
  );
}

export function useOffresQuery(filters: OffresListFilters = {}) {
  return useQuery({
    queryKey: offresKeys.list(filters),
    queryFn: ({ signal }) => fetchOffres(filters, signal),
    staleTime: 15_000,
  });
}

export function useOffreDetailQuery(offreId: number | null) {
  return useQuery({
    queryKey: offresKeys.detail(offreId ?? 0),
    queryFn: ({ signal }) => {
      if (offreId === null) {
        return Promise.reject(new Error('Identifiant d’offre manquant.'));
      }
      return fetchOffreDetail(offreId, signal);
    },
    enabled: offreId !== null,
    staleTime: 10_000,
  });
}

export function useValiderStrategieMutation(offreId: number) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (payload: ValiderStrategiePayload) => postValiderStrategie(offreId, payload),
    onSuccess: (updated) => {
      queryClient.setQueryData(offresKeys.detail(updated.id), updated);
      void queryClient.invalidateQueries({ queryKey: offresKeys.all });
      void queryClient.invalidateQueries({ queryKey: ['audit'] });
    },
  });
}

export function fetchCabinets(signal?: AbortSignal): Promise<CabinetListRead> {
  return apiGet('/cabinets?limit=50', cabinetListReadSchema, { signal });
}

export function postProposeStrategie(
  offreId: number,
  payload: DiffusionStrategyCreatePayload,
): Promise<OffreDetailRead> {
  const validated = diffusionStrategyCreateSchema.parse(payload);
  const usesCabinet = validated.canaux.includes('CABINET_SPECIALISE');
  return apiPost(
    `/offres/${String(offreId)}/strategie`,
    {
      canaux: validated.canaux,
      justification: validated.justification,
      cabinet_id: usesCabinet ? (validated.cabinet_id ?? null) : null,
      cabinet_nom_ou_type: usesCabinet ? validated.cabinet_nom_ou_type || null : null,
      motif_penurie: usesCabinet ? validated.motif_penurie || null : null,
      delai_budget_indicatif: usesCabinet ? validated.delai_budget_indicatif || null : null,
    },
    offreDetailReadSchema,
  );
}

export function postCreateOffre(
  demandeId: number,
  payload: OffreCreatePayload,
): Promise<OffreDetailRead> {
  const validated = offreCreateSchema.parse(payload);
  return apiPost(`/demandes/${String(demandeId)}/offres`, validated, offreDetailReadSchema);
}

export function postCreateOffreVersion(
  offreId: number,
  payload: OffreVersionCreatePayload,
): Promise<OffreDetailRead> {
  const validated = offreVersionCreateSchema.parse(payload);
  return apiPost(`/offres/${String(offreId)}/versions`, validated, offreDetailReadSchema);
}

export function useCreateOffreMutation(demandeId: number) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (payload: OffreCreatePayload) => postCreateOffre(demandeId, payload),
    onSuccess: (created) => {
      queryClient.setQueryData(offresKeys.detail(created.id), created);
      void queryClient.invalidateQueries({ queryKey: offresKeys.all });
      void queryClient.invalidateQueries({ queryKey: ['demandes'] });
      void queryClient.invalidateQueries({ queryKey: ['audit'] });
    },
  });
}

export function useCabinetsQuery(enabled = true) {
  return useQuery({
    queryKey: offresKeys.cabinets,
    queryFn: ({ signal }) => fetchCabinets(signal),
    enabled,
    staleTime: 60_000,
  });
}

export function useProposeStrategieMutation(offreId: number) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (payload: DiffusionStrategyCreatePayload) => postProposeStrategie(offreId, payload),
    onSuccess: (updated) => {
      queryClient.setQueryData(offresKeys.detail(updated.id), updated);
      void queryClient.invalidateQueries({ queryKey: offresKeys.all });
      void queryClient.invalidateQueries({ queryKey: ['audit'] });
    },
  });
}

export function useCreateOffreVersionMutation(offreId: number) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (payload: OffreVersionCreatePayload) => postCreateOffreVersion(offreId, payload),
    onSuccess: (updated) => {
      queryClient.setQueryData(offresKeys.detail(updated.id), updated);
      void queryClient.invalidateQueries({ queryKey: offresKeys.all });
      void queryClient.invalidateQueries({ queryKey: ['audit'] });
    },
  });
}
