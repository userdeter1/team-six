import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { z } from 'zod';

import { apiDelete, apiGet, apiPost } from '@/shared/api/http';

import {
  type AvailabilitySlotCreatePayload,
  type AvailabilitySlotListRead,
  type AvailabilitySlotRead,
  type DesistementCreatePayload,
  type DesistementResponse,
  type EntretienListRead,
  type EntretienRead,
  type EvaluatorListRead,
  type ModaliteEntretien,
  type PlanifiableCandidatureRead,
  type StatutEntretien,
  type TypeEntretien,
  availabilitySlotCreateSchema,
  availabilitySlotListReadSchema,
  availabilitySlotReadSchema,
  desistementCreateSchema,
  desistementResponseSchema,
  entretienListReadSchema,
  entretienReadSchema,
  evaluatorListReadSchema,
  planifiableCandidatureSchema,
} from './schemas';

export interface EntretiensFilters {
  offreId?: number | null;
  evaluateurId?: number | null;
  statut?: StatutEntretien | '';
  limit?: number;
}

export interface DisponibilitesFilters {
  userId?: number | null;
  disponible?: boolean | null;
  limit?: number;
}

export interface EvaluatorsDirectoryFilters {
  competenceId?: number | null;
  niveauMin?: number;
  includeAll?: boolean;
}

export interface CreateEntretienPayload {
  candidature_id: number;
  type: TypeEntretien;
  modalite: ModaliteEntretien;
  lieu_ou_lien: string;
  debut: string;
  fin: string;
  duree_minutes: number;
  consignes_candidat?: string | null;
  evaluator_ids: number[];
}

export const entretiensKeys = {
  all: ['entretiens'] as const,
  list: (filters: EntretiensFilters) => ['entretiens', 'list', filters] as const,
  planifiables: (offreId?: number | null) =>
    ['entretiens', 'planifiables', offreId ?? null] as const,
  detail: (entretienId: number) => ['entretiens', 'detail', entretienId] as const,
  disponibilites: (filters: DisponibilitesFilters) => ['disponibilites', filters] as const,
  evaluateurs: (filters: EvaluatorsDirectoryFilters) =>
    ['organisation', 'evaluateurs', filters] as const,
};

function buildEntretiensQuery(filters: EntretiensFilters): string {
  const params = new URLSearchParams();
  if (filters.offreId !== undefined && filters.offreId !== null) {
    params.set('offre_id', String(filters.offreId));
  }
  if (filters.evaluateurId !== undefined && filters.evaluateurId !== null) {
    params.set('evaluateur_id', String(filters.evaluateurId));
  }
  if (filters.statut) {
    params.set('statut', filters.statut);
  }
  params.set('limit', String(filters.limit ?? 50));
  return `?${params.toString()}`;
}

function buildDisponibilitesQuery(filters: DisponibilitesFilters): string {
  const params = new URLSearchParams();
  if (filters.userId !== undefined && filters.userId !== null) {
    params.set('user_id', String(filters.userId));
  }
  if (filters.disponible !== undefined && filters.disponible !== null) {
    params.set('disponible', String(filters.disponible));
  }
  params.set('limit', String(filters.limit ?? 50));
  return `?${params.toString()}`;
}

function buildEvaluateursQuery(filters: EvaluatorsDirectoryFilters): string {
  const params = new URLSearchParams();
  if (filters.competenceId !== undefined && filters.competenceId !== null) {
    params.set('competence_id', String(filters.competenceId));
  }
  params.set('niveau_min', String(filters.niveauMin ?? 4));
  if (filters.includeAll) {
    params.set('include_all', 'true');
  }
  params.set('limit', '100');
  return `?${params.toString()}`;
}

export function fetchPlanifiableCandidatures(
  offreId?: number | null,
  signal?: AbortSignal,
): Promise<PlanifiableCandidatureRead[]> {
  const qs = offreId ? `?offre_id=${String(offreId)}` : '';
  return apiGet(`/entretiens/planifiables${qs}`, z.array(planifiableCandidatureSchema), { signal });
}

export function postCreateEntretien(payload: CreateEntretienPayload): Promise<EntretienRead> {
  return apiPost(
    '/entretiens',
    {
      candidature_id: payload.candidature_id,
      type: payload.type,
      modalite: payload.modalite,
      lieu_ou_lien: payload.lieu_ou_lien,
      debut: new Date(payload.debut).toISOString(),
      fin: new Date(payload.fin).toISOString(),
      duree_minutes: payload.duree_minutes,
      consignes_candidat: payload.consignes_candidat ?? null,
      assignments: payload.evaluator_ids.map((evaluatorId) => ({
        evaluator_id: evaluatorId,
        critere_ids: [],
      })),
      auto_generate_slots: true,
      via_ia: false,
    },
    entretienReadSchema,
  );
}

