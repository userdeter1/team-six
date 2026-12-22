import { z } from 'zod';

export const auditDecisionModeSchema = z.enum(['DOUBLE_VALIDATION', 'DRH_UNILATERAL_OVERRIDE']);
export type AuditDecisionMode = z.infer<typeof auditDecisionModeSchema>;

export const timelineSortOrderSchema = z.enum(['asc', 'desc']);
export type TimelineSortOrder = z.infer<typeof timelineSortOrderSchema>;

export const auditLogReadSchema = z.object({
  id: z.number().int(),
  demande_id: z.number().int().nullable(),
  offre_id: z.number().int().nullable(),
  entity_type: z.string(),
  entity_id: z.number().int(),
  action: z.string(),
  actor_id: z.number().int(),
  actor_role: z.string(),
  old_status: z.string().nullable(),
  new_status: z.string().nullable(),
  decision_mode: auditDecisionModeSchema.nullable(),
  motif: z.string().nullable(),
  fiche_version_id: z.number().int().nullable(),
  via_ia: z.boolean(),
  metadata_json: z.record(z.string(), z.unknown()).default({}),
  created_at: z.string(),
});
export type AuditLogRead = z.infer<typeof auditLogReadSchema>;

export const auditTimelineResponseSchema = z.object({
  items: z.array(auditLogReadSchema),
  total: z.number().int(),
  limit: z.number().int(),
  offset: z.number().int(),
  order: timelineSortOrderSchema,
});
export type AuditTimelineResponse = z.infer<typeof auditTimelineResponseSchema>;

export const ACTOR_ROLE_LABELS: Readonly<Record<string, string>> = {
  drh: 'DRH',
  manager: 'Manager',
  recruteur: 'Recruteur',
  evaluateur_interne: 'Évaluateur interne',
  evaluateur: 'Évaluateur opérationnel',
  candidat: 'Candidat',
  system: 'Système',
};

export const AUDIT_ACTION_LABELS: Readonly<Record<string, string>> = {
  'demande.created': 'Demande créée',
  'demande.submitted': 'Demande soumise au DRH',
  'demande.validated': 'Demande validée (fiche figée)',
  'demande.precision_requested': 'Précisions demandées par la DRH',
  'demande.precision_answered': 'Précisions transmises par le manager',
  'demande.refused': 'Demande refusée',
  'demande.version_created': 'Nouvelle version de fiche créée',
  'offre.created': 'Offre préparée',
  'offre.version_created': 'Nouvelle version d’offre créée',
  'strategie.proposed': 'Stratégie de diffusion proposée',
  'strategie.validated': 'Stratégie validée par la DRH',
  'strategie.revision_requested': 'Révision de stratégie demandée',
  'candidature.submitted': 'Candidature déposée',
  'candidature.preselected': 'Candidature présélectionnée',
  'candidature.rejected': 'Candidature écartée',
  'entretien.scheduled': 'Entretien planifié',
  'evaluation.submitted': 'Grille d’évaluation soumise',
  'synthese.transmitted': 'Synthèse comparative transmise',
  'decision.opinion_submitted': 'Avis de décision enregistré',
  'decision.disagreement_flagged': 'Désaccord DRH / Manager constaté',
  'decision.closed': 'Décision finale clôturée',
  'decision.complement_requested': 'Complément d’évaluation demandé',
  'document.access_denied': 'Accès document refusé (403)',
  'access.revoked': 'Accès évaluateur révoqué',
};

export function formatAuditAction(action: string): string {
  return AUDIT_ACTION_LABELS[action] ?? action;
}

export function formatActorRole(role: string): string {
  return ACTOR_ROLE_LABELS[role] ?? role;
}
