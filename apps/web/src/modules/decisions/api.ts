import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';

import { apiGet, apiPost } from '@/shared/api/http';

import {
  type AvisDecisionPayload,
  type ClotureDecisionPayload,
  type ClotureDecisionResponse,
  type DecisionRead,
  type SyntheseRead,
  type SyntheseTransmettreResponse,
  avisDecisionPayloadSchema,
  clotureDecisionPayloadSchema,
  clotureDecisionResponseSchema,
  decisionReadSchema,
  syntheseReadSchema,
  syntheseTransmettreResponseSchema,
} from './schemas';

export const decisionsKeys = {
  all: ['decisions'] as const,
  synthese: (offreId: number) => ['decisions', 'synthese', offreId] as const,
  detail: (offreId: number) => ['decisions', 'detail', offreId] as const,
};

export function fetchSynthese(offreId: number, signal?: AbortSignal): Promise<SyntheseRead> {
  return apiGet(`/offres/${String(offreId)}/synthese`, syntheseReadSchema, { signal });
}

export function fetchDecision(offreId: number, signal?: AbortSignal): Promise<DecisionRead> {
  return apiGet(`/offres/${String(offreId)}/decision`, decisionReadSchema, { signal });
}

export function postDecisionAvis(
  offreId: number,
  payload: AvisDecisionPayload,
): Promise<DecisionRead> {
  const validated = avisDecisionPayloadSchema.parse(payload);
  return apiPost(
    `/offres/${String(offreId)}/decision/avis`,
    {
      avis: validated.avis,
      candidature_ids: validated.avis === 'RETENIR' ? validated.candidature_ids : [],
      motif: validated.motif && validated.motif.length > 0 ? validated.motif : null,
    },
    decisionReadSchema,
  );
}

export function postDecisionCloturer(
  offreId: number,
  payload: ClotureDecisionPayload,
): Promise<ClotureDecisionResponse> {
  const validated = clotureDecisionPayloadSchema.parse(payload);
  return apiPost(
    `/offres/${String(offreId)}/decision/cloturer`,
    {
      action: validated.action,
      decision_mode: validated.decision_mode ?? null,
      candidature_ids_retenues:
        validated.action === 'CLOTURER_RETENUE' ? validated.candidature_ids_retenues : [],
      motif_arbitrage:
        validated.motif_arbitrage && validated.motif_arbitrage.length > 0
          ? validated.motif_arbitrage
          : null,
    },
    clotureDecisionResponseSchema,
  );
}

export function useSyntheseQuery(offreId: number | null) {
  return useQuery({
    queryKey: decisionsKeys.synthese(offreId ?? 0),
    queryFn: ({ signal }) => {
      if (offreId === null) {
        return Promise.reject(new Error('Identifiant d’offre manquant.'));
      }
      return fetchSynthese(offreId, signal);
    },
    enabled: offreId !== null,
    staleTime: 10_000,
  });
}

export function useDecisionQuery(offreId: number | null) {
  return useQuery({
    queryKey: decisionsKeys.detail(offreId ?? 0),
    queryFn: ({ signal }) => {
      if (offreId === null) {
        return Promise.reject(new Error('Identifiant d’offre manquant.'));
      }
      return fetchDecision(offreId, signal);
    },
    enabled: offreId !== null,
    staleTime: 10_000,
  });
}

export function useSubmitDecisionAvisMutation(offreId: number) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (payload: AvisDecisionPayload) => postDecisionAvis(offreId, payload),
    onSuccess: (updated) => {
      queryClient.setQueryData(decisionsKeys.detail(updated.offre_id), updated);
      void queryClient.invalidateQueries({ queryKey: decisionsKeys.all });
      void queryClient.invalidateQueries({ queryKey: ['offres'] });
      void queryClient.invalidateQueries({ queryKey: ['audit'] });
    },
  });
}

export function postTransmettreSynthese(offreId: number): Promise<SyntheseTransmettreResponse> {
  return apiPost(
    `/offres/${String(offreId)}/synthese/transmettre`,
    {},
    syntheseTransmettreResponseSchema,
  );
}

export function useTransmettreSyntheseMutation(offreId: number) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: () => postTransmettreSynthese(offreId),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: decisionsKeys.all });
      void queryClient.invalidateQueries({ queryKey: ['offres'] });
      void queryClient.invalidateQueries({ queryKey: ['audit'] });
    },
  });
}

export function useCloturerDecisionMutation(offreId: number) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (payload: ClotureDecisionPayload) => postDecisionCloturer(offreId, payload),
    onSuccess: (response) => {
      queryClient.setQueryData(decisionsKeys.detail(response.decision.offre_id), response.decision);
      void queryClient.invalidateQueries({ queryKey: decisionsKeys.all });
      void queryClient.invalidateQueries({ queryKey: ['offres'] });
      void queryClient.invalidateQueries({ queryKey: ['audit'] });
    },
  });
}