export function fetchEntretiens(
  filters: EntretiensFilters = {},
  signal?: AbortSignal,
): Promise<EntretienListRead> {
  return apiGet(`/entretiens${buildEntretiensQuery(filters)}`, entretienListReadSchema, { signal });
}

export function fetchEntretienDetail(
  entretienId: number,
  signal?: AbortSignal,
): Promise<EntretienRead> {
  return apiGet(`/entretiens/${String(entretienId)}`, entretienReadSchema, { signal });
}

export function fetchDisponibilites(
  filters: DisponibilitesFilters = {},
  signal?: AbortSignal,
): Promise<AvailabilitySlotListRead> {
  return apiGet(
    `/disponibilites${buildDisponibilitesQuery(filters)}`,
    availabilitySlotListReadSchema,
    { signal },
  );
}

export function postDisponibilite(
  payload: AvailabilitySlotCreatePayload,
): Promise<AvailabilitySlotRead> {
  const validated = availabilitySlotCreateSchema.parse(payload);
  return apiPost(
    '/disponibilites',
    {
      debut: new Date(validated.debut).toISOString(),
      fin: new Date(validated.fin).toISOString(),
      disponible: validated.disponible,
    },
    availabilitySlotReadSchema,
  );
}

export function deleteDisponibilite(slotId: number): Promise<void> {
  return apiDelete(`/disponibilites/${String(slotId)}`);
}

export function postDesistement(payload: DesistementCreatePayload): Promise<DesistementResponse> {
  const validated = desistementCreateSchema.parse(payload);
  return apiPost(
    '/entretiens/desistement',
    {
      debut: new Date(validated.debut).toISOString(),
      fin: new Date(validated.fin).toISOString(),
      motif: validated.motif,
      via_ia: false,
    },
    desistementResponseSchema,
  );
}

export function fetchEvaluateursDirectory(
  filters: EvaluatorsDirectoryFilters = {},
  signal?: AbortSignal,
): Promise<EvaluatorListRead> {
  return apiGet(
    `/organisation/evaluateurs${buildEvaluateursQuery(filters)}`,
    evaluatorListReadSchema,
    { signal },
  );
}

export function useEntretiensQuery(filters: EntretiensFilters = {}) {
  return useQuery({
    queryKey: entretiensKeys.list(filters),
    queryFn: ({ signal }) => fetchEntretiens(filters, signal),
    staleTime: 10_000,
  });
}

export function usePlanifiableCandidaturesQuery(
  offreId?: number | null,
  options?: { enabled?: boolean },
) {
  return useQuery({
    queryKey: entretiensKeys.planifiables(offreId),
    queryFn: ({ signal }) => fetchPlanifiableCandidatures(offreId, signal),
    enabled: options?.enabled ?? true,
    staleTime: 10_000,
  });
}

export function useCreateEntretienMutation() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (payload: CreateEntretienPayload) => postCreateEntretien(payload),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ['entretiens'] });
      void queryClient.invalidateQueries({ queryKey: ['demandes', 'suivi'] });
    },
  });
}

export function useEntretienDetailQuery(entretienId: number | null) {
  return useQuery({
    queryKey: entretiensKeys.detail(entretienId ?? 0),
    queryFn: ({ signal }) => {
      if (entretienId === null) {
        return Promise.reject(new Error('Identifiant d’entretien manquant.'));
      }
      return fetchEntretienDetail(entretienId, signal);
    },
    enabled: entretienId !== null,
    staleTime: 10_000,
  });
}

export function useDisponibilitesQuery(filters: DisponibilitesFilters = {}) {
  return useQuery({
    queryKey: entretiensKeys.disponibilites(filters),
    queryFn: ({ signal }) => fetchDisponibilites(filters, signal),
    staleTime: 10_000,
  });
}

export function useCreateDisponibiliteMutation() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (payload: AvailabilitySlotCreatePayload) => postDisponibilite(payload),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ['disponibilites'] });
    },
  });
}

export function useDeleteDisponibiliteMutation() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (slotId: number) => deleteDisponibilite(slotId),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ['disponibilites'] });
    },
  });
}

export function useDesistementMutation() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (payload: DesistementCreatePayload) => postDesistement(payload),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ['disponibilites'] });
      void queryClient.invalidateQueries({ queryKey: entretiensKeys.all });
    },
  });
}

export function useEvaluateursDirectoryQuery(
  filters: EvaluatorsDirectoryFilters = {},
  options?: { enabled?: boolean },
) {
  return useQuery({
    queryKey: entretiensKeys.evaluateurs(filters),
    queryFn: ({ signal }) => fetchEvaluateursDirectory(filters, signal),
    enabled: options?.enabled ?? true,
    staleTime: 30_000,
  });
}
