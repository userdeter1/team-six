import { z } from 'zod';

const numericSchema = z
  .union([z.number(), z.string()])
  .transform((value) => (typeof value === 'number' ? value : Number(value)))
  .refine((value) => Number.isFinite(value), 'Valeur numérique invalide.');

export const demandeStatusSchema = z.enum([
  'BROUILLON',
  'EN_EXAMEN_DRH',
  'PRECISION_DEMANDEE',
  'REFUSEE',
  'OFFRE_EN_PREPARATION',
]);
export type DemandeStatus = z.infer<typeof demandeStatusSchema>;

export const demandeCauseSchema = z.enum(['depart', 'creation_poste', 'hausse_activite']);
export type DemandeCause = z.infer<typeof demandeCauseSchema>;

export const critereCategorieSchema = z.enum(['INDISPENSABLE', 'FORMABLE']);
export type CritereCategorie = z.infer<typeof critereCategorieSchema>;

export const modeVerificationSchema = z.enum(['cv', 'entretien', 'test', 'mise_en_situation']);
export type ModeVerification = z.infer<typeof modeVerificationSchema>;

export const examenDecisionSchema = z.enum(['VALIDER', 'PRECISION_DEMANDEE', 'REFUSER']);
export type ExamenDecision = z.infer<typeof examenDecisionSchema>;

export const lieuRepartitionSchema = z.object({
  wilaya: z.string(),
  nb_postes: z.number().int().positive(),
});

export const langueExigeeSchema = z.object({
  langue: z.string(),
  niveau: z.string(),
  categorie: critereCategorieSchema.optional().default('INDISPENSABLE'),
});

export const demandeCritereReadSchema = z.object({
  id: z.number().int(),
  fiche_version_id: z.number().int(),
  libelle: z.string(),
  competence_id: z.number().int().nullable(),
  categorie: critereCategorieSchema,
  rang: z.number().int(),
  poids: numericSchema,
  mode_verification: modeVerificationSchema,
  description: z.string().nullable(),
});
export type DemandeCritereRead = z.infer<typeof demandeCritereReadSchema>;

export const ficheVersionReadSchema = z.object({
  id: z.number().int(),
  demande_id: z.number().int(),
  numero: z.number().int(),
  cause: demandeCauseSchema,
  poste_remplace: z.string().nullable(),
  justification: z.string(),
  intitule: z.string(),
  missions: z.string(),
  responsabilites: z.string(),
  nb_postes: z.number().int(),
  lieux_json: z.array(lieuRepartitionSchema),
  experience_min_mois: z.number().int(),
  langues_json: z.array(langueExigeeSchema),
  date_souhaitee: z.string().nullable(),
  type_contrat: z.string().nullable(),
  locked_at: z.string().nullable(),
  author_id: z.number().int(),
  created_at: z.string(),
  criteres: z.array(demandeCritereReadSchema),
});
export type FicheVersionRead = z.infer<typeof ficheVersionReadSchema>;

export const demandePrecisionReadSchema = z.object({
  id: z.number().int(),
  demande_id: z.number().int(),
  fiche_version_id: z.number().int(),
  question: z.string(),
  champ_vise: z.string().nullable(),
  posee_par: z.number().int(),
  reponse: z.string().nullable(),
  repondu_le: z.string().nullable(),
  created_at: z.string(),
});
export type DemandePrecisionRead = z.infer<typeof demandePrecisionReadSchema>;

export const demandeSummaryReadSchema = z.object({
  id: z.number().int(),
  department_id: z.number().int(),
  manager_id: z.number().int(),
  statut: demandeStatusSchema,
  statut_libelle: z.string(),
  est_refusee: z.boolean(),
  version_courante: z.number().int(),
  intitule_courant: z.string(),
  nb_postes_courant: z.number().int(),
  created_at: z.string(),
});
export type DemandeSummaryRead = z.infer<typeof demandeSummaryReadSchema>;

export const demandeListReadSchema = z.object({
  items: z.array(demandeSummaryReadSchema),
  total: z.number().int(),
  limit: z.number().int(),
  offset: z.number().int(),
});
export type DemandeListRead = z.infer<typeof demandeListReadSchema>;

export const demandeDetailReadSchema = z.object({
  id: z.number().int(),
  department_id: z.number().int(),
  manager_id: z.number().int(),
  statut: demandeStatusSchema,
  statut_libelle: z.string(),
  est_refusee: z.boolean(),
  version_courante: z.number().int(),
  created_at: z.string(),
  versions: z.array(ficheVersionReadSchema),
  precisions: z.array(demandePrecisionReadSchema),
});
export type DemandeDetailRead = z.infer<typeof demandeDetailReadSchema>;

export const departmentReadSchema = z.object({
  id: z.number().int(),
  nom: z.string(),
});
export type DepartmentRead = z.infer<typeof departmentReadSchema>;

export const departmentListReadSchema = z.object({
  items: z.array(departmentReadSchema),
  total: z.number().int(),
  limit: z.number().int(),
  offset: z.number().int(),
});
export type DepartmentListRead = z.infer<typeof departmentListReadSchema>;

export const precisionQuestionInputSchema = z.object({
  question: z.string().trim().min(3, 'Chaque question doit contenir au moins 3 caractères.'),
  champ_vise: z.string().trim().max(64).nullable().optional(),
});
export type PrecisionQuestionInput = z.infer<typeof precisionQuestionInputSchema>;

export const examinerDemandePayloadSchema = z
  .object({
    decision: examenDecisionSchema,
    motif: z.string().trim().max(2000).nullable().optional(),
    questions: z.array(precisionQuestionInputSchema).default([]),
  })
  .superRefine((value, ctx) => {
    if (value.decision === 'PRECISION_DEMANDEE' && value.questions.length === 0) {
      ctx.addIssue({
        code: 'custom',
        path: ['questions'],
        message: 'Ajoutez au moins une question ciblée pour demander des précisions.',
      });
    }
    if (value.decision === 'REFUSER' && (!value.motif || value.motif.trim().length < 3)) {
      ctx.addIssue({
        code: 'custom',
        path: ['motif'],
        message: 'Le motif de refus est obligatoire (au moins 3 caractères).',
      });
    }
  });
export type ExaminerDemandePayload = z.infer<typeof examinerDemandePayloadSchema>;

export const DEMANDE_CAUSE_LABELS: Readonly<Record<DemandeCause, string>> = {
  depart: 'Remplacement suite à départ',
  creation_poste: 'Création de poste',
  hausse_activite: 'Hausse d’activité',
};

export const MODE_VERIFICATION_LABELS: Readonly<Record<ModeVerification, string>> = {
  cv: 'CV',
  entretien: 'Entretien',
  test: 'Test technique',
  mise_en_situation: 'Mise en situation',
};

export const PRECISION_CHAMP_OPTIONS: ReadonlyArray<{ value: string; label: string }> = [
  { value: '', label: 'Champ général' },
  { value: 'justification', label: 'Justification du besoin' },
  { value: 'nb_postes', label: 'Nombre de postes / lieux' },
  { value: 'criteres', label: 'Critères & pondérations' },
  { value: 'experience_min_mois', label: 'Expérience minimale' },
  { value: 'date_souhaitee', label: 'Date souhaitée' },
  { value: 'type_contrat', label: 'Type de contrat' },
];
