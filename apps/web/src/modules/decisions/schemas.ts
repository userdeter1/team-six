import { z } from 'zod';

const numericSchema = z
  .union([z.number(), z.string()])
  .transform((value) => (typeof value === 'number' ? value : Number(value)))
  .refine((value) => Number.isFinite(value), 'Valeur numérique invalide.');

export const decisionStatusSchema = z.enum([
  'EN_DECISION_FINALE',
  'DESACCORD_A_ARBITRER',
  'CLOTUREE_RETENUE',
  'CLOTUREE_SANS_SUITE',
]);
export type DecisionStatus = z.infer<typeof decisionStatusSchema>;

export const decisionModeSchema = z.enum(['DOUBLE_VALIDATION', 'DRH_UNILATERAL_OVERRIDE']);
export type DecisionMode = z.infer<typeof decisionModeSchema>;

export const opinionRoleSchema = z.enum(['drh', 'manager']);
export type OpinionRole = z.infer<typeof opinionRoleSchema>;

export const opinionTypeSchema = z.enum(['RETENIR', 'NE_RETENIR_PERSONNE', 'COMPLEMENT_DEMANDE']);
export type OpinionType = z.infer<typeof opinionTypeSchema>;

export const clotureActionSchema = z.enum([
  'CLOTURER_RETENUE',
  'CLOTURER_SANS_SUITE',
  'DEMANDER_COMPLEMENT',
]);
export type ClotureAction = z.infer<typeof clotureActionSchema>;

export const versionMismatchDetailSchema = z.object({
  grille_version_id: z.number().int(),
  grille_version_numero: z.number().int(),
  candidature_ids: z.array(z.number().int()),
  evaluation_ids: z.array(z.number().int()),
});
export type VersionMismatchDetail = z.infer<typeof versionMismatchDetailSchema>;

export const criterionSummarySchema = z.object({
  critere_id: z.number().int(),
  critere_libelle: z.string(),
  categorie: z.string(),
  poids: numericSchema,
  nb_notes: z.number().int(),
  moyenne: numericSchema,
  note_min: z.number().int(),
  note_max: z.number().int(),
  ecart: z.number().int(),
  divergence_detectee: z.boolean(),
});
export type CriterionSummary = z.infer<typeof criterionSummarySchema>;

export const candidateCriterionScoreSchema = z.object({
  critere_id: z.number().int(),
  critere_libelle: z.string(),
  categorie: z.string(),
  poids: numericSchema,
  moyenne: numericSchema,
  note_min: z.number().int(),
  note_max: z.number().int(),
  ecart: z.number().int(),
});
export type CandidateCriterionScore = z.infer<typeof candidateCriterionScoreSchema>;

export const candidateSummarySchema = z.object({
  candidature_id: z.number().int(),
  candidat_nom: z.string(),
  grille_version_ids: z.array(z.number().int()),
  nb_evaluations: z.number().int(),
  moyenne_globale: numericSchema.nullable(),
  moyenne_ponderee: numericSchema.nullable(),
  recommandations: z.record(z.string(), z.number().int()),
  criteres: z.array(candidateCriterionScoreSchema),
});
export type CandidateSummary = z.infer<typeof candidateSummarySchema>;

export const syntheseReadSchema = z.object({
  offre_id: z.number().int(),
  offre_titre: z.string(),
  nb_postes: z.number().int(),
  offre_statut: z.string(),
  synthese_id: z.number().int().nullable().optional(),
  transmise_le: z.string().nullable().optional(),
  preparee_par: z.number().int().nullable().optional(),
  version_mismatch_detected: z.boolean(),
  versions_comparees: z.array(z.number().int()),
  version_mismatch_details: z.array(versionMismatchDetailSchema),
  nb_evaluations_soumises: z.number().int(),
  entretiens_realises_total: z.number().int(),
  entretiens_sans_grille_ids: z.array(z.number().int()),
  pret_pour_transmission: z.boolean(),
  criteres: z.array(criterionSummarySchema),
  candidats: z.array(candidateSummarySchema),
});
export type SyntheseRead = z.infer<typeof syntheseReadSchema>;

export const decisionOpinionReadSchema = z.object({
  id: z.number().int(),
  decision_id: z.number().int(),
  role: opinionRoleSchema,
  actor_id: z.number().int(),
  revision_number: z.number().int(),
  avis: opinionTypeSchema,
  candidature_ids: z.array(z.number().int()),
  motif: z.string().nullable(),
  created_at: z.string(),
});
export type DecisionOpinionRead = z.infer<typeof decisionOpinionReadSchema>;

