import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';

import { apiGet, apiPost, apiPut } from '@/shared/api/http';

import {
  type EvaluationDraftPayload,
  type EvaluationRead,
  type EvaluationSubmitPayload,
  evaluationDraftPayloadSchema,
  evaluationReadSchema,
  evaluationSubmitPayloadSchema,
} from './schemas';

export const evaluationsKeys = {
  all: ['evaluations'] as const,
  mine: (entretienId: number) => ['evaluations', 'mine', entretienId] as const,
};

export function fetchMyEvaluation(
  entretienId: number,
  signal?: AbortSignal,
): Promise<EvaluationRead> {
  return apiGet(`/entretiens/${String(entretienId)}/evaluation`, evaluationReadSchema, { signal });
}

export function putEvaluationDraft(
  entretienId: number,
  payload: EvaluationDraftPayload,
): Promise<EvaluationRead> {
  const validated = evaluationDraftPayloadSchema.parse(payload);
  return apiPut(
    `/entretiens/${String(entretienId)}/evaluation`,
    {
      notes: validated.notes,
      appreciation_generale: validated.appreciation_generale || null,
      recommandation: validated.recommandation,
      via_ia: false,
    },
    evaluationReadSchema,
  );
}

export function postSubmitEvaluation(
  entretienId: number,
  payload: EvaluationSubmitPayload,
): Promise<EvaluationRead> {
  const validated = evaluationSubmitPayloadSchema.parse(payload);
  return apiPost(
    `/entretiens/${String(entretienId)}/evaluation/soumettre`,
    {
      notes: validated.notes,
      appreciation_generale: validated.appreciation_generale,
      recommandation: validated.recommandation,
    },
    evaluationReadSchema,
  );
}

export function useMyEvaluationQuery(entretienId: number | null) {
  return useQuery({
    queryKey: evaluationsKeys.mine(entretienId ?? 0),
    queryFn: ({ signal }) => {
      if (entretienId === null) {
        return Promise.reject(new Error('Identifiant d’entretien manquant.'));
      }
      return fetchMyEvaluation(entretienId, signal);
    },
    enabled: entretienId !== null,
    staleTime: 10_000,
  });
}

export function useSaveEvaluationDraftMutation(entretienId: number) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (payload: EvaluationDraftPayload) => putEvaluationDraft(entretienId, payload),
    onSuccess: (updated) => {
      queryClient.setQueryData(evaluationsKeys.mine(updated.entretien_id), updated);
      void queryClient.invalidateQueries({ queryKey: ['entretiens'] });
    },
  });
}

export function useSubmitEvaluationMutation(entretienId: number) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (payload: EvaluationSubmitPayload) => postSubmitEvaluation(entretienId, payload),
    onSuccess: (updated) => {
      queryClient.setQueryData(evaluationsKeys.mine(updated.entretien_id), updated);
      void queryClient.invalidateQueries({ queryKey: ['entretiens'] });
      void queryClient.invalidateQueries({ queryKey: ['documents'] });
      void queryClient.invalidateQueries({ queryKey: ['decisions'] });
    },
  });
}
