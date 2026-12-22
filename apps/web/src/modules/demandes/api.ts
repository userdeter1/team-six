import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';

import { apiGet, apiPatch, apiPost } from '@/shared/api/http';

import {
  type AvisManagerRead,
  type CandidatureDetailRead,
  type CritereCategorie,
  type DecisionRead,
  type DemandeCause,
  type DemandeDetailRead,
  type DemandeListRead,
  type DemandeStatus,
  type DepartmentDetailRead,
  type DepartmentListRead,
  type LangueExigee,
  type LieuRepartition,
  type ModeVerification,
  type OffreListRead,
  type OpinionType,
  type SyntheseRead,
  type ValeurAvisManager,
  avisManagerReadSchema,
  candidatureDetailReadSchema,
  candidaturePageReadSchema,
  decisionReadSchema,
  demandeDetailReadSchema,
  demandeListReadSchema,
  departmentDetailReadSchema,
  departmentListReadSchema,
  offreListReadSchema,
  syntheseReadSchema,
} from './schemas';

export const demandesKeys = {
  all: ['demandes'] as const,
  list: (filters?: { statut?: DemandeStatus; departmentId?: number }) =>
    ['demandes', 'list', filters ?? {}] as const,
  detail: (demandeId: number) => ['demandes', 'detail', demandeId] as const,
  departments: ['organisation', 'departments'] as const,
  departmentDetail: (departmentId: number) =>
    ['organisation', 'departments', departmentId] as const,
  offres: ['demandes', 'manager-offres'] as const,
  managerAvis: (offreIds: readonly number[], focusedCandidatureId?: number) =>
    ['demandes', 'manager-avis', offreIds, focusedCandidatureId ?? null] as const,
  synthese: (offreId: number) => ['demandes', 'synthese', offreId] as const,
  decision: (offreId: number) => ['demandes', 'decision', offreId] as const,
};

export interface CriterePayload {
  libelle: string;
  competence_id: number | null;
  categorie: CritereCategorie;
  rang: number;
  poids?: number;
  mode_verification: ModeVerification;
  description: string | null;
}

export interface FicheVersionPayload {
  cause: DemandeCause;
  poste_remplace: string | null;
  justification: string;
  intitule: string;
  missions: string;
  responsabilites: string;
  nb_postes: number;
  lieux: LieuRepartition[];
  experience_min_mois: number;
  langues: LangueExigee[];
  date_souhaitee: string | null;
  type_contrat: string | null;
  criteres: CriterePayload[];
}

export interface CreateDemandePayload extends FicheVersionPayload {
  department_id: number;
  soumettre_immediatement: boolean;
}

export interface RespondPrecisionsPayload {
  reponses: Array<{ precision_id: number; reponse: string }>;
  nouvelle_version: FicheVersionPayload;
}

export interface RespondManagerAvisInput {
  candidatureId: number;
  avisId: number;
  avis: ValeurAvisManager;
  commentaire: string | null;
}

export interface SubmitDecisionOpinionInput {
  offreId: number;
  avis: OpinionType;
  candidature_ids: number[];
  motif: string | null;
}

export interface ManagerAvisEnvelope {
  offreId: number;
  offreTitle: string;
  candidature: CandidatureDetailRead;
  avis: AvisManagerRead;
}

// ---------------------------------------------------------------------------
// Appels HTTP validés par Zod
// ---------------------------------------------------------------------------

export function fetchDepartments(signal?: AbortSignal): Promise<DepartmentListRead> {
  return apiGet('/organisation/departments?limit=100', departmentListReadSchema, { signal });
}

export function fetchDepartmentDetail(
  departmentId: number,
  signal?: AbortSignal,
): Promise<DepartmentDetailRead> {
  return apiGet(`/organisation/departments/${String(departmentId)}`, departmentDetailReadSchema, {
    signal,
  });
}

export function fetchDemandes(
  filters: { statut?: DemandeStatus; departmentId?: number } = {},
  signal?: AbortSignal,
): Promise<DemandeListRead> {
  const params = new URLSearchParams({ limit: '50' });
  if (filters.statut) {
    params.set('statut', filters.statut);
  }
  if (filters.departmentId !== undefined) {
    params.set('department_id', String(filters.departmentId));
  }
  return apiGet(`/demandes?${params.toString()}`, demandeListReadSchema, { signal });
}

