import { z } from 'zod';

export const offreStatusSchema = z.enum([
  'OFFRE_EN_PREPARATION',
  'STRATEGIE_A_VALIDER',
  'REVISION_STRATEGIE_DEMANDEE',
  'OUVERTE_PRESELECTION',
  'EN_EVALUATION',
  'EN_SYNTHESE',
  'EN_DECISION_FINALE',
  'DESACCORD_A_ARBITRER',
  'CLOTUREE_RETENUE',
  'CLOTUREE_SANS_SUITE',
]);
export type OffreStatus = z.infer<typeof offreStatusSchema>;

export const canalDiffusionSchema = z.enum([
  'DIFFUSION_INTERNE',
  'PLATEFORME_EMPLOI',
  'RESEAUX_PROFESSIONNELS',
  'CABINET_SPECIALISE',
]);
export type CanalDiffusion = z.infer<typeof canalDiffusionSchema>;

export const strategieStatusSchema = z.enum(['PROPOSEE', 'VALIDEE', 'REVISION_STRATEGIE_DEMANDEE']);
export type StrategieStatus = z.infer<typeof strategieStatusSchema>;

export const typePieceRequiseSchema = z.enum(['cv', 'lettre', 'diplome', 'certificat', 'autre']);
export type TypePieceRequise = z.infer<typeof typePieceRequiseSchema>;

export const strategieValidationDecisionSchema = z.enum(['VALIDER', 'REVISION_STRATEGIE_DEMANDEE']);
export type StrategieValidationDecision = z.infer<typeof strategieValidationDecisionSchema>;

export const offreVersionReadSchema = z.object({
  id: z.number().int(),
  offre_id: z.number().int(),
  numero: z.number().int(),
  fiche_version_id: z.number().int(),
  intitule: z.string(),
  missions: z.string(),
  lieu: z.string(),
  qualifications: z.string(),
  conditions: z.string(),
  pieces_requises: z.array(typePieceRequiseSchema),
  motif_modification: z.string().nullable(),
  author_id: z.number().int(),
  created_at: z.string(),
});
export type OffreVersionRead = z.infer<typeof offreVersionReadSchema>;

export const diffusionStrategyReadSchema = z.object({
  id: z.number().int(),
  offre_id: z.number().int(),
  canaux: z.array(canalDiffusionSchema),
  justification: z.string(),
  cabinet_id: z.number().int().nullable(),
  cabinet_nom_ou_type: z.string().nullable(),
  motif_penurie: z.string().nullable(),
  delai_budget_indicatif: z.string().nullable(),
  statut: strategieStatusSchema,
  motif_revision: z.string().nullable(),
  proposee_par: z.number().int(),
  validee_par: z.number().int().nullable(),
  validee_le: z.string().nullable(),
  created_at: z.string(),
});
export type DiffusionStrategyRead = z.infer<typeof diffusionStrategyReadSchema>;

