import { z } from 'zod';

export const typeEntretienSchema = z.enum([
  'rh',
  'technique',
  'manager',
  'test',
  'mise_en_situation',
]);
export type TypeEntretien = z.infer<typeof typeEntretienSchema>;

export const modaliteEntretienSchema = z.enum(['presentiel', 'visio']);
export type ModaliteEntretien = z.infer<typeof modaliteEntretienSchema>;

export const statutEntretienSchema = z.enum([
  'PROPOSE',
  'CONFIRME',
  'REPORT_A_TRAITER',
  'REPROGRAMME',
  'REALISE',
  'ANNULE',
]);
export type StatutEntretien = z.infer<typeof statutEntretienSchema>;

export const statutProposedSlotSchema = z.enum(['PROPOSE', 'ACCEPTE', 'REFUSE', 'EXPIRE']);
export type StatutProposedSlot = z.infer<typeof statutProposedSlotSchema>;

export const evaluationAssignmentStatusSchema = z.enum([
  'ASSIGNEE',
  'EN_COURS',
  'SOUMISE',
  'REVOQUEE',
]);
export type EvaluationAssignmentStatus = z.infer<typeof evaluationAssignmentStatusSchema>;

export const proposedSlotReadSchema = z.object({
  id: z.number().int(),
  entretien_id: z.number().int(),
  debut: z.string(),
  fin: z.string(),
  statut: statutProposedSlotSchema,
  is_primary: z.boolean(),
});
export type ProposedSlotRead = z.infer<typeof proposedSlotReadSchema>;

export const evaluationAssignmentReadSchema = z.object({
  id: z.number().int(),
  entretien_id: z.number().int(),
  evaluator_id: z.number().int(),
  evaluator_nom: z.string().nullable().optional(),
  evaluator_email: z.string().nullable().optional(),
  critere_ids: z.array(z.number().int()).default([]),
  questions_json: z.array(z.record(z.string(), z.unknown())).default([]),
  status: evaluationAssignmentStatusSchema,
});
export type EvaluationAssignmentRead = z.infer<typeof evaluationAssignmentReadSchema>;

export const entretienReadSchema = z.object({
  id: z.number().int(),
  candidature_id: z.number().int(),
  candidat_nom: z.string().nullable().optional(),
  offre_id: z.number().int().nullable(),
  offre_titre: z.string().nullable().optional(),
  offre_version_id: z.number().int(),
  type: typeEntretienSchema,
  duree_minutes: z.number().int(),
  modalite: modaliteEntretienSchema,
  lieu_ou_lien: z.string(),
  debut: z.string(),
  fin: z.string(),
  statut: statutEntretienSchema,
  consignes_candidat: z.string().nullable(),
  commentaire_candidat: z.string().nullable(),
  organise_par: z.number().int(),
  created_at: z.string(),
  proposed_slots: z.array(proposedSlotReadSchema).default([]),
  assignments: z.array(evaluationAssignmentReadSchema).default([]),
});
export type EntretienRead = z.infer<typeof entretienReadSchema>;

export const planifiableCandidatureSchema = z.object({
  candidature_id: z.number().int(),
  offre_id: z.number().int(),
  offre_titre: z.string(),
  candidat_nom: z.string(),
  candidat_email: z.string(),
  statut: z.string(),
});
export type PlanifiableCandidatureRead = z.infer<typeof planifiableCandidatureSchema>;

export const entretienListReadSchema = z.object({
  items: z.array(entretienReadSchema),
  total: z.number().int(),
  limit: z.number().int(),
  offset: z.number().int(),
});
export type EntretienListRead = z.infer<typeof entretienListReadSchema>;

export const availabilitySlotReadSchema = z.object({
  id: z.number().int(),
  user_id: z.number().int(),
  debut: z.string(),
  fin: z.string(),
  disponible: z.boolean(),
  created_at: z.string(),
});
export type AvailabilitySlotRead = z.infer<typeof availabilitySlotReadSchema>;

export const availabilitySlotListReadSchema = z.object({
  items: z.array(availabilitySlotReadSchema),
  total: z.number().int(),
  limit: z.number().int(),
  offset: z.number().int(),
});
export type AvailabilitySlotListRead = z.infer<typeof availabilitySlotListReadSchema>;

export const availabilitySlotCreateSchema = z
  .object({
    debut: z.string().min(1, 'Renseignez une date et heure de début.'),
    fin: z.string().min(1, 'Renseignez une date et heure de fin.'),
    disponible: z.boolean().default(true),
  })
  .superRefine((value, ctx) => {
    const start = new Date(value.debut);
    const end = new Date(value.fin);
    if (Number.isNaN(start.getTime()) || Number.isNaN(end.getTime())) {
      ctx.addIssue({
        code: 'custom',
        path: ['debut'],
        message: 'Format de date/heure invalide.',
      });
      return;
    }
    if (end <= start) {
      ctx.addIssue({
        code: 'custom',
        path: ['fin'],
        message: 'L’heure de fin doit être strictement postérieure à l’heure de début.',
      });
    }
  });
export type AvailabilitySlotCreatePayload = z.infer<typeof availabilitySlotCreateSchema>;

