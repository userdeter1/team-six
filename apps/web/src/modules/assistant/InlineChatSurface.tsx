import { useState } from 'react';

import { AuditTimelinePanel } from '@/modules/audit';
import type { UserRole } from '@/modules/auth';
import { CandidaturesPanel, SynthesisPanel } from '@/modules/candidatures';
import { DrhDecisionsPanel } from '@/modules/decisions';
import {
  DrhReviewPanel,
  ManagerDecisionsPanel,
  ManagerDemandesPanel,
  SuiviDemandesPanel,
} from '@/modules/demandes';
import { DocumentViewerDrawer, parseDocumentViewerPayload } from '@/modules/documents';
import { InternalEvaluatorPlanningPanel, OperationalInterviewsPanel } from '@/modules/entretiens';
import { EvaluationGridDrawer } from '@/modules/evaluations';
import {
  type CanalDiffusion,
  DrhStrategyReviewPanel,
  RecruiterOffersPanel,
} from '@/modules/offres';
import { SparklesIcon } from '@/shared/ui/Icons';

import { GrillMeChatStudio } from './GrillMeChatStudio';
import type { OpenPanelDirective, OpenPanelId } from './schemas';

function readPositiveInt(
  params: Readonly<Record<string, unknown>>,
  keys: readonly string[],
): number | null {
  for (const key of keys) {
    const raw = params[key];
    if (typeof raw === 'number' && Number.isInteger(raw) && raw > 0) return raw;
    if (typeof raw === 'string') {
      const parsed = Number(raw);
      if (Number.isInteger(parsed) && parsed > 0) return parsed;
    }
  }
  return null;
}

function readStringArray(params: Readonly<Record<string, unknown>>, key: string): string[] {
  const raw = params[key];
  if (!Array.isArray(raw)) return [];
  return raw.filter((item): item is string => typeof item === 'string' && item.trim().length > 0);
}

const DEFAULT_SURFACE_TITLES: Readonly<Record<OpenPanelId, string>> = {
  demande_form: 'Formulaire de demande de recrutement',
  demandes_list: 'Suivi des demandes',
  offre_detail: 'Offres de recrutement',
  strategie_diffusion: 'Stratégie de diffusion',
  candidatures_kanban: 'Candidatures & présélection',
  planning_entretiens: 'Planning des entretiens',
  evaluation_grille: 'Grille d’évaluation',
  synthese_decision: 'Synthèse & décisions',
  audit_timeline: 'Journal d’audit',
  document_viewer: 'Visionneuse documentaire',
};

export interface InlineChatSurfaceProps {
  directive: OpenPanelDirective;
  userRole: UserRole;
  summaryText?: string;
  defaultExpanded?: boolean;
  isLocked?: boolean;
  isAnswered?: boolean;
  onSelectPrompt?: (prompt: string) => void;
}

/**
 * Surface Intelligent UI rendue directement dans le fil conversationnel :
 * monte les vrais formulaires et vues métier interactives à l'intérieur du message
 * (état local conservé, zéro pop-up, zéro bouton renvoyant vers la sidebar).
 */