export function fetchDemandeDetail(
  demandeId: number,
  signal?: AbortSignal,
): Promise<DemandeDetailRead> {
  return apiGet(`/demandes/${String(demandeId)}`, demandeDetailReadSchema, { signal });
}

export function createDemande(payload: CreateDemandePayload): Promise<DemandeDetailRead> {
  return apiPost('/demandes', payload, demandeDetailReadSchema);
}

export function submitDemande(demandeId: number): Promise<DemandeDetailRead> {
  return apiPost(`/demandes/${String(demandeId)}/soumettre`, undefined, demandeDetailReadSchema);
}

export function respondDemandePrecisions(
  demandeId: number,
  payload: RespondPrecisionsPayload,
): Promise<DemandeDetailRead> {
  return apiPost(
    `/demandes/${String(demandeId)}/repondre-precisions`,
    payload,
    demandeDetailReadSchema,
  );
}

export function fetchManagerOffres(signal?: AbortSignal): Promise<OffreListRead> {
  return apiGet('/offres?limit=50', offreListReadSchema, { signal });
}

export async function fetchManagerAvisList(
  offres: ReadonlyArray<{ id: number; intitule_courant: string }>,
  focusedCandidatureId?: number,
  signal?: AbortSignal,
): Promise<ManagerAvisEnvelope[]> {
  const envelopes: ManagerAvisEnvelope[] = [];
  const seenCandidatureIds = new Set<number>();

  if (focusedCandidatureId !== undefined) {
    try {
      const detail = await apiGet(
        `/candidatures/${String(focusedCandidatureId)}`,
        candidatureDetailReadSchema,
        { signal },
      );
      seenCandidatureIds.add(detail.id);
      const matchingOffre = offres.find((o) => o.id === detail.offre_id);
      for (const avis of detail.avis_manager) {
        envelopes.push({
          offreId: detail.offre_id,
          offreTitle: matchingOffre?.intitule_courant ?? `Offre #${String(detail.offre_id)}`,
          candidature: detail,
          avis,
        });
      }
    } catch {
      // L'offre sera quand même explorée ci-dessous si disponible.
    }
  }

  for (const offre of offres.slice(0, 6)) {
    try {
      const page = await apiGet(
        `/offres/${String(offre.id)}/candidatures?page=1&page_size=20`,
        candidaturePageReadSchema,
        { signal },
      );
      for (const item of page.items) {
        if (seenCandidatureIds.has(item.id)) continue;
        seenCandidatureIds.add(item.id);
        try {
          const detail = await apiGet(
            `/candidatures/${String(item.id)}`,
            candidatureDetailReadSchema,
            { signal },
          );
          for (const avis of detail.avis_manager) {
            envelopes.push({
              offreId: offre.id,
              offreTitle: offre.intitule_courant,
              candidature: detail,
              avis,
            });
          }
        } catch {
          // Ignore les dossiers inaccessibles ou en erreur transitoire individuelle.
        }
      }
    } catch {
      // Ignore les offres dont les candidatures ne sont pas encore accessibles.
    }
  }

  // Place les demandes d'avis encore sans réponse en priorité.
  return envelopes.sort((a, b) => {
    const aPending = a.avis.repondu_le ? 1 : 0;
    const bPending = b.avis.repondu_le ? 1 : 0;
    if (aPending !== bPending) return aPending - bPending;
    return b.avis.created_at.localeCompare(a.avis.created_at);
  });
}

export function respondManagerAvis(input: RespondManagerAvisInput): Promise<AvisManagerRead> {
  return apiPatch(
    `/candidatures/${String(input.candidatureId)}/avis-manager/${String(input.avisId)}`,
    {
      avis: input.avis,
      commentaire: input.commentaire,
    },
    avisManagerReadSchema,
  );
}

export function fetchOffreSynthese(offreId: number, signal?: AbortSignal): Promise<SyntheseRead> {
  return apiGet(`/offres/${String(offreId)}/synthese`, syntheseReadSchema, { signal });
}

export function fetchOffreDecision(offreId: number, signal?: AbortSignal): Promise<DecisionRead> {
  return apiGet(`/offres/${String(offreId)}/decision`, decisionReadSchema, { signal });
}

export function submitDecisionOpinion(input: SubmitDecisionOpinionInput): Promise<DecisionRead> {
  return apiPost(
    `/offres/${String(input.offreId)}/decision/avis`,
    {
      avis: input.avis,
      candidature_ids: input.candidature_ids,
      motif: input.motif,
    },
    decisionReadSchema,
  );
}

