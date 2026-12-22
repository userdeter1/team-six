import { z } from 'zod';

import type { StatusTone } from '@/shared/ui/StatusBadge';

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

export const meCandidatureReadSchema = z.object({
  id: z.number().int(),
  offre_id: z.number().int(),
  offre_titre: z.string().nullable().optional(),
  canal_source: canalSourceSchema,
  statut: statutCandidatureSchema,
  pieces_manquantes: z.array(z.string()).default([]),
  recue_le: z.string(),
  derniere_mise_a_jour: z.string(),
});
export type MeCandidatureRead = z.infer<typeof meCandidatureReadSchema>;

export const meCandidaturePageReadSchema = z.object({
  items: z.array(meCandidatureReadSchema),
  total: z.number().int(),
  page: z.number().int(),
  page_size: z.number().int(),
  total_pages: z.number().int(),
});
export type MeCandidaturePageRead = z.infer<typeof meCandidaturePageReadSchema>;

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
  critere_ids: z.array(z.number().int()).default([]),
  questions_json: z.array(z.record(z.string(), z.unknown())).default([]),
  status: z.string(),
});

export const entretienReadSchema = z.object({
  id: z.number().int(),
  candidature_id: z.number().int(),
  offre_id: z.number().int().nullable(),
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

export const entretienListReadSchema = z.object({
  items: z.array(entretienReadSchema),
  total: z.number().int(),
  limit: z.number().int(),
  offset: z.number().int(),
});
export type EntretienListRead = z.infer<typeof entretienListReadSchema>;

export const candidateSlotTokenContextReadSchema = z.object({
  entretien: entretienReadSchema,
  offre_titre: z.string().nullable().optional(),
  candidat_prenom: z.string().nullable().optional(),
  token_expires_at: z.string(),
});
export type CandidateSlotTokenContextRead = z.infer<typeof candidateSlotTokenContextReadSchema>;

export const candidateResponseActionSchema = z.enum(['CONFIRMER', 'CHOISIR_PLAGE', 'AUCUNE_PLAGE']);
export type CandidateResponseAction = z.infer<typeof candidateResponseActionSchema>;

/**
 * Option B strictement verrouillée : aucune date ni heure libre n'est acceptée.
 * Le candidat choisit uniquement parmi les plages proposées ou signale une indisponibilité.
 */
export const candidateResponsePayloadSchema = z
  .object({
    action: candidateResponseActionSchema,
    proposed_slot_id: z.number().int().positive().nullable().optional(),
    token: z.string().min(16).max(256).nullable().optional(),
    commentaire: z.string().trim().max(500, 'Maximum 500 caractères.').nullable().optional(),
  })
  .superRefine((value, ctx) => {
    if (value.action === 'CHOISIR_PLAGE' && !value.proposed_slot_id) {
      ctx.addIssue({
        code: 'custom',
        path: ['proposed_slot_id'],
        message: 'Sélectionnez l’une des plages proposées ci-dessus.',
      });
    }
    if (value.action === 'AUCUNE_PLAGE' && value.proposed_slot_id) {
      ctx.addIssue({
        code: 'custom',
        path: ['proposed_slot_id'],
        message: 'Aucune plage ne doit être sélectionnée pour signaler une indisponibilité.',
      });
    }
  });
export type CandidateResponsePayload = z.infer<typeof candidateResponsePayloadSchema>;

export const notificationReadSchema = z.object({
  id: z.number().int(),
  user_id: z.number().int().nullable(),
  candidat_id: z.number().int().nullable(),
  recipient_email: z.string(),
  canal: z.string(),
  event_type: z.string(),
  subject: z.string(),
  body_html: z.string(),
  body_text: z.string(),
  status: z.string(),
  idempotency_key: z.string(),
  sent_at: z.string().nullable(),
  created_at: z.string(),
});
export type NotificationRead = z.infer<typeof notificationReadSchema>;

export const notificationListReadSchema = z.object({
  items: z.array(notificationReadSchema),
  total: z.number().int(),
  limit: z.number().int(),
  offset: z.number().int(),
});
export type NotificationListRead = z.infer<typeof notificationListReadSchema>;

export interface FriendlyStatusMeta {
  label: string;
  description: string;
  tone: StatusTone;
}

/**
 * Libellés rassurants et compréhensibles pour le candidat — zéro jargon interne.
 */
export const CANDIDATE_STATUS_DISPLAY: Readonly<Record<StatutCandidature, FriendlyStatusMeta>> = {
  RECUE: {
    label: 'Candidature reçue',
    description: 'Votre dossier a bien été enregistré et sera étudié prochainement.',
    tone: 'neutral',
  },
  EN_ANALYSE: {
    label: 'En cours d’examen',
    description: 'Notre équipe recrutement étudie actuellement votre parcours pour ce poste.',
    tone: 'info',
  },
  PRESELECTIONNEE: {
    label: 'Profil présélectionné',
    description: 'Bonne nouvelle : votre profil avance vers l’étape d’entretien.',
    tone: 'success',
  },
  ENTRETIEN_PLANIFIE: {
    label: 'Entretien planifié',
    description: 'Un entretien est programmé ou en attente de votre confirmation ci-dessous.',
    tone: 'info',
  },
  REPORT_A_TRAITER: {
    label: 'Report en cours de traitement',
    description:
      'Notre équipe recherche de nouvelles plages horaires adaptées à vos disponibilités.',
    tone: 'warning',
  },
  REPROGRAMME: {
    label: 'Entretien reprogrammé',
    description: 'De nouveaux créneaux vous sont proposés ci-dessous.',
    tone: 'info',
  },
  EVALUEE: {
    label: 'Entretien réalisé',
    description: 'Merci pour votre échange. Votre dossier est en cours de synthèse.',
    tone: 'info',
  },
  EN_DECISION: {
    label: 'Décision en cours',
    description: 'Notre équipe finalise sa décision pour ce recrutement.',
    tone: 'info',
  },
  RETENUE: {
    label: 'Candidature retenue',
    description:
      'Félicitations ! L’équipe RH reviendra vers vous très prochainement pour la suite.',
    tone: 'success',
  },
  NON_RETENUE: {
    label: 'Non retenue pour ce poste',
    description: 'Nous ne donnons pas suite pour cette offre. Merci pour l’intérêt porté à Doxa.',
    tone: 'neutral',
  },
  ECARTEE: {
    label: 'Non retenue pour ce poste',
    description: 'Votre candidature n’a pas été retenue pour cette étape. Merci pour votre temps.',
    tone: 'neutral',
  },
};

export const INTERVIEW_TYPE_LABELS: Readonly<Record<TypeEntretien, string>> = {
  rh: 'Entretien RH',
  technique: 'Entretien technique',
  manager: 'Entretien avec le responsable d’équipe',
  test: 'Test pratique',
  mise_en_situation: 'Mise en situation professionnelle',
};

export const INTERVIEW_MODALITE_LABELS: Readonly<Record<ModaliteEntretien, string>> = {
  presentiel: 'En présentiel',
  visio: 'En visioconférence',
};

export const INTERVIEW_STATUS_LABELS: Readonly<Record<StatutEntretien, string>> = {
  PROPOSE: 'Créneau à confirmer',
  CONFIRME: 'Créneau confirmé',
  REPORT_A_TRAITER: 'Report en cours de traitement',
  REPROGRAMME: 'Reprogrammé · à confirmer',
  REALISE: 'Entretien réalisé',
  ANNULE: 'Entretien annulé',
};

export const NOTIFICATION_EVENT_LABELS: Readonly<Record<string, string>> = {
  'entretien.convocation': 'Convocation à un entretien',
  'entretien.confirmation': 'Confirmation de créneau',
  'entretien.changement_plage': 'Changement de créneau',
  'entretien.desistement_urgence': 'Report urgent d’entretien',
  'entretien.report_a_traiter': 'Demande de report enregistrée',
  'entretien.annulation': 'Annulation d’entretien',
  'candidature.changement_etape': 'Mise à jour de votre candidature',
};

export const DEFAULT_PREPARATION_CONSIGNES =
  'Merci de prévoir 5 à 10 minutes d’avance et de garder votre parcours à portée de main pour échanger sur vos réalisations.';
