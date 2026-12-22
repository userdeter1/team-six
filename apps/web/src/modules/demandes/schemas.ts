import { z } from 'zod';

/** Parse un nombre JSON ou un Decimal sérialisé en chaîne par FastAPI/Pydantic. */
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

export const lieuRepartitionSchema = z.object({
  wilaya: z.string().trim().min(1, 'Renseignez le lieu ou la wilaya.').max(120),
  nb_postes: z.number().int().min(1, 'Au moins 1 poste par lieu.').max(500),
});
export type LieuRepartition = z.infer<typeof lieuRepartitionSchema>;

export const langueExigeeSchema = z.object({
  langue: z.string().trim().min(1, 'Langue requise.').max(64),
  niveau: z.string().trim().min(1, 'Niveau requis.').max(32),
  categorie: critereCategorieSchema.default('INDISPENSABLE'),
});
export type LangueExigee = z.infer<typeof langueExigeeSchema>;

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

// ---------------------------------------------------------------------------
// Organisation & catalogue de critères par département
// ---------------------------------------------------------------------------

export const criteriaCatalogReadSchema = z.object({
  id: z.number().int(),
  department_id: z.number().int(),
  libelle: z.string(),
  categorie_defaut: critereCategorieSchema,
  description: z.string().nullable(),
  created_at: z.string(),
});
export type CriteriaCatalogRead = z.infer<typeof criteriaCatalogReadSchema>;

export const departmentReadSchema = z.object({
  id: z.number().int(),
  nom: z.string(),
  criteres_defaut: z.array(z.record(z.string(), z.unknown())),
  langues_defaut: z.array(z.string()),
  created_at: z.string(),
});
export type DepartmentRead = z.infer<typeof departmentReadSchema>;

export const departmentDetailReadSchema = departmentReadSchema.extend({
  criteria_catalog: z.array(criteriaCatalogReadSchema),
});
export type DepartmentDetailRead = z.infer<typeof departmentDetailReadSchema>;

export const departmentListReadSchema = z.object({
  items: z.array(departmentReadSchema),
  total: z.number().int(),
  limit: z.number().int(),
  offset: z.number().int(),
});
export type DepartmentListRead = z.infer<typeof departmentListReadSchema>;

// ---------------------------------------------------------------------------
// Offres, candidatures (avis manager) & décisions finales
// ---------------------------------------------------------------------------

export const offreSummaryReadSchema = z.object({
  id: z.number().int(),
  demande_id: z.number().int(),
  department_id: z.number().int().nullable(),
  recruteur_id: z.number().int(),
  fiche_version_id: z.number().int(),
  statut: z.string(),
  statut_libelle: z.string(),
  version_courante: z.number().int(),
  intitule_courant: z.string(),
  lieu_courant: z.string(),
  canaux_courants: z.array(z.string()),
  strategie_statut: z.string().nullable(),
  created_at: z.string(),
});
export type OffreSummaryRead = z.infer<typeof offreSummaryReadSchema>;

export const offreListReadSchema = z.object({
  items: z.array(offreSummaryReadSchema),
  total: z.number().int(),
  limit: z.number().int(),
  offset: z.number().int(),
  counts_by_status: z.record(z.string(), z.number().int()),
});
export type OffreListRead = z.infer<typeof offreListReadSchema>;

export const valeurAvisManagerSchema = z.enum(['favorable', 'reserve', 'defavorable']);
export type ValeurAvisManager = z.infer<typeof valeurAvisManagerSchema>;

export const candidatSummaryReadSchema = z.object({
  id: z.number().int(),
  email: z.string(),
  nom: z.string(),
  prenom: z.string(),
  telephone: z.string().nullable().optional(),
});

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