export const desistementCreateSchema = z
  .object({
    debut: z.string().min(1, 'Renseignez le début de votre empêchement.'),
    fin: z.string().min(1, 'Renseignez la fin de votre empêchement.'),
    motif: z
      .string()
      .trim()
      .min(3, 'Le motif du désistement est obligatoire (min. 3 caractères).')
      .max(1000),
  })
  .superRefine((value, ctx) => {
    const start = new Date(value.debut);
    const end = new Date(value.fin);
    if (Number.isNaN(start.getTime()) || Number.isNaN(end.getTime()) || end <= start) {
      ctx.addIssue({
        code: 'custom',
        path: ['fin'],
        message: 'La plage d’empêchement doit avoir une fin postérieure au début.',
      });
    }
  });
export type DesistementCreatePayload = z.infer<typeof desistementCreateSchema>;

export const impactedEntretienReadSchema = z.object({
  entretien_id: z.number().int(),
  candidature_id: z.number().int(),
  offre_id: z.number().int().nullable(),
  debut: z.string(),
  fin: z.string(),
  old_statut: statutEntretienSchema,
  new_statut: statutEntretienSchema,
  critere_ids: z.array(z.number().int()).default([]),
  organise_par: z.number().int(),
});

export const desistementResponseSchema = z.object({
  evaluator_id: z.number().int(),
  debut: z.string(),
  fin: z.string(),
  motif: z.string(),
  unavailability_slot_id: z.number().int(),
  impacted_count: z.number().int(),
  impacted_entretiens: z.array(impactedEntretienReadSchema).default([]),
});
export type DesistementResponse = z.infer<typeof desistementResponseSchema>;

export const userCompetenceReadSchema = z.object({
  competence_id: z.number().int(),
  libelle: z.string(),
  categorie: z.string().nullable(),
  niveau: z.number().int(),
});
export type UserCompetenceRead = z.infer<typeof userCompetenceReadSchema>;

export const evaluatorReadSchema = z.object({
  id: z.number().int(),
  email: z.string(),
  nom: z.string(),
  prenom: z.string(),
  role: z.string(),
  department_id: z.number().int().nullable(),
  competences: z.array(userCompetenceReadSchema).default([]),
});
export type EvaluatorRead = z.infer<typeof evaluatorReadSchema>;

export const evaluatorListReadSchema = z.object({
  items: z.array(evaluatorReadSchema),
  total: z.number().int(),
  limit: z.number().int(),
  offset: z.number().int(),
});
export type EvaluatorListRead = z.infer<typeof evaluatorListReadSchema>;

export type AiQuestionCategory = 'TECHNIQUE' | 'RAISONNEMENT' | 'MISE_EN_SITUATION';

export interface ParsedAiQuestion {
  category: AiQuestionCategory;
  question: string;
  critereLabel: string | null;
  expectedSignals: string | null;
}

export function parseAiQuestions(rawItems: readonly Record<string, unknown>[]): ParsedAiQuestion[] {
  const results: ParsedAiQuestion[] = [];
  for (const item of rawItems) {
    const rawQ =
      typeof item.question === 'string'
        ? item.question
        : typeof item.texte === 'string'
          ? item.texte
          : typeof item.text === 'string'
            ? item.text
            : '';
    if (!rawQ.trim()) continue;

    const rawCat =
      typeof item.categorie === 'string'
        ? item.categorie
        : typeof item.category === 'string'
          ? item.category
          : 'TECHNIQUE';
    const upper = rawCat.toUpperCase();
    const category: AiQuestionCategory =
      upper === 'RAISONNEMENT'
        ? 'RAISONNEMENT'
        : upper === 'MISE_EN_SITUATION'
          ? 'MISE_EN_SITUATION'
          : 'TECHNIQUE';

    const critereLabel =
      typeof item.critere_libelle === 'string'
        ? item.critere_libelle
        : typeof item.critere === 'string'
          ? item.critere
          : null;

    const expectedSignals =
      typeof item.attendu === 'string'
        ? item.attendu
        : typeof item.signaux_attendus === 'string'
          ? item.signaux_attendus
          : typeof item.expected_answer === 'string'
            ? item.expected_answer
            : null;

    results.push({
      category,
      question: rawQ.trim(),
      critereLabel,
      expectedSignals,
    });
  }
  return results;
}

export const AI_QUESTION_CATEGORY_LABELS: Readonly<Record<AiQuestionCategory, string>> = {
  TECHNIQUE: 'Technique',
  RAISONNEMENT: 'Raisonnement',
  MISE_EN_SITUATION: 'Mise en situation',
};

export const ENTRETIEN_TYPE_LABELS: Readonly<Record<TypeEntretien, string>> = {
  rh: 'Entretien RH',
  technique: 'Entretien technique',
  manager: 'Entretien manager',
  test: 'Test pratique',
  mise_en_situation: 'Mise en situation',
};

export const ENTRETIEN_MODALITE_LABELS: Readonly<Record<ModaliteEntretien, string>> = {
  presentiel: 'Présentiel',
  visio: 'Visioconférence',
};
