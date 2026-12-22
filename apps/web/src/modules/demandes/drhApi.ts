import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';

import { apiGet, apiPost } from '@/shared/api/http';

import {
  type DemandeDetailRead,
  type DemandeListRead,
  type DemandeStatus,
  type DepartmentListRead,
  type ExaminerDemandePayload,
  demandeDetailReadSchema,
  demandeListReadSchema,
  departmentListReadSchema,
  examinerDemandePayloadSchema,
} from './drhSchemas';

export interface DrhDemandesFilters {
  departmentId?: number | null;
  statut?: DemandeStatus | '';
  limit?: number;
  offset?: number;
}

export const drhDemandesKeys = {
  all: ['demandes'] as const,
  list: (filters: DrhDemandesFilters) => ['demandes', 'list', filters] as const,
  detail: (demandeId: number) => ['demandes', 'detail', demandeId] as const,
  departments: ['organisation', 'departments'] as const,
};

function buildDemandesQueryString(filters: DrhDemandesFilters): string {
  const params = new URLSearchParams();
  if (filters.departmentId !== undefined && filters.departmentId !== null) {
    params.set('department_id', String(filters.departmentId));
  }
  if (filters.statut) {
    params.set('statut', filters.statut);
  }
  params.set('limit', String(filters.limit ?? 50));
  if (filters.offset && filters.offset > 0) {
    params.set('offset', String(filters.offset));
  }
  const qs = params.toString();
  return qs ? `?${qs}` : '';
}

export function fetchDrhDemandes(
  filters: DrhDemandesFilters = {},
  signal?: AbortSignal,
): Promise<DemandeListRead> {
  return apiGet(`/demandes${buildDemandesQueryString(filters)}`, demandeListReadSchema, { signal });
}

export function fetchDrhDemandeDetail(
  demandeId: number,
  signal?: AbortSignal,
): Promise<DemandeDetailRead> {
  return apiGet(`/demandes/${String(demandeId)}`, demandeDetailReadSchema, { signal });
}

export function fetchDepartments(signal?: AbortSignal): Promise<DepartmentListRead> {
  return apiGet('/organisation/departments?limit=100', departmentListReadSchema, { signal });
}

export function postExaminerDemande(
  demandeId: number,
  payload: ExaminerDemandePayload,
): Promise<DemandeDetailRead> {
  const validated = examinerDemandePayloadSchema.parse(payload);
  return apiPost(
    `/demandes/${String(demandeId)}/examiner`,
    {
      decision: validated.decision,
      motif: validated.motif && validated.motif.length > 0 ? validated.motif : null,
      questions: validated.questions.map((item) => ({
        question: item.question,
        champ_vise: item.champ_vise && item.champ_vise.length > 0 ? item.champ_vise : null,
      })),
    },
    demandeDetailReadSchema,
  );
}

export function useDrhDemandesQuery(filters: DrhDemandesFilters) {
  return useQuery({
    queryKey: drhDemandesKeys.list(filters),
    queryFn: ({ signal }) => fetchDrhDemandes(filters, signal),
    staleTime: 15_000,
  });
}

export function useDrhDemandeDetailQuery(demandeId: number | null) {
  return useQuery({
    queryKey: drhDemandesKeys.detail(demandeId ?? 0),
    queryFn: ({ signal }) => {
      if (demandeId === null) {
        return Promise.reject(new Error('Identifiant de demande manquant.'));
      }
      return fetchDrhDemandeDetail(demandeId, signal);
    },
    enabled: demandeId !== null,
    staleTime: 10_000,
  });
}

export function useDepartmentsQuery() {
  return useQuery({
    queryKey: drhDemandesKeys.departments,
    queryFn: ({ signal }) => fetchDepartments(signal),
    staleTime: 60_000,
  });
}

export function useExaminerDemandeMutation(demandeId: number) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (payload: ExaminerDemandePayload) => postExaminerDemande(demandeId, payload),
    onSuccess: (updated) => {
      queryClient.setQueryData(drhDemandesKeys.detail(updated.id), updated);
      void queryClient.invalidateQueries({ queryKey: drhDemandesKeys.all });
      void queryClient.invalidateQueries({ queryKey: ['audit'] });
    },
  });
}