export const candidatureListItemReadSchema = z.object({
  id: z.number().int(),
  offre_id: z.number().int(),
  candidat: candidatSummaryReadSchema,
  canal_source: z.string(),
  statut: z.string(),
  pieces_manquantes: z.array(z.string()),
  score_indispensables: numericSchema.nullable().optional(),
  score_formables: numericSchema.nullable().optional(),
  score_total: numericSchema.nullable().optional(),
  recue_le: z.string(),
});
export type CandidatureListItemRead = z.infer<typeof candidatureListItemReadSchema>;

export const candidaturePageReadSchema = z.object({
  items: z.array(candidatureListItemReadSchema),
  total: z.number().int(),
  page: z.number().int(),
  page_size: z.number().int(),
  total_pages: z.number().int(),
  counts_by_statut: z.record(z.string(), z.number().int()),
});
export type CandidaturePageRead = z.infer<typeof candidaturePageReadSchema>;

export const candidatureDetailReadSchema = candidatureListItemReadSchema.extend({
  avis_manager: z.array(avisManagerReadSchema),
});
export type CandidatureDetailRead = z.infer<typeof candidatureDetailReadSchema>;

export const opinionTypeSchema = z.enum(['RETENIR', 'NE_RETENIR_PERSONNE', 'COMPLEMENT_DEMANDE']);
export type OpinionType = z.infer<typeof opinionTypeSchema>;

export const decisionStatusSchema = z.enum([
  'EN_DECISION_FINALE',
  'DESACCORD_A_ARBITRER',
  'CLOTUREE_RETENUE',
  'CLOTUREE_SANS_SUITE',
]);
export type DecisionStatus = z.infer<typeof decisionStatusSchema>;

export const decisionOpinionReadSchema = z.object({
  id: z.number().int(),
  decision_id: z.number().int(),
  role: z.enum(['drh', 'manager']),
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
  decision_mode: z.enum(['DOUBLE_VALIDATION', 'DRH_UNILATERAL_OVERRIDE']).nullable(),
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

export const candidateCriterionScoreSchema = z.object({
  critere_id: z.number().int(),
  critere_libelle: z.string(),
  categorie: z.string(),
  poids: z.number(),
  moyenne: z.number(),
  note_min: z.number().int(),
  note_max: z.number().int(),
  ecart: z.number().int(),
});

export const candidateSummarySchema = z.object({
  candidature_id: z.number().int(),
  candidat_nom: z.string(),
  grille_version_ids: z.array(z.number().int()),
  nb_evaluations: z.number().int(),
  moyenne_globale: z.number().nullable(),
  moyenne_ponderee: z.number().nullable(),
  recommandations: z.record(z.string(), z.number().int()),
  criteres: z.array(candidateCriterionScoreSchema),
});
export type CandidateSummary = z.infer<typeof candidateSummarySchema>;

export const criterionSummarySchema = z.object({
  critere_id: z.number().int(),
  critere_libelle: z.string(),
  categorie: z.string(),
  poids: z.number(),
  nb_notes: z.number().int(),
  moyenne: z.number(),
  note_min: z.number().int(),
  note_max: z.number().int(),
  ecart: z.number().int(),
  divergence_detectee: z.boolean(),
});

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
  nb_evaluations_soumises: z.number().int(),
  entretiens_realises_total: z.number().int(),
  pret_pour_transmission: z.boolean(),
  criteres: z.array(criterionSummarySchema),
  candidats: z.array(candidateSummarySchema),
});
export type SyntheseRead = z.infer<typeof syntheseReadSchema>;

// ---------------------------------------------------------------------------
// État d'édition des critères & validation Zod du formulaire Demande
// ---------------------------------------------------------------------------

export interface EditableCriterion {
  clientId: string;
  libelle: string;
  competence_id: number | null;
  categorie: CritereCategorie;
  mode_verification: ModeVerification;
  description: string | null;
  /** Poids manuel (en %) lorsque le mode manuel est activé. */
  manualWeight: number;
}

