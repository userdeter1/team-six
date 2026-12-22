import { z } from 'zod';

/**
 * Contrats Zod stricts du module Assistant IA (FE-08 #19), alignés sur
 * `apps/api/src/recrutement_api/modules/assistant/schemas.py` (AI-01).
 *
 * Règle sécurité : liste fermée de 7 blocs `ui_blocks[]` — aucun HTML brut
 * provenant du LLM n'est jamais accepté ni injecté.
 */

export const assistantCodeSchema = z.enum([
  'A0',
  'A1',
  'A2',
  'A3',
  'A4',
  'A5',
  'A6',
  'A7',
  'A8',
  'A9',
]);
export type AssistantCode = z.infer<typeof assistantCodeSchema>;

export const assistantStatusSchema = z.enum([
  'OK',
  'AWAITING_APPROVAL',
  'CLARIFICATION_REQUIRED',
  'NOT_FOUND',
  'MISSING_PARAMETER',
  'FORBIDDEN',
  'ESCALATED',
  'ERROR',
]);
export type AssistantStatus = z.infer<typeof assistantStatusSchema>;

export const openPanelIdSchema = z.enum([
  'document_viewer',
  'demande_form',
  'demandes_list',
  'offre_detail',
  'strategie_diffusion',
  'candidatures_kanban',
  'planning_entretiens',
  'evaluation_grille',
  'synthese_decision',
  'audit_timeline',
]);
export type OpenPanelId = z.infer<typeof openPanelIdSchema>;

export const panelParamValueSchema = z.union([
  z.string(),
  z.number(),
  z.boolean(),
  z.array(z.number()),
  z.array(z.string()),
  z.null(),
]);
export type PanelParamValue = z.infer<typeof panelParamValueSchema>;

export const openPanelDirectiveSchema = z
  .object({
    panel_id: openPanelIdSchema,
    params: z.record(z.string(), panelParamValueSchema).default({}),
    title: z.string().max(160).nullable().optional(),
  })
  .strict();
export type OpenPanelDirective = z.infer<typeof openPanelDirectiveSchema>;

// ---------------------------------------------------------------------------
// Journal d'exécution local (`ai_run_logs`)
// ---------------------------------------------------------------------------

export const runLogEntrySchema = z
  .object({
    id: z.number().int().nullable().optional(),
    run_id: z.string(),
    assistant: assistantCodeSchema,
    node: z.string(),
    tool_name: z.string().nullable().optional(),
    input_summary: z.record(z.string(), z.unknown()).nullable().optional(),
    output_summary: z.record(z.string(), z.unknown()).nullable().optional(),
    tokens_in: z.number().int().nonnegative().default(0),
    tokens_out: z.number().int().nonnegative().default(0),
    duration_ms: z.number().int().nonnegative().default(0),
    status: z.string().default('OK'),
    error_message: z.string().nullable().optional(),
    created_at: z.string().nullable().optional(),
  })
  .strict();
export type RunLogEntry = z.infer<typeof runLogEntrySchema>;

// ---------------------------------------------------------------------------
// 1. rag_results_card — Résultats RAG sourcés + mentions faibles écartées
// ---------------------------------------------------------------------------

export const ragCitationSchema = z
  .object({
    document_id: z.number().int().positive(),
    chunk_id: z.number().int().positive().nullable().optional(),
    filename: z.string().min(1).max(255),
    page: z.number().int().min(1).nullable().optional(),
    section: z.string().max(120).nullable().optional(),
    excerpt: z.string().min(1).max(1500),
    score: z.number().min(0).max(1).nullable().optional(),
    open_panel: openPanelDirectiveSchema.nullable().optional(),
  })
  .strict();
export type RagCitation = z.infer<typeof ragCitationSchema>;

export const ragCandidateMatchSchema = z
  .object({
    candidature_id: z.number().int().positive(),
    candidate_label: z.string().min(1).max(160),
    summary: z.string().min(1).max(1000),
    experience_type: z
      .enum(['experience_pro', 'projet', 'formation', 'autre'])
      .default('experience_pro'),
    citations: z.array(ragCitationSchema).min(1),
  })
  .strict();
export type RagCandidateMatch = z.infer<typeof ragCandidateMatchSchema>;

export const ragWeakMentionSchema = z
  .object({
    candidature_id: z.number().int().positive(),
    candidate_label: z.string().min(1).max(160),
    reason: z.string().min(1).max(400),
    citation: ragCitationSchema.nullable().optional(),
  })
  .strict();
