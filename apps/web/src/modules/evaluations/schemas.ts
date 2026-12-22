import { z } from 'zod';

const nullableNumericSchema = z.union([z.number(), z.string(), z.null()]).transform((value) => {
  if (value === null) return null;
  const parsed = typeof value === 'number' ? value : Number(value);
  return Number.isFinite(parsed) ? parsed : null;
});

export const statutEvaluationSchema = z.enum(['BROUILLON', 'SOUMISE']);
export type StatutEvaluation = z.infer<typeof statutEvaluationSchema>;

export const recommandationEvaluationSchema = z.enum(['favorable', 'reserve', 'defavorable']);
export type RecommandationEvaluation = z.infer<typeof recommandationEvaluationSchema>;

export const evaluationNoteReadSchema = z.object({
  critere_id: z.number().int(),
  critere_libelle: z.string().nullable().optional(),
  categorie: z.string().nullable().optional(),
  poids: nullableNumericSchema.optional().default(null),
  rang: z.number().int().nullable().optional(),
  note: z.number().int().nullable(),
  observation: z.string().default(''),
});
export type EvaluationNoteRead = z.infer<typeof evaluationNoteReadSchema>;

export const evaluationReadSchema = z.object({
  id: z.number().int(),
  entretien_id: z.number().int(),
  candidature_id: z.number().int(),
  offre_id: z.number().int().nullable(),
  evaluator_id: z.number().int(),
  grille_version_id: z.number().int(),
  grille_version_numero: z.number().int().nullable().optional(),
  statut: statutEvaluationSchema,
  appreciation_generale: z.string().nullable(),
  recommandation: recommandationEvaluationSchema.nullable(),
  soumise_le: z.string().nullable(),
  created_at: z.string(),
  updated_at: z.string(),
  assigned_critere_ids: z.array(z.number().int()).default([]),
  notes: z.array(evaluationNoteReadSchema).default([]),
  cv_access_revoked: z.boolean().default(false),
});
export type EvaluationRead = z.infer<typeof evaluationReadSchema>;

export const evaluationNoteInputSchema = z.object({
  critere_id: z.number().int().positive(),
  note: z.number().int().min(1).max(5).nullable(),
  observation: z.string().trim().max(4000),
});
export type EvaluationNoteInput = z.infer<typeof evaluationNoteInputSchema>;

export const evaluationDraftPayloadSchema = z.object({
  notes: z.array(evaluationNoteInputSchema),
  appreciation_generale: z.string().trim().max(5000).nullable(),
  recommandation: recommandationEvaluationSchema.nullable(),
});
export type EvaluationDraftPayload = z.infer<typeof evaluationDraftPayloadSchema>;

/**
 * Validation stricte avant soumission définitive (RG-23) :
 * - Chaque critère assigné doit avoir une note entière 1..5 ET une observation explicite.
 * - L'appréciation générale et la recommandation sont obligatoires.
 */
export const evaluationSubmitPayloadSchema = z
  .object({
    assigned_critere_ids: z.array(z.number().int().positive()),
    notes: z.array(evaluationNoteInputSchema),
    appreciation_generale: z.string().trim().max(5000).nullable(),
    recommandation: recommandationEvaluationSchema.nullable(),
  })
  .superRefine((value, ctx) => {
    const byCritere = new Map<number, EvaluationNoteInput>();
    for (const item of value.notes) {
      byCritere.set(item.critere_id, item);
    }

    const requiredIds =
      value.assigned_critere_ids.length > 0
        ? value.assigned_critere_ids
        : value.notes.map((n) => n.critere_id);

    for (const critereId of requiredIds) {
      const entry = byCritere.get(critereId);
      if (!entry || entry.note === null || entry.note < 1 || entry.note > 5) {
        ctx.addIssue({
          code: 'custom',
          path: ['notes'],
          message: `Renseignez une note comprise entre 1 et 5 pour chaque critère assigné (critère #${String(critereId)} manquant).`,
        });
        return;
      }
      if (entry.observation.trim().length < 3) {
        ctx.addIssue({
          code: 'custom',
          path: ['notes'],
          message: `Une observation explicite est obligatoire pour chaque critère assigné (critère #${String(critereId)}).`,
        });
        return;
      }
    }

    if (!value.appreciation_generale || value.appreciation_generale.trim().length < 3) {
      ctx.addIssue({
        code: 'custom',
        path: ['appreciation_generale'],
        message: 'L’appréciation générale est obligatoire avant soumission.',
      });
    }

    if (value.recommandation === null) {
      ctx.addIssue({
        code: 'custom',
        path: ['recommandation'],
        message:
          'Sélectionnez une recommandation finale (Favorable, Avec réserves ou Défavorable).',
      });
    }
  });
export type EvaluationSubmitPayload = z.infer<typeof evaluationSubmitPayloadSchema>;

export const RECOMMANDATION_LABELS: Readonly<Record<RecommandationEvaluation, string>> = {
  favorable: 'Favorable',
  reserve: 'Avec réserves',
  defavorable: 'Défavorable',
};