export const editableCriterionSchema = z.object({
  clientId: z.string().min(1),
  libelle: z.string().trim().min(1, 'Le libellé du critère est requis.').max(255),
  competence_id: z.number().int().min(1).nullable(),
  categorie: critereCategorieSchema,
  mode_verification: modeVerificationSchema,
  description: z.string().max(1000).nullable(),
  manualWeight: z.number().min(0).max(100),
});

export const demandeFormSchema = z
  .object({
    department_id: z.number().int().min(1, 'Sélectionnez un département.'),
    cause: demandeCauseSchema,
    poste_remplace: z.string().trim().max(255),
    justification: z
      .string()
      .trim()
      .min(30, 'La justification doit contenir au moins 30 caractères.')
      .max(4000),
    intitule: z.string().trim().min(2, 'L’intitulé du poste est requis.').max(255),
    missions: z.string().trim().min(10, 'Décrivez les missions principales.').max(8000),
    responsabilites: z.string().trim().min(5, 'Indiquez les responsabilités clés.').max(8000),
    nb_postes: z.number().int().min(1, 'Au moins 1 poste requis.').max(500),
    lieux: z.array(lieuRepartitionSchema).min(1, 'Indiquez au moins un lieu de travail.'),
    experience_min_mois: z.number().int().min(0).max(600),
    langues: z.array(langueExigeeSchema),
    date_souhaitee: z.string(),
    type_contrat: z.string().trim().max(64),
    weightMode: z.enum(['auto', 'manual']),
    criteres: z.array(editableCriterionSchema).min(1, 'Ajoutez au moins un critère d’évaluation.'),
  })
  .superRefine((data, ctx) => {
    if (data.cause === 'depart' && data.poste_remplace.trim().length === 0) {
      ctx.addIssue({
        code: 'custom',
        path: ['poste_remplace'],
        message: 'Le poste remplacé est obligatoire pour un remplacement de départ.',
      });
    }

    const lieuxSum = data.lieux.reduce((acc, item) => acc + item.nb_postes, 0);
    if (lieuxSum !== data.nb_postes) {
      ctx.addIssue({
        code: 'custom',
        path: ['lieux'],
        message: `La somme des postes par lieu (${String(lieuxSum)}) doit correspondre au nombre total (${String(data.nb_postes)}).`,
      });
    }

    const indispensableCount = data.criteres.filter((c) => c.categorie === 'INDISPENSABLE').length;
    if (indispensableCount < 1) {
      ctx.addIssue({
        code: 'custom',
        path: ['criteres'],
        message: 'Au moins un critère doit être classé INDISPENSABLE.',
      });
    }

    if (data.weightMode === 'manual') {
      const hasInvalid = data.criteres.some(
        (c) => !Number.isFinite(c.manualWeight) || c.manualWeight <= 0,
      );
      if (hasInvalid) {
        ctx.addIssue({
          code: 'custom',
          path: ['criteres'],
          message: 'Chaque poids manuel doit être strictement supérieur à 0 %.',
        });
      }
      const totalCents = Math.round(
        data.criteres.reduce((acc, item) => acc + Math.round(item.manualWeight * 100), 0),
      );
      if (totalCents !== 10000) {
        ctx.addIssue({
          code: 'custom',
          path: ['criteres'],
          message: `La somme des poids doit être exactement 100 % (actuellement ${(totalCents / 100).toFixed(2).replace('.', ',')} %).`,
        });
      }
    }
  });

export type DemandeFormValues = z.infer<typeof demandeFormSchema>;

// ---------------------------------------------------------------------------
// Calcul déterministe des poids `(N + 1 - r)` normalisés exactement à 100.00
// (miroir exact de `compute_rank_weights` côté BE-03)
// ---------------------------------------------------------------------------

/**
 * Calcule les poids proportionnels à `(N + 1 - r)` arrondis au centième,
 * en répartissant le résidu sur les critères de plus forte priorité afin que
 * la somme vaille exactement `100.00`.
 */