export type RagWeakMention = z.infer<typeof ragWeakMentionSchema>;

export const ragResultsCardPropsSchema = z
  .object({
    query: z.string().min(1).max(1000),
    offre_id: z.number().int().positive().nullable().optional(),
    candidates: z.array(ragCandidateMatchSchema).default([]),
    weak_mentions_excluded: z.array(ragWeakMentionSchema).default([]),
    uncovered_points: z.array(z.string()).default([]),
  })
  .strict();
export type RagResultsCardProps = z.infer<typeof ragResultsCardPropsSchema>;

export const ragResultsCardBlockSchema = z
  .object({
    type: z.literal('rag_results_card'),
    props: ragResultsCardPropsSchema,
  })
  .strict();
export type RagResultsCardBlock = z.infer<typeof ragResultsCardBlockSchema>;

// ---------------------------------------------------------------------------
// 2. approval_card — Porte humaine interrupt() (usage unique)
// ---------------------------------------------------------------------------

export const approvalStatusSchema = z.enum(['EN_ATTENTE', 'CONFIRMEE', 'ANNULEE', 'EXPIREE']);
export type ApprovalStatus = z.infer<typeof approvalStatusSchema>;

export const approvalCardPropsSchema = z
  .object({
    action_id: z.string().min(1).max(128),
    action_type: z.string().min(1).max(128),
    title: z.string().min(1).max(200),
    summary: z.string().min(1).max(1000),
    effects: z.array(z.string()).default([]),
    notified_recipients: z.array(z.string()).default([]),
    parameters: z.record(z.string(), z.unknown()).default({}),
    status: approvalStatusSchema.default('EN_ATTENTE'),
    expires_at: z.string().nullable().optional(),
    confirm_label: z.string().max(60).default('Confirmer'),
    reject_label: z.string().max(60).default('Refuser'),
  })
  .strict();
export type ApprovalCardProps = z.infer<typeof approvalCardPropsSchema>;

export const approvalCardBlockSchema = z
  .object({
    type: z.literal('approval_card'),
    props: approvalCardPropsSchema,
  })
  .strict();
export type ApprovalCardBlock = z.infer<typeof approvalCardBlockSchema>;

// ---------------------------------------------------------------------------
// 3. schedule_table_card — Planning proposé par A7 (2 à 4 plages)
// ---------------------------------------------------------------------------

export const proposedSlotSchema = z
  .object({
    start_at: z.string().min(1),
    end_at: z.string().min(1),
    modalite: z.enum(['presentiel', 'visio']).default('visio'),
    location_or_link: z.string().max(300).nullable().optional(),
    conflict_warning: z.string().max(300).nullable().optional(),
  })
  .strict();
export type ProposedSlot = z.infer<typeof proposedSlotSchema>;

export const scheduleEntrySchema = z
  .object({
    candidature_id: z.number().int().positive(),
    candidate_label: z.string().min(1).max(160),
    interview_type: z
      .enum(['RH', 'TECHNIQUE', 'MANAGER', 'TEST', 'MISE_EN_SITUATION'])
      .default('TECHNIQUE'),
    evaluator_ids: z.array(z.number().int()).default([]),
    evaluator_names: z.array(z.string()).default([]),
    assigned_criteria: z.array(z.string()).default([]),
    proposed_slots: z.array(proposedSlotSchema).max(4).default([]),
  })
  .strict();
export type ScheduleEntry = z.infer<typeof scheduleEntrySchema>;

export const scheduleTableCardPropsSchema = z
  .object({
    offre_id: z.number().int().positive(),
    offre_title: z.string().max(200).nullable().optional(),
    entries: z.array(scheduleEntrySchema).default([]),
    conflicts: z.array(z.string()).default([]),
    open_panel: openPanelDirectiveSchema.nullable().optional(),
  })
  .strict();
export type ScheduleTableCardProps = z.infer<typeof scheduleTableCardPropsSchema>;

export const scheduleTableCardBlockSchema = z
  .object({
    type: z.literal('schedule_table_card'),
    props: scheduleTableCardPropsSchema,
  })
  .strict();
export type ScheduleTableCardBlock = z.infer<typeof scheduleTableCardBlockSchema>;

// ---------------------------------------------------------------------------
// 4. interview_questions_card — Questions par compétence (A7 / A9)
// ---------------------------------------------------------------------------

