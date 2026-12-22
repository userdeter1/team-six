import type { UserRole } from '@/modules/auth';
import { type PanelDescriptor, type PanelKind, openPanel } from '@/shared/panelStore';

import type { OpenPanelDirective, OpenPanelId, RagCitation } from './schemas';

const DEFAULT_TITLES: Readonly<Record<OpenPanelId, string>> = {
  document_viewer: 'Visualiseur de document',
  demande_form: 'Nouvelle demande',
  demandes_list: 'Demandes de recrutement',
  offre_detail: 'Détail de l’offre',
  strategie_diffusion: 'Stratégie de diffusion',
  candidatures_kanban: 'Candidatures',
  planning_entretiens: 'Planning des entretiens',
  evaluation_grille: 'Grille d’évaluation',
  synthese_decision: 'Synthèse & décisions',
  audit_timeline: 'Journal d’audit',
};

export function mapOpenPanelIdToKind(panelId: OpenPanelId, userRole: UserRole): PanelKind {
  switch (panelId) {
    case 'document_viewer':
      return 'document-viewer';
    case 'demande_form':
      return 'manager-nouvelle-demande';
    case 'demandes_list':
      return userRole === 'drh' ? 'drh-demandes' : 'manager-demandes';
    case 'offre_detail':
      return 'recruteur-offres';
    case 'strategie_diffusion':
      return userRole === 'drh' ? 'drh-strategies' : 'recruteur-offres';
    case 'candidatures_kanban':
      return 'recruteur-candidatures';
    case 'planning_entretiens':
      return userRole === 'evaluateur' ? 'eval-ope-entretiens' : 'eval-interne-planning';
    case 'evaluation_grille':
      return 'evaluation-grille';
    case 'synthese_decision':
      if (userRole === 'drh') return 'drh-decisions';
      if (userRole === 'manager') return 'manager-decisions';
      return 'recruteur-synthese';
    case 'audit_timeline':
      return 'drh-audit';
  }
}

export function buildPanelDescriptorFromDirective(
  directive: OpenPanelDirective,
  userRole: UserRole,
  extraPayload?: Readonly<Record<string, unknown>>,
): PanelDescriptor {
  const kind = mapOpenPanelIdToKind(directive.panel_id, userRole);
  const mergedPayload: Record<string, unknown> = {
    ...directive.params,
    ...(extraPayload ?? {}),
  };
  const suffix =
    typeof mergedPayload.document_id === 'number'
      ? `doc-${String(mergedPayload.document_id)}`
      : typeof mergedPayload.entretien_id === 'number'
        ? `ent-${String(mergedPayload.entretien_id)}`
        : typeof mergedPayload.offre_id === 'number'
          ? `offre-${String(mergedPayload.offre_id)}`
          : typeof mergedPayload.demande_id === 'number'
            ? `dem-${String(mergedPayload.demande_id)}`
            : 'chat';

  return {
    id: `assistant-${kind}-${suffix}`,
    kind,
    title: directive.title ?? DEFAULT_TITLES[directive.panel_id],
    subtitle: 'Ouvert depuis le fil Chat-Centric',
    payload: mergedPayload,
  };
}

export function openPanelFromDirective(
  directive: OpenPanelDirective,
  userRole: UserRole,
  extraPayload?: Readonly<Record<string, unknown>>,
): void {
  openPanel(buildPanelDescriptorFromDirective(directive, userRole, extraPayload));
}

/**
 * Ouvre le `DocumentViewerDrawer` (FE-05) sur l'extrait RAG exact d'une citation.
 */
export function openCitationInDocumentViewer(
  citation: RagCitation,
  context: {
    candidatureId?: number;
    candidateLabel?: string;
    query?: string;
  } = {},
): void {
  const directiveParams = citation.open_panel?.params ?? {};
  openPanel({
    id: `doc-citation-${String(citation.document_id)}-${String(citation.chunk_id ?? citation.page ?? 0)}`,
    kind: 'document-viewer',
    title: citation.open_panel?.title ?? citation.filename,
    subtitle: context.candidateLabel
      ? `Citation RAG · ${context.candidateLabel}`
      : 'Citation RAG sourcée',
    payload: {
      ...directiveParams,
      document_id: citation.document_id,
      candidature_id: context.candidatureId,
      filename: citation.filename,
      section: citation.section ?? undefined,
      excerpt: citation.excerpt,
      page: citation.page ?? undefined,
      score: citation.score ?? undefined,
      candidate_label: context.candidateLabel,
      query: context.query,
    },
  });
}