export const offreSummaryReadSchema = z.object({
  id: z.number().int(),
  demande_id: z.number().int(),
  department_id: z.number().int().nullable(),
  recruteur_id: z.number().int(),
  fiche_version_id: z.number().int(),
  statut: offreStatusSchema,
  statut_libelle: z.string(),
  version_courante: z.number().int(),
  intitule_courant: z.string(),
  lieu_courant: z.string(),
  canaux_courants: z.array(canalDiffusionSchema),
  strategie_statut: strategieStatusSchema.nullable(),
  public_apply_url: z.string().optional(),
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

export const offreDetailReadSchema = z.object({
  id: z.number().int(),
  demande_id: z.number().int(),
  department_id: z.number().int().nullable(),
  recruteur_id: z.number().int(),
  fiche_version_id: z.number().int(),
  statut: offreStatusSchema,
  statut_libelle: z.string(),
  version_courante: z.number().int(),
  public_apply_url: z.string().optional(),
  created_at: z.string(),
  current_version: offreVersionReadSchema,
  versions: z.array(offreVersionReadSchema),
  strategie_courante: diffusionStrategyReadSchema.nullable(),
  strategies: z.array(diffusionStrategyReadSchema),
});
export type OffreDetailRead = z.infer<typeof offreDetailReadSchema>;

export const validerStrategiePayloadSchema = z
  .object({
    decision: strategieValidationDecisionSchema,
    motif_revision: z.string().trim().max(2000).nullable().optional(),
  })
  .superRefine((value, ctx) => {
    if (
      value.decision === 'REVISION_STRATEGIE_DEMANDEE' &&
      (!value.motif_revision || value.motif_revision.trim().length < 3)
    ) {
      ctx.addIssue({
        code: 'custom',
        path: ['motif_revision'],
        message: 'Le motif de révision est obligatoire (au moins 3 caractères).',
      });
    }
  });
export type ValiderStrategiePayload = z.infer<typeof validerStrategiePayloadSchema>;

export const CANAL_DIFFUSION_LABELS: Readonly<Record<CanalDiffusion, string>> = {
  DIFFUSION_INTERNE: 'Diffusion interne',
  PLATEFORME_EMPLOI: 'Plateforme d’emploi',
  RESEAUX_PROFESSIONNELS: 'Réseaux professionnels',
  CABINET_SPECIALISE: 'Cabinet spécialisé',
};

export const PIECE_REQUISE_LABELS: Readonly<Record<TypePieceRequise, string>> = {
  cv: 'CV',
  lettre: 'Lettre de motivation',
  diplome: 'Diplôme',
  certificat: 'Certificat',
  autre: 'Autre pièce',
};

const nullableNumericSchema = z.union([z.number(), z.string(), z.null()]).transform((value) => {
  if (value === null) return null;
  const parsed = typeof value === 'number' ? value : Number(value);
  return Number.isFinite(parsed) ? parsed : null;
});

export const cabinetReadSchema = z.object({
  id: z.number().int(),
  nom: z.string(),
  wilaya: z.string().nullable(),
  specialites: z.array(z.string()).default([]),
  contact_email: z.string().nullable(),
  missions_realisees: z.number().int().default(0),
  taux_reussite: nullableNumericSchema.optional().default(null),
});
export type CabinetRead = z.infer<typeof cabinetReadSchema>;

export const cabinetListReadSchema = z.object({
  items: z.array(cabinetReadSchema),
  total: z.number().int(),
  limit: z.number().int(),
  offset: z.number().int(),
});
export type CabinetListRead = z.infer<typeof cabinetListReadSchema>;

export const diffusionStrategyCreateSchema = z
  .object({
    canaux: z.array(canalDiffusionSchema).min(1, 'Sélectionnez au moins un canal de diffusion.'),
    justification: z
      .string()
      .trim()
      .min(5, 'La justification de la stratégie est obligatoire (au moins 5 caractères).')
      .max(4000),
    cabinet_id: z.number().int().positive().nullable().optional(),
    cabinet_nom_ou_type: z.string().trim().max(255).nullable().optional(),
    motif_penurie: z.string().trim().max(2000).nullable().optional(),
    delai_budget_indicatif: z.string().trim().max(500).nullable().optional(),
  })
  .superRefine((value, ctx) => {
    const usesCabinet = value.canaux.includes('CABINET_SPECIALISE');
    if (usesCabinet) {
      const hasCabinetName =
        Boolean(value.cabinet_nom_ou_type && value.cabinet_nom_ou_type.trim().length >= 2) ||
        (value.cabinet_id !== null && value.cabinet_id !== undefined);
      if (!hasCabinetName) {
        ctx.addIssue({
          code: 'custom',
          path: ['cabinet_nom_ou_type'],
          message: 'Sélectionnez un cabinet ou précisez le nom/type de cabinet spécialisé.',
        });
      }
      if (!value.motif_penurie || value.motif_penurie.trim().length < 5) {
        ctx.addIssue({
          code: 'custom',
          path: ['motif_penurie'],
          message:
            'Le motif de pénurie est obligatoire lorsque le canal Cabinet spécialisé est retenu (min. 5 caractères).',
        });
      }
      if (!value.delai_budget_indicatif || value.delai_budget_indicatif.trim().length < 3) {
        ctx.addIssue({
          code: 'custom',
          path: ['delai_budget_indicatif'],
          message:
            'Le délai et budget indicatifs sont obligatoires pour un recours à un cabinet spécialisé.',
        });
      }
    }
  });
export type DiffusionStrategyCreatePayload = z.infer<typeof diffusionStrategyCreateSchema>;

export const offreCreateSchema = z.object({
  fiche_version_id: z.number().int().positive().nullable().optional(),
  intitule: z.string().trim().min(1, 'L’intitulé est obligatoire.').max(255),
  missions: z.string().trim().min(1, 'Les missions sont obligatoires.').max(8000),
  lieu: z.string().trim().min(1, 'Le lieu est obligatoire.').max(255),
  qualifications: z.string().trim().min(1, 'Les qualifications sont obligatoires.').max(8000),
  conditions: z.string().trim().min(1, 'Les conditions sont obligatoires.').max(4000),
  pieces_requises: z
    .array(typePieceRequiseSchema)
    .min(1, 'Sélectionnez au moins une pièce requise.'),
});
export type OffreCreatePayload = z.infer<typeof offreCreateSchema>;

export const offreVersionCreateSchema = z.object({
  fiche_version_id: z.number().int().positive().nullable().optional(),
  intitule: z.string().trim().min(1, 'L’intitulé est obligatoire.').max(255),
  missions: z.string().trim().min(1, 'Les missions sont obligatoires.').max(8000),
  lieu: z.string().trim().min(1, 'Le lieu est obligatoire.').max(255),
  qualifications: z.string().trim().min(1, 'Les qualifications sont obligatoires.').max(8000),
  conditions: z.string().trim().min(1, 'Les conditions sont obligatoires.').max(4000),
  pieces_requises: z
    .array(typePieceRequiseSchema)
    .min(1, 'Sélectionnez au moins une pièce requise.'),
  motif_modification: z
    .string()
    .trim()
    .min(
      3,
      'Le motif de création d’une nouvelle version (v2…) est obligatoire (min. 3 caractères).',
    )
    .max(2000),
});
export type OffreVersionCreatePayload = z.infer<typeof offreVersionCreateSchema>;