export function InlineChatSurface({
  directive,
  userRole,
  summaryText,
  defaultExpanded = true,
  isLocked = false,
  isAnswered = false,
  onSelectPrompt,
}: InlineChatSurfaceProps) {
  const [expandOverride, setExpandOverride] = useState<{
    forDefault: boolean;
    value: boolean;
  } | null>(null);
  const isExpanded =
    expandOverride !== null && expandOverride.forDefault === defaultExpanded
      ? expandOverride.value
      : defaultExpanded;
  const params = directive.params as Readonly<Record<string, unknown>>;
  const offreId = readPositiveInt(params, ['offre_id', 'offreId']);
  const demandeId = readPositiveInt(params, ['demande_id', 'demandeId']);
  const entretienId = readPositiveInt(params, ['entretien_id', 'entretienId']);
  const candidatureId = readPositiveInt(params, ['candidature_id', 'candidatureId']);

  let widget: React.ReactNode = null;

  switch (directive.panel_id) {
    case 'demande_form':
      if (userRole === 'manager' || userRole === 'admin') {
        widget = (
          <GrillMeChatStudio
            directive={directive}
            isLocked={isLocked}
            isAnswered={isAnswered}
            onSelectPrompt={onSelectPrompt}
          />
        );
      }
      break;

    case 'demandes_list':
      if (userRole === 'drh') {
        widget = <DrhReviewPanel initialDemandeId={demandeId} />;
      } else if (userRole === 'manager') {
        widget = <ManagerDemandesPanel initialPayload={params} />;
      } else if (userRole !== 'candidat') {
        widget = <SuiviDemandesPanel />;
      }
      break;

    case 'planning_entretiens':
      if (userRole === 'evaluateur_interne' || userRole === 'admin') {
        widget = <InternalEvaluatorPlanningPanel initialOffreId={offreId} />;
      } else if (userRole === 'evaluateur') {
        widget = <OperationalInterviewsPanel initialEntretienId={entretienId} />;
      }
      break;

    case 'offre_detail':
      if (userRole === 'recruteur' || userRole === 'admin') {
        const draftPrefill =
          typeof params.draft_intitule === 'string' ||
          typeof params.draft_missions === 'string' ||
          typeof params.draft_qualifications === 'string'
            ? {
                intitule: typeof params.draft_intitule === 'string' ? params.draft_intitule : null,
                lieu: typeof params.draft_lieu === 'string' ? params.draft_lieu : null,
                missions: typeof params.draft_missions === 'string' ? params.draft_missions : null,
                qualifications:
                  typeof params.draft_qualifications === 'string'
                    ? params.draft_qualifications
                    : null,
                conditions:
                  typeof params.draft_conditions === 'string' ? params.draft_conditions : null,
                pieces: readStringArray(params, 'draft_pieces'),
              }
            : null;
        widget = (
          <RecruiterOffersPanel
            initialOffreId={offreId}
            initialDemandeId={demandeId}
            draftPrefill={draftPrefill}
          />
        );
      }
      break;

    case 'strategie_diffusion':
      if (userRole === 'drh') {
        widget = <DrhStrategyReviewPanel initialOffreId={offreId} />;
      } else if (userRole === 'recruteur' || userRole === 'admin') {
        const validCanaux = new Set<CanalDiffusion>([
          'DIFFUSION_INTERNE',
          'PLATEFORME_EMPLOI',
          'RESEAUX_PROFESSIONNELS',
          'CABINET_SPECIALISE',
        ]);
        const prefillCanaux = readStringArray(params, 'prefill_canaux').filter(
          (item): item is CanalDiffusion => validCanaux.has(item as CanalDiffusion),
        );
        const prefillJustification =
          typeof params.prefill_justification === 'string' &&
          params.prefill_justification.trim().length > 0
            ? params.prefill_justification.trim()
            : undefined;
        const prefillStrategy =
          prefillCanaux.length > 0 || prefillJustification
            ? {
                canaux: prefillCanaux.length > 0 ? prefillCanaux : undefined,
                justification: prefillJustification,
              }
            : null;
        widget = (
          <RecruiterOffersPanel initialOffreId={offreId} prefillStrategy={prefillStrategy} />
        );
      }
      break;

    case 'candidatures_kanban':
      if (userRole === 'recruteur' || userRole === 'admin') {
        widget = <CandidaturesPanel initialOffreId={offreId} />;
      }
      break;

    case 'synthese_decision':
      if (userRole === 'drh') {
        widget = (
          <DrhDecisionsPanel
            initialOffreId={offreId}
            a8Summary={summaryText ?? null}
            a8Points={readStringArray(params, 'a8_points')}
          />
        );
      } else if (userRole === 'manager') {
        widget = <ManagerDecisionsPanel initialPayload={params} />;
      } else if (userRole === 'recruteur' || userRole === 'admin') {
        widget = <SynthesisPanel initialOffreId={offreId} />;
      }
      break;

    case 'evaluation_grille':
      if (userRole === 'evaluateur' || userRole === 'evaluateur_interne' || userRole === 'admin') {
        widget = <EvaluationGridDrawer entretienId={entretienId} candidatureId={candidatureId} />;
      }
      break;

    case 'audit_timeline':
      if (userRole === 'drh' || userRole === 'admin') {
        widget = <AuditTimelinePanel initialDemandeId={demandeId} initialOffreId={offreId} />;
      }
      break;

    case 'document_viewer': {
      const parsed = parseDocumentViewerPayload(params);
      widget = (
        <DocumentViewerDrawer
          documentId={parsed.documentId}
          candidatureId={parsed.candidatureId}
          filename={parsed.filename}
          citation={parsed.citation}
        />
      );
      break;
    }
  }

  if (!widget) {
    return null;
  }

  const title = directive.title?.trim() || DEFAULT_SURFACE_TITLES[directive.panel_id];

  return (
    <section
      className="inline-chat-surface"
      aria-label={`Interface interactive : ${title}`}
      data-inline-panel={directive.panel_id}
    >
      <header className="inline-chat-surface__header">
        <div className="inline-chat-surface__title-group">
          <span className="inline-chat-surface__badge" aria-hidden="true">
            <SparklesIcon size={13} />
          </span>
          <h3 className="inline-chat-surface__title">{title}</h3>
          {isAnswered && directive.panel_id === 'demande_form' ? (
            <span className="inline-chat-surface__locked-badge">Étape répondue</span>
          ) : null}
        </div>
        <button
          type="button"
          className="btn btn--ghost btn--sm"
          aria-expanded={isExpanded}
          onClick={() => {
            setExpandOverride({ forDefault: defaultExpanded, value: !isExpanded });
          }}
        >
          {isExpanded ? 'Réduire' : 'Déplier'}
        </button>
      </header>

      {isExpanded ? <div className="inline-chat-surface__body">{widget}</div> : null}
    </section>
  );
}