export const interviewQuestionItemSchema = z
  .object({
    question: z.string().min(1).max(600),
    expected_signal: z.string().max(400).nullable().optional(),
    source_citation: ragCitationSchema.nullable().optional(),
  })
  .strict();
export type InterviewQuestionItem = z.infer<typeof interviewQuestionItemSchema>;

export const questionGroupSchema = z
  .object({
    competence: z.string().min(1).max(160),
    category: z.enum(['TECHNIQUE', 'RAISONNEMENT', 'MISE_EN_SITUATION']),
    questions: z.array(interviewQuestionItemSchema).min(1),
  })
  .strict();
export type QuestionGroup = z.infer<typeof questionGroupSchema>;

export const interviewQuestionsCardPropsSchema = z
  .object({
    entretien_id: z.number().int().positive().nullable().optional(),
    candidature_id: z.number().int().positive(),
    candidate_label: z.string().min(1).max(160),
    groups: z.array(questionGroupSchema).min(1),
    open_panel: openPanelDirectiveSchema.nullable().optional(),
  })
  .strict();
export type InterviewQuestionsCardProps = z.infer<typeof interviewQuestionsCardPropsSchema>;

export const interviewQuestionsCardBlockSchema = z
  .object({
    type: z.literal('interview_questions_card'),
    props: interviewQuestionsCardPropsSchema,
  })
  .strict();
export type InterviewQuestionsCardBlock = z.infer<typeof interviewQuestionsCardBlockSchema>;

// ---------------------------------------------------------------------------
// 5. channel_strategy_card (P1) — Canaux recommandés & cabinet spécialisé (A3)
// ---------------------------------------------------------------------------

export const strategySourceSchema = z
  .object({
    axis: z.enum(['marche', 'secteur', 'localisation', 'canaux', 'interne']),
    claim: z.string().min(1).max(500),
    url: z.string().max(500).nullable().optional(),
    excerpt: z.string().min(1).max(800),
    consulted_at: z.string().max(40).nullable().optional(),
    stale_warning: z.boolean().default(false),
  })
  .strict();
export type StrategySource = z.infer<typeof strategySourceSchema>;

export const channelCodeSchema = z.enum([
  'DIFFUSION_INTERNE',
  'PLATEFORME_EMPLOI',
  'RESEAUX_PROFESSIONNELS',
  'CABINET_SPECIALISE',
]);
export type AssistantChannelCode = z.infer<typeof channelCodeSchema>;

export const channelRecommendationSchema = z
  .object({
    channel_code: channelCodeSchema,
    label: z.string().min(1).max(160),
    priority: z.number().int().min(1),
    score: z.number().min(0).max(100),
    guidance: z.string().min(1).max(600),
    sources: z.array(strategySourceSchema).default([]),
  })
  .strict();
export type ChannelRecommendation = z.infer<typeof channelRecommendationSchema>;

export const channelStrategyCardPropsSchema = z
  .object({
    offre_id: z.number().int().positive(),
    recommended_channels: z.array(channelRecommendationSchema).default([]),
    use_cabinet: z.boolean().default(false),
    cabinet_justification: z.string().max(600).nullable().optional(),
    suggested_cabinets: z.array(z.string()).default([]),
    missing_axes: z.array(z.string()).default([]),
    open_panel: openPanelDirectiveSchema.nullable().optional(),
  })
  .strict();
export type ChannelStrategyCardProps = z.infer<typeof channelStrategyCardPropsSchema>;

export const channelStrategyCardBlockSchema = z
  .object({
    type: z.literal('channel_strategy_card'),
    props: channelStrategyCardPropsSchema,
  })
  .strict();
export type ChannelStrategyCardBlock = z.infer<typeof channelStrategyCardBlockSchema>;

// ---------------------------------------------------------------------------
// 6. status_alert_card — États d'arrêt ETIC explicites
// ---------------------------------------------------------------------------

export const statusAlertCodeSchema = z.enum([
  'NOT_FOUND',
  'MISSING_PARAMETER',
  'FORBIDDEN',
  'ESCALATED',
  'CLARIFICATION_REQUIRED',
  'ERROR',
]);
export type StatusAlertCode = z.infer<typeof statusAlertCodeSchema>;

export const statusAlertCardPropsSchema = z
  .object({
    code: statusAlertCodeSchema,
    severity: z.enum(['info', 'warning', 'error']).default('warning'),
    title: z.string().min(1).max(200),
    reason: z.string().min(1).max(1000),
    recommended_actions: z.array(z.string()).default([]),
    missing_parameters: z.array(z.string()).default([]),
    clarification_choices: z.array(z.string()).max(2).default([]),
  })
  .strict();
