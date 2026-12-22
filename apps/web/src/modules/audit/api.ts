import { useQuery } from '@tanstack/react-query';

import { apiGet } from '@/shared/api/http';

import {
  type AuditTimelineResponse,
  type TimelineSortOrder,
  auditTimelineResponseSchema,
} from './schemas';

export interface AuditTimelineFilters {
  demandeId?: number | null;
  offreId?: number | null;
  entityType?: string;
  actorRole?: string;
  action?: string;
  viaIa?: boolean | null;
  order?: TimelineSortOrder;
  limit?: number;
  offset?: number;
}

export const auditKeys = {
  all: ['audit'] as const,
  timeline: (filters: AuditTimelineFilters) => ['audit', 'timeline', filters] as const,
};

function buildAuditQueryString(filters: AuditTimelineFilters): string {
  const params = new URLSearchParams();
  if (filters.demandeId !== undefined && filters.demandeId !== null) {
    params.set('demande_id', String(filters.demandeId));
  }
  if (filters.offreId !== undefined && filters.offreId !== null) {
    params.set('offre_id', String(filters.offreId));
  }
  if (filters.entityType && filters.entityType.trim().length > 0) {
    params.set('entity_type', filters.entityType.trim());
  }
  if (filters.actorRole && filters.actorRole.trim().length > 0) {
    params.set('actor_role', filters.actorRole.trim());
  }
  if (filters.action && filters.action.trim().length > 0) {
    params.set('action', filters.action.trim());
  }
  if (filters.viaIa !== undefined && filters.viaIa !== null) {
    params.set('via_ia', String(filters.viaIa));
  }
  params.set('order', filters.order ?? 'desc');
  params.set('limit', String(filters.limit ?? 30));
  if (filters.offset && filters.offset > 0) {
    params.set('offset', String(filters.offset));
  }
  const qs = params.toString();
  return qs ? `?${qs}` : '';
}

export function fetchAuditTimeline(
  filters: AuditTimelineFilters = {},
  signal?: AbortSignal,
): Promise<AuditTimelineResponse> {
  return apiGet(`/audit/timeline${buildAuditQueryString(filters)}`, auditTimelineResponseSchema, {
    signal,
  });
}

export function useAuditTimelineQuery(filters: AuditTimelineFilters) {
  return useQuery({
    queryKey: auditKeys.timeline(filters),
    queryFn: ({ signal }) => fetchAuditTimeline(filters, signal),
    staleTime: 10_000,
  });
}
