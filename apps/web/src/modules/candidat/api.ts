import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';

import { apiGet, apiPost } from '@/shared/api/http';

import {
  type CandidateResponsePayload,
  type CandidateSlotTokenContextRead,
  type EntretienListRead,
  type EntretienRead,
  type MeCandidaturePageRead,
  type NotificationListRead,
  candidateResponsePayloadSchema,
  candidateSlotTokenContextReadSchema,
  entretienListReadSchema,
  entretienReadSchema,
  meCandidaturePageReadSchema,
  notificationListReadSchema,
} from './schemas';

export const candidatKeys = {
  all: ['candidat'] as const,
  candidatures: ['candidat', 'candidatures'] as const,
  entretiens: ['candidat', 'entretiens'] as const,
  notifications: ['candidat', 'notifications'] as const,
  slotToken: (token: string) => ['candidat', 'slot-token', token] as const,
};

export function fetchMyCandidatures(signal?: AbortSignal): Promise<MeCandidaturePageRead> {
  return apiGet('/me/candidatures?page=1&page_size=50', meCandidaturePageReadSchema, { signal });
}

export function fetchMyEntretiens(signal?: AbortSignal): Promise<EntretienListRead> {
  return apiGet('/entretiens?limit=50', entretienListReadSchema, { signal });
}

export function fetchMyNotifications(signal?: AbortSignal): Promise<NotificationListRead> {
  return apiGet('/notifications/me?limit=50', notificationListReadSchema, { signal });
}

export function fetchEntretienBySlotToken(
  token: string,
  signal?: AbortSignal,
): Promise<CandidateSlotTokenContextRead> {
  return apiGet(
    `/entretiens/slot-token/${encodeURIComponent(token)}`,
    candidateSlotTokenContextReadSchema,
    {
      signal,
      skipAuth: true,
      skipRefresh: true,
    },
  );
}

export function postCandidateInterviewResponse(
  entretienId: number,
  payload: CandidateResponsePayload,
): Promise<EntretienRead> {
  const validated = candidateResponsePayloadSchema.parse(payload);
  const body: Record<string, unknown> = {
    action: validated.action,
  };
  if (validated.proposed_slot_id !== undefined && validated.proposed_slot_id !== null) {
    body.proposed_slot_id = validated.proposed_slot_id;
  }
  if (validated.token && validated.token.length > 0) {
    body.token = validated.token;
  }
  if (validated.commentaire && validated.commentaire.length > 0) {
    body.commentaire = validated.commentaire;
  }

  const useTokenOnly = Boolean(validated.token);
  return apiPost(`/entretiens/${String(entretienId)}/candidat-reponse`, body, entretienReadSchema, {
    skipAuth: useTokenOnly,
    skipRefresh: useTokenOnly,
  });
}

export function useMyCandidaturesQuery(enabled = true) {
  return useQuery({
    queryKey: candidatKeys.candidatures,
    queryFn: ({ signal }) => fetchMyCandidatures(signal),
    enabled,
    staleTime: 15_000,
  });
}

export function useMyEntretiensQuery(enabled = true) {
  return useQuery({
    queryKey: candidatKeys.entretiens,
    queryFn: ({ signal }) => fetchMyEntretiens(signal),
    enabled,
    staleTime: 10_000,
  });
}

export function useMyNotificationsQuery(enabled = true) {
  return useQuery({
    queryKey: candidatKeys.notifications,
    queryFn: ({ signal }) => fetchMyNotifications(signal),
    enabled,
    staleTime: 15_000,
  });
}

export function useSlotTokenEntretienQuery(token: string | null) {
  return useQuery({
    queryKey: candidatKeys.slotToken(token ?? ''),
    queryFn: ({ signal }) => {
      if (!token) {
        return Promise.reject(new Error('Lien de sélection incomplet.'));
      }
      return fetchEntretienBySlotToken(token, signal);
    },
    enabled: Boolean(token),
    retry: false,
    staleTime: 0,
  });
}

export function useCandidateInterviewResponseMutation(entretienId: number) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (payload: CandidateResponsePayload) =>
      postCandidateInterviewResponse(entretienId, payload),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: candidatKeys.candidatures });
      void queryClient.invalidateQueries({ queryKey: candidatKeys.entretiens });
      void queryClient.invalidateQueries({ queryKey: candidatKeys.notifications });
    },
  });
}