export type StatusAlertCardProps = z.infer<typeof statusAlertCardPropsSchema>;

export const statusAlertCardBlockSchema = z
  .object({
    type: z.literal('status_alert_card'),
    props: statusAlertCardPropsSchema,
  })
  .strict();
export type StatusAlertCardBlock = z.infer<typeof statusAlertCardBlockSchema>;

// ---------------------------------------------------------------------------
// 7. run_log_drawer — Tiroir d'observabilité transparente (`ai_run_logs`)
// ---------------------------------------------------------------------------

export const runLogDrawerPropsSchema = z
  .object({
    run_id: z.string().min(1).max(64),
    assistant: assistantCodeSchema,
    total_duration_ms: z.number().int().nonnegative().default(0),
    total_tokens_in: z.number().int().nonnegative().default(0),
    total_tokens_out: z.number().int().nonnegative().default(0),
    steps: z.array(runLogEntrySchema).default([]),
  })
  .strict();
export type RunLogDrawerProps = z.infer<typeof runLogDrawerPropsSchema>;

export const runLogDrawerBlockSchema = z
  .object({
    type: z.literal('run_log_drawer'),
    props: runLogDrawerPropsSchema,
  })
  .strict();
export type RunLogDrawerBlock = z.infer<typeof runLogDrawerBlockSchema>;

// ---------------------------------------------------------------------------
// Registre fermé des 7 blocs autorisés + validation tolérante par bloc
// ---------------------------------------------------------------------------

export const ALLOWED_UI_BLOCK_TYPES = [
  'rag_results_card',
  'approval_card',
  'schedule_table_card',
  'interview_questions_card',
  'channel_strategy_card',
  'status_alert_card',
  'run_log_drawer',
] as const;

export type AllowedUiBlockType = (typeof ALLOWED_UI_BLOCK_TYPES)[number];

export const uiBlockSchema = z.discriminatedUnion('type', [
  ragResultsCardBlockSchema,
  approvalCardBlockSchema,
  scheduleTableCardBlockSchema,
  interviewQuestionsCardBlockSchema,
  channelStrategyCardBlockSchema,
  statusAlertCardBlockSchema,
  runLogDrawerBlockSchema,
]);
export type UiBlock = z.infer<typeof uiBlockSchema>;

export type ParsedUiBlockResult =
  | { ok: true; block: UiBlock }
  | { ok: false; rawType: string | null; fallbackText: string; reason: string };

/**
 * Valide un bloc UI individuel contre le registre fermé des 7 cartes Zod.
 * Tout type inconnu ou structure non conforme retombe proprement sur du texte
 * brut (rendu échappé par React, zéro HTML injecté).
 */
export function parseUiBlockSafe(raw: unknown): ParsedUiBlockResult {
  const parsed = uiBlockSchema.safeParse(raw);
  if (parsed.success) {
    return { ok: true, block: parsed.data };
  }

  let rawType: string | null = null;
  if (typeof raw === 'object' && raw !== null && 'type' in raw) {
    const candidateType = (raw as { type?: unknown }).type;
    if (typeof candidateType === 'string' && candidateType.trim().length > 0) {
      rawType = candidateType.trim();
    }
  }

  let fallbackText = '';
  if (typeof raw === 'string') {
    fallbackText = raw;
  } else if (typeof raw === 'object' && raw !== null) {
    const record = raw as Record<string, unknown>;
    const candidateProps = record.props;
    if (typeof candidateProps === 'object' && candidateProps !== null) {
      const propsRec = candidateProps as Record<string, unknown>;
      const textFields = [
        propsRec.title,
        propsRec.summary,
        propsRec.message,
        propsRec.reason,
        propsRec.content,
        propsRec.text,
      ].filter((item): item is string => typeof item === 'string' && item.trim().length > 0);
      if (textFields.length > 0) {
        fallbackText = textFields.join(' — ');
      }
    }
    if (!fallbackText) {
      try {
        const serialized = JSON.stringify(raw);
        fallbackText = serialized.length > 360 ? `${serialized.slice(0, 360)}…` : serialized;
      } catch {
        fallbackText = 'Bloc structuré non affichable.';
      }
    }
  } else {
    fallbackText = 'Bloc structuré non affichable.';
  }

  let reason: string;
  if (rawType !== null && (ALLOWED_UI_BLOCK_TYPES as readonly string[]).includes(rawType)) {
    reason = `Bloc « ${rawType} » non conforme au contrat Zod.`;
  } else if (rawType !== null) {
    reason = `Type de carte non autorisé (« ${rawType} ») — rendu sécurisé en texte échappé.`;
  } else {
    reason = 'Structure de carte invalide — rendu sécurisé en texte échappé.';
  }

  return { ok: false, rawType, fallbackText, reason };
}