export const decisionReadSchema = z.object({
  id: z.number().int(),
  offre_id: z.number().int(),
  statut: decisionStatusSchema,
  decision_mode: decisionModeSchema.nullable(),
  candidature_ids_retenues: z.array(z.number().int()),
  motif_arbitrage: z.string().nullable(),
  cloturee_par: z.number().int().nullable(),
  cloturee_le: z.string().nullable(),
  created_at: z.string(),
  aligned: z.boolean(),
  closure_ready_double_validation: z.boolean(),
  opinions: z.array(decisionOpinionReadSchema),
});
export type DecisionRead = z.infer<typeof decisionReadSchema>;

export const clotureDecisionResponseSchema = z.object({
  decision: decisionReadSchema,
  offre_statut: z.string(),
  candidatures_retenues_ids: z.array(z.number().int()),
  candidatures_non_retenues_ids: z.array(z.number().int()),
  acces_evaluateurs_revoques: z.number().int(),
  notifications_envoyees: z.number().int(),
});
export type ClotureDecisionResponse = z.infer<typeof clotureDecisionResponseSchema>;

export const avisDecisionPayloadSchema = z
  .object({
    avis: opinionTypeSchema,
    candidature_ids: z.array(z.number().int().positive()).default([]),
    motif: z.string().trim().max(2000).nullable().optional(),
    isRevision: z.boolean().optional().default(false),
  })
  .superRefine((value, ctx) => {
    if (value.avis === 'RETENIR' && value.candidature_ids.length === 0) {
      ctx.addIssue({
        code: 'custom',
        path: ['candidature_ids'],
        message: 'Sélectionnez au moins un candidat à retenir.',
      });
    }
    const motifRequired =
      value.isRevision ||
      value.avis === 'NE_RETENIR_PERSONNE' ||
      value.avis === 'COMPLEMENT_DEMANDE';
    if (motifRequired && (!value.motif || value.motif.trim().length < 3)) {
      ctx.addIssue({
        code: 'custom',
        path: ['motif'],
        message: value.isRevision
          ? 'Un motif obligatoire est requis pour toute révision d’avis (au moins 3 caractères).'
          : 'Un motif explicite est obligatoire pour cet avis (au moins 3 caractères).',
      });
    }
  });
export type AvisDecisionPayload = z.infer<typeof avisDecisionPayloadSchema>;

export const clotureDecisionPayloadSchema = z
  .object({
    action: clotureActionSchema,
    decision_mode: decisionModeSchema.nullable().optional(),
    candidature_ids_retenues: z.array(z.number().int().positive()).default([]),
    motif_arbitrage: z.string().trim().max(2000).nullable().optional(),
  })
  .superRefine((value, ctx) => {
    if (value.action === 'CLOTURER_RETENUE' && value.candidature_ids_retenues.length === 0) {
      ctx.addIssue({
        code: 'custom',
        path: ['candidature_ids_retenues'],
        message: 'Sélectionnez au moins un candidat retenu avant de clôturer.',
      });
    }
    if (
      value.decision_mode === 'DRH_UNILATERAL_OVERRIDE' &&
      (!value.motif_arbitrage || value.motif_arbitrage.trim().length < 3)
    ) {
      ctx.addIssue({
        code: 'custom',
        path: ['motif_arbitrage'],
        message:
          'Le motif d’arbitrage DRH (DRH_UNILATERAL_OVERRIDE) est obligatoire (au moins 3 caractères).',
      });
    }
    if (
      value.action === 'DEMANDER_COMPLEMENT' &&
      (!value.motif_arbitrage || value.motif_arbitrage.trim().length < 3)
    ) {
      ctx.addIssue({
        code: 'custom',
        path: ['motif_arbitrage'],
        message: 'Précisez le complément d’évaluation attendu (au moins 3 caractères).',
      });
    }
  });
export type ClotureDecisionPayload = z.infer<typeof clotureDecisionPayloadSchema>;

export const syntheseTransmettreResponseSchema = z.object({
  synthese_id: z.number().int(),
  decision_id: z.number().int(),
  offre_id: z.number().int(),
  offre_statut: z.string(),
  decision_statut: decisionStatusSchema,
  version_mismatch_detected: z.boolean(),
  versions_comparees: z.array(z.number().int()),
  transmise_le: z.string(),
});
export type SyntheseTransmettreResponse = z.infer<typeof syntheseTransmettreResponseSchema>;

export const OPINION_TYPE_LABELS: Readonly<Record<OpinionType, string>> = {
  RETENIR: 'Retenir',
  NE_RETENIR_PERSONNE: 'Ne retenir personne',
  COMPLEMENT_DEMANDE: 'Complément d’évaluation demandé',
};

export const DECISION_MODE_LABELS: Readonly<Record<DecisionMode, string>> = {
  DOUBLE_VALIDATION: 'Double validation (DRH + Manager)',
  DRH_UNILATERAL_OVERRIDE: 'Arbitrage unilatéral DRH',
};
