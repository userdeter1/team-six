import { z } from 'zod';

const nullableNumericSchema = z.union([z.number(), z.string(), z.null()]).transform((value) => {
  if (value === null) return null;
  const parsed = typeof value === 'number' ? value : Number(value);
  return Number.isFinite(parsed) ? parsed : null;
});

export const statutCandidatureSchema = z.enum([
  'RECUE',
  'EN_ANALYSE',
  'PRESELECTIONNEE',
  'ECARTEE',
  'ENTRETIEN_PLANIFIE',
  'REPORT_A_TRAITER',
  'REPROGRAMME',
  'EVALUEE',
  'EN_DECISION',
  'RETENUE',
  'NON_RETENUE',
]);
export type StatutCandidature = z.infer<typeof statutCandidatureSchema>;

export const canalSourceSchema = z.enum([
  'interne',
  'plateforme',
  'reseau_pro',
  'cabinet',
  'spontanee',
]);
export type CanalSource = z.infer<typeof canalSourceSchema>;

export const candidatureSortFieldSchema = z.enum([
  'score_total',
  'score_indispensables',
  'recue_le',
]);
export type CandidatureSortField = z.infer<typeof candidatureSortFieldSchema>;

export const valeurAvisManagerSchema = z.enum(['FAVORABLE', 'RESERVES', 'DEFAVORABLE']);
export type ValeurAvisManager = z.infer<typeof valeurAvisManagerSchema>;

export const candidatSummaryReadSchema = z.object({
  id: z.number().int(),
  email: z.string(),
  nom: z.string(),
  prenom: z.string(),
  telephone: z.string().nullable().optional(),
});
export type CandidatSummaryRead = z.infer<typeof candidatSummaryReadSchema>;

export const motifReadSchema = z.object({
  id: z.number().int(),
  code: z.string(),
  libelle: z.string(),
  applicable_a: z.string(),
});
export type MotifRead = z.infer<typeof motifReadSchema>;

export const candidatureListItemReadSchema = z.object({
  id: z.number().int(),
  offre_id: z.number().int(),
  candidat: candidatSummaryReadSchema,
  canal_source: canalSourceSchema,
  statut: statutCandidatureSchema,
  pieces_manquantes: z.array(z.string()).default([]),
  score_indispensables: nullableNumericSchema.optional().default(null),
  score_formables: nullableNumericSchema.optional().default(null),
  score_total: nullableNumericSchema.optional().default(null),
  recue_le: z.string(),
});
export type CandidatureListItemRead = z.infer<typeof candidatureListItemReadSchema>;

export const candidaturePageReadSchema = z.object({
  items: z.array(candidatureListItemReadSchema),
  total: z.number().int(),
  page: z.number().int(),
  page_size: z.number().int(),
  total_pages: z.number().int(),
  counts_by_statut: z.record(z.string(), z.number().int()).default({}),
});
export type CandidaturePageRead = z.infer<typeof candidaturePageReadSchema>;

export const candidatureTransitionReadSchema = z.object({
  id: z.number().int(),
  candidature_id: z.number().int(),
  de: statutCandidatureSchema.nullable().optional(),
  vers: statutCandidatureSchema,
  motif_id: z.number().int().nullable().optional(),
  commentaire: z.string().nullable().optional(),
  actor_id: z.number().int().nullable().optional(),
  via_ia: z.boolean().default(false),
  created_at: z.string(),
});
export type CandidatureTransitionRead = z.infer<typeof candidatureTransitionReadSchema>;

export const avisManagerReadSchema = z.object({
  id: z.number().int(),
  candidature_id: z.number().int(),
  demande_par: z.number().int(),
  question: z.string(),
  avis: valeurAvisManagerSchema.nullable().optional(),
  commentaire: z.string().nullable().optional(),
  repondu_le: z.string().nullable().optional(),
  created_at: z.string(),
});
export type AvisManagerRead = z.infer<typeof avisManagerReadSchema>;

export const candidatureDetailReadSchema = candidatureListItemReadSchema.extend({
  transitions: z.array(candidatureTransitionReadSchema).default([]),
  avis_manager: z.array(avisManagerReadSchema).default([]),
});
export type CandidatureDetailRead = z.infer<typeof candidatureDetailReadSchema>;

export const rejectCandidaturePayloadSchema = z
  .object({
    motif_id: z.number().int().positive().nullable().optional(),
    motif_explicite: z.string().trim().max(500).nullable().optional(),
    commentaire: z.string().trim().max(2000).nullable().optional(),
  })
  .superRefine((value, ctx) => {
    const hasMotifId = value.motif_id !== null && value.motif_id !== undefined;
    const hasMotifText = Boolean(value.motif_explicite && value.motif_explicite.trim().length >= 3);
    if (!hasMotifId && !hasMotifText) {
      ctx.addIssue({
        code: 'custom',
        path: ['motif_explicite'],
        message:
          'Sélectionnez un motif de référence ou saisissez un motif explicite (min. 3 caractères).',
      });
    }
  });
export type RejectCandidaturePayload = z.infer<typeof rejectCandidaturePayloadSchema>;

export const avisManagerCreatePayloadSchema = z.object({
  question: z
    .string()
    .trim()
    .min(3, 'Votre question au manager doit contenir au moins 3 caractères.')
    .max(2000),
});
export type AvisManagerCreatePayload = z.infer<typeof avisManagerCreatePayloadSchema>;

export const CANAL_SOURCE_LABELS: Readonly<Record<CanalSource, string>> = {
  interne: 'Diffusion interne',
  plateforme: 'Plateforme d’emploi',
  reseau_pro: 'Réseaux pro',
  cabinet: 'Cabinet spécialisé',
  spontanee: 'Candidature spontanée',
};

export const CANDIDATURE_STATUT_FILTER_OPTIONS: ReadonlyArray<{
  value: StatutCandidature;
  label: string;
}> = [
  { value: 'RECUE', label: 'Reçue' },
  { value: 'EN_ANALYSE', label: 'En analyse' },
  { value: 'PRESELECTIONNEE', label: 'Présélectionnée' },
  { value: 'ENTRETIEN_PLANIFIE', label: 'Entretien planifié' },
  { value: 'EVALUEE', label: 'Évaluée' },
  { value: 'ECARTEE', label: 'Écartée' },
  { value: 'RETENUE', label: 'Retenue' },
  { value: 'NON_RETENUE', label: 'Non retenue' },
];