// ---------------------------------------------------------------------------
// Contrats HTTP /api/assistant/*
// ---------------------------------------------------------------------------

export const chatRequestSchema = z.object({
  message: z.string().min(1).max(4000),
  conversation_id: z.number().int().positive().nullable().optional(),
  ecran: z.string().max(120).nullable().optional(),
  offre_id: z.number().int().positive().nullable().optional(),
  candidature_id: z.number().int().positive().nullable().optional(),
  entretien_id: z.number().int().positive().nullable().optional(),
});
export type ChatRequest = z.infer<typeof chatRequestSchema>;

/**
 * Enveloppe de réponse de `POST /api/assistant/chat`.
 * `ui_blocks` reste `z.array(z.unknown())` au niveau transport afin qu'un bloc
 * individuel inconnu/malformé soit isolé en fallback texte sûr par `JsonUiRenderer`
 * sans rejeter le reste de la réponse.
 */
export const chatResponseSchema = z.object({
  conversation_id: z.number().int().positive(),
  run_id: z.string().min(1).max(64),
  assistant: assistantCodeSchema,
  status: assistantStatusSchema,
  message: z.string(),
  ui_blocks: z.array(z.unknown()).default([]),
  open_panel: openPanelDirectiveSchema.nullable().optional(),
  run_log: z.array(runLogEntrySchema).default([]),
});
export type ChatResponse = z.infer<typeof chatResponseSchema>;

export const actionApprovalRequestSchema = z.object({
  decision: z.enum(['approve', 'reject']),
  comment: z.string().max(1000).nullable().optional(),
});
export type ActionApprovalRequest = z.infer<typeof actionApprovalRequestSchema>;

export const actionApprovalResponseSchema = z.object({
  action_id: z.string(),
  status: z.enum(['CONFIRMEE', 'ANNULEE', 'EXPIREE', 'NOT_FOUND']),
  message: z.string(),
  run_id: z.string(),
  ui_blocks: z.array(z.unknown()).default([]),
  open_panel: openPanelDirectiveSchema.nullable().optional(),
});
export type ActionApprovalResponse = z.infer<typeof actionApprovalResponseSchema>;

export const runDetailResponseSchema = z.object({
  run_id: z.string(),
  conversation_id: z.number().int().nullable().optional(),
  assistant: assistantCodeSchema,
  status: z.string(),
  total_duration_ms: z.number().int().nonnegative(),
  total_tokens_in: z.number().int().nonnegative(),
  total_tokens_out: z.number().int().nonnegative(),
  steps: z.array(runLogEntrySchema).default([]),
});
export type RunDetailResponse = z.infer<typeof runDetailResponseSchema>;

export const feedbackRequestSchema = z.object({
  conversation_id: z.number().int().positive(),
  message_id: z.number().int().positive().nullable().optional(),
  run_id: z.string().max(64).nullable().optional(),
  rating: z.union([z.literal(-1), z.literal(1)]),
  correction: z.string().max(2000).nullable().optional(),
});
export type FeedbackRequest = z.infer<typeof feedbackRequestSchema>;

export const feedbackResponseSchema = z.object({
  id: z.number().int().positive(),
  conversation_id: z.number().int().positive(),
  message_id: z.number().int().nullable().optional(),
  run_id: z.string().nullable().optional(),
  rating: z.union([z.literal(-1), z.literal(1)]),
  correction: z.string().nullable().optional(),
  created_at: z.string(),
});
export type FeedbackResponse = z.infer<typeof feedbackResponseSchema>;

export const ASSISTANT_LABELS: Readonly<Record<AssistantCode, string>> = {
  A0: 'Routeur Doxa',
  A1: 'Assistant Demande',
  A2: 'Rédacteur d’offre',
  A3: 'Stratégie Canaux',
  A4: 'RAG Documentaire',
  A5: 'Présélection',
  A6: 'Actions guidées',
  A7: 'Planification',
  A8: 'Synthèse',
  A9: 'Copilote Évaluateur',
};