export function computeAutoWeights(count: number): number[] {
  if (count <= 0) return [];
  const totalRankWeight = (count * (count + 1)) / 2;
  const rawCents: number[] = [];
  for (let idx = 0; idx < count; idx += 1) {
    const rank = idx + 1;
    const raw = ((count + 1 - rank) * 10000) / totalRankWeight;
    rawCents.push(Math.round(raw));
  }

  let remainder = 10000 - rawCents.reduce((sum, item) => sum + item, 0);
  let cursor = 0;
  while (remainder !== 0) {
    const step = remainder > 0 ? 1 : -1;
    const current = rawCents[cursor] ?? 0;
    if (current + step > 0) {
      rawCents[cursor] = current + step;
      remainder -= step;
    }
    cursor = (cursor + 1) % count;
  }

  return rawCents.map((cents) => Number((cents / 100).toFixed(2)));
}

export function computeWeightsTotal(weights: readonly number[]): number {
  const totalCents = weights.reduce(
    (acc, w) => acc + Math.round((Number.isFinite(w) ? w : 0) * 100),
    0,
  );
  return Number((totalCents / 100).toFixed(2));
}

export function formatWeightPercent(weight: number): string {
  const rounded = Math.round(weight * 100) / 100;
  return Number.isInteger(rounded)
    ? `${String(rounded)} %`
    : `${rounded.toFixed(2).replace('.', ',')} %`;
}

// ---------------------------------------------------------------------------
// Frise des 9 étapes du recrutement (fidèle à la maquette DoxaHire)
// ---------------------------------------------------------------------------

export const NINE_RECRUITMENT_STEPS = [
  'Besoin',
  'Examen',
  'Profil',
  'Stratégie',
  'Réception',
  'Présélection',
  'Évaluation',
  'Synthèse',
  'Décision',
] as const;

export function mapDemandeStatusToStep(statut: DemandeStatus): number {
  switch (statut) {
    case 'BROUILLON':
      return 1;
    case 'EN_EXAMEN_DRH':
    case 'PRECISION_DEMANDEE':
    case 'REFUSEE':
      return 2;
    case 'OFFRE_EN_PREPARATION':
      return 3;
  }
}

export function mapOffreStatusToStep(statut: string): number {
  switch (statut) {
    case 'OFFRE_EN_PREPARATION':
      return 3;
    case 'STRATEGIE_A_VALIDER':
    case 'REVISION_STRATEGIE_DEMANDEE':
      return 4;
    case 'OUVERTE_PRESELECTION':
      return 6;
    case 'EN_EVALUATION':
      return 7;
    case 'EN_SYNTHESE':
      return 8;
    case 'EN_DECISION_FINALE':
    case 'DESACCORD_A_ARBITRER':
    case 'CLOTUREE_RETENUE':
    case 'CLOTUREE_SANS_SUITE':
      return 9;
    default:
      return 3;
  }
}

export const CAUSE_LABELS: Readonly<Record<DemandeCause, string>> = {
  depart: 'Remplacement d’un départ',
  creation_poste: 'Création de poste',
  hausse_activite: 'Hausse d’activité',
};

export const MODE_VERIFICATION_LABELS: Readonly<Record<ModeVerification, string>> = {
  cv: 'CV',
  entretien: 'Entretien',
  test: 'Test technique',
  mise_en_situation: 'Mise en situation',
};

export const AVIS_MANAGER_LABELS: Readonly<Record<ValeurAvisManager, string>> = {
  favorable: 'Favorable',
  reserve: 'Réservé',
  defavorable: 'Défavorable',
};

export const OPINION_TYPE_LABELS: Readonly<Record<OpinionType, string>> = {
  RETENIR: 'Approuver / Retenir',
  NE_RETENIR_PERSONNE: 'Désapprouver (ne retenir personne)',
  COMPLEMENT_DEMANDE: 'Évaluation complémentaire',
};