// ---------------------------------------------------------------------------
// Hooks TanStack Query (avec invalidation systématique après mutation)
// ---------------------------------------------------------------------------

export function useDepartments() {
  return useQuery({
    queryKey: demandesKeys.departments,
    queryFn: ({ signal }) => fetchDepartments(signal),
    staleTime: 5 * 60_000,
  });
}

export function useDepartmentDetail(departmentId: number | null) {
  return useQuery({
    queryKey: demandesKeys.departmentDetail(departmentId ?? 0),
    queryFn: ({ signal }) => fetchDepartmentDetail(departmentId ?? 0, signal),
    enabled: departmentId !== null && departmentId > 0,
    staleTime: 5 * 60_000,
  });
}

export function useDemandes(filters: { statut?: DemandeStatus; departmentId?: number } = {}) {
  return useQuery({
    queryKey: demandesKeys.list(filters),
    queryFn: ({ signal }) => fetchDemandes(filters, signal),
  });
}

export function useDemandeDetail(demandeId: number | null) {
  return useQuery({
    queryKey: demandesKeys.detail(demandeId ?? 0),
    queryFn: ({ signal }) => fetchDemandeDetail(demandeId ?? 0, signal),
    enabled: demandeId !== null && demandeId > 0,
  });
}

export function useCreateDemande() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (payload: CreateDemandePayload) => createDemande(payload),
    onSuccess: async (created) => {
      queryClient.setQueryData(demandesKeys.detail(created.id), created);
      await queryClient.invalidateQueries({ queryKey: demandesKeys.all });
    },
  });
}

export function useSubmitDemande() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (demandeId: number) => submitDemande(demandeId),
    onSuccess: async (updated) => {
      queryClient.setQueryData(demandesKeys.detail(updated.id), updated);
      await queryClient.invalidateQueries({ queryKey: demandesKeys.all });
    },
  });
}

export function useRespondPrecisions() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({
      demandeId,
      payload,
    }: {
      demandeId: number;
      payload: RespondPrecisionsPayload;
    }) => respondDemandePrecisions(demandeId, payload),
    onSuccess: async (updated) => {
      queryClient.setQueryData(demandesKeys.detail(updated.id), updated);
      await queryClient.invalidateQueries({ queryKey: demandesKeys.all });
    },
  });
}

export function useManagerOffres() {
  return useQuery({
    queryKey: demandesKeys.offres,
    queryFn: ({ signal }) => fetchManagerOffres(signal),
  });
}

export function useManagerAvis(
  offres: ReadonlyArray<{ id: number; intitule_courant: string }>,
  focusedCandidatureId?: number,
) {
  const offreIds = offres.map((o) => o.id);
  return useQuery({
    queryKey: demandesKeys.managerAvis(offreIds, focusedCandidatureId),
    queryFn: ({ signal }) => fetchManagerAvisList(offres, focusedCandidatureId, signal),
    enabled: offres.length > 0 || focusedCandidatureId !== undefined,
  });
}

export function useRespondManagerAvis() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (input: RespondManagerAvisInput) => respondManagerAvis(input),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ['demandes', 'manager-avis'] });
      await queryClient.invalidateQueries({ queryKey: ['candidatures'] });
    },
  });
}

export function useOffreSynthese(offreId: number | null) {
  return useQuery({
    queryKey: demandesKeys.synthese(offreId ?? 0),
    queryFn: ({ signal }) => fetchOffreSynthese(offreId ?? 0, signal),
    enabled: offreId !== null && offreId > 0,
    retry: false,
  });
}

export function useOffreDecision(offreId: number | null) {
  return useQuery({
    queryKey: demandesKeys.decision(offreId ?? 0),
    queryFn: ({ signal }) => fetchOffreDecision(offreId ?? 0, signal),
    enabled: offreId !== null && offreId > 0,
    retry: false,
  });
}

export function useSubmitDecisionOpinion() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (input: SubmitDecisionOpinionInput) => submitDecisionOpinion(input),
    onSuccess: async (updated, variables) => {
      queryClient.setQueryData(demandesKeys.decision(variables.offreId), updated);
      await queryClient.invalidateQueries({
        queryKey: demandesKeys.decision(variables.offreId),
      });
      await queryClient.invalidateQueries({
        queryKey: demandesKeys.synthese(variables.offreId),
      });
      await queryClient.invalidateQueries({ queryKey: demandesKeys.offres });
    },
  });
}
