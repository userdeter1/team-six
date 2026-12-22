import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { z } from 'zod';

import { ApiError, apiGet, apiPost } from '@/shared/api/http';

import {
  type ActionApprovalRequest,
  type ActionApprovalResponse,
  type ChatRequest,
  type ChatResponse,
  type FeedbackRequest,
  type FeedbackResponse,
  type RunDetailResponse,
  actionApprovalResponseSchema,
  chatResponseSchema,
  feedbackResponseSchema,
  openPanelDirectiveSchema,
  runDetailResponseSchema,
} from './schemas';

export const conversationSummarySchema = z.object({
  id: z.number().int(),
  thread_id: z.string(),
  title: z.string(),
  updated_at: z.string(),
  created_at: z.string(),
  message_count: z.number().int(),
});

export const conversationListSchema = z.object({
  items: z.array(conversationSummarySchema),
  total: z.number().int(),
});

export const conversationMessageSchema = z.object({
  id: z.number().int(),
  role_message: z.string(),
  assistant: z.string().nullable().optional(),
  run_id: z.string().nullable().optional(),
  content_text: z.string(),
  ui_blocks: z.array(z.unknown()).default([]),
  open_panel: openPanelDirectiveSchema.nullable().optional(),
  status: z.string().nullable().optional(),
  created_at: z.string(),
});

export const conversationDetailSchema = z.object({
  id: z.number().int(),
  thread_id: z.string(),
  title: z.string(),
  created_at: z.string(),
  updated_at: z.string(),
  messages: z.array(conversationMessageSchema),
});

export type ConversationListResponse = z.infer<typeof conversationListSchema>;
export type ConversationDetailResponse = z.infer<typeof conversationDetailSchema>;

export function fetchUserConversations(signal?: AbortSignal): Promise<ConversationListResponse> {
  return apiGet('/assistant/conversations?limit=30', conversationListSchema, { signal });
}

export function fetchConversationDetail(
  conversationId: number,
  signal?: AbortSignal,
): Promise<ConversationDetailResponse> {
  return apiGet(`/assistant/conversations/${String(conversationId)}`, conversationDetailSchema, {
    signal,
  });
}

export const assistantQueryKeys = {
  runDetail: (runId: string) => ['assistant', 'runs', runId] as const,
};

export function sendChatMessage(payload: ChatRequest): Promise<ChatResponse> {
  return apiPost('/assistant/chat', payload, chatResponseSchema);
}

/**
 * Exécute `POST /api/assistant/actions/{action_id}/approve`.
 * Sur 409 Conflict ou 404 Not Found, le backend renvoie un `detail` structuré
 * compatible `ActionApprovalResponse` que l'on parse proprement.
 */
export async function submitActionApproval(
  actionId: string,
  payload: ActionApprovalRequest,
): Promise<ActionApprovalResponse> {
  try {
    return await apiPost(
      `/assistant/actions/${encodeURIComponent(actionId)}/approve`,
      payload,
      actionApprovalResponseSchema,
    );
  } catch (error: unknown) {
    if (error instanceof ApiError && (error.status === 409 || error.status === 404)) {
      const body = error.body;
      if (typeof body === 'object' && body !== null && 'detail' in body) {
        const parsedDetail = actionApprovalResponseSchema.safeParse(
          (body as { detail?: unknown }).detail,
        );
        if (parsedDetail.success) {
          return parsedDetail.data;
        }
      }
    }
    throw error;
  }
}

export function fetchRunDetail(runId: string, signal?: AbortSignal): Promise<RunDetailResponse> {
  return apiGet(`/assistant/runs/${encodeURIComponent(runId)}`, runDetailResponseSchema, {
    signal,
  });
}

export function submitAssistantFeedback(payload: FeedbackRequest): Promise<FeedbackResponse> {
  return apiPost('/assistant/feedback', payload, feedbackResponseSchema);
}

export function useAssistantChatMutation() {
  return useMutation({
    mutationFn: (payload: ChatRequest) => sendChatMessage(payload),
  });
}

export function useApproveActionMutation() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ actionId, payload }: { actionId: string; payload: ActionApprovalRequest }) =>
      submitActionApproval(actionId, payload),
    onSuccess: (response) => {
      if (response.status === 'CONFIRMEE') {
        void queryClient.invalidateQueries({
          predicate: (query) => {
            const root = query.queryKey[0];
            return root !== 'auth' && root !== 'health';
          },
        });
      }
    },
  });
}

export function useRunDetailQuery(runId: string | null, enabled = false) {
  return useQuery({
    queryKey: assistantQueryKeys.runDetail(runId ?? ''),
    queryFn: ({ signal }) => fetchRunDetail(runId ?? '', signal),
    enabled: Boolean(runId) && enabled,
    staleTime: 60_000,
  });
}

export function useAssistantFeedbackMutation() {
  return useMutation({
    mutationFn: (payload: FeedbackRequest) => submitAssistantFeedback(payload),
  });
}
