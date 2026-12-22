import type { UserRole } from '@/modules/auth';
import { openPanel } from '@/shared/panelStore';
import {
  ArrowRightIcon,
  ClipboardCheckIcon,
  FileTextIcon,
  PanelRightIcon,
} from '@/shared/ui/Icons';

import { openCitationInDocumentViewer, openPanelFromDirective } from '../../panelBridge';
import type { InterviewQuestionsCardProps, QuestionGroup } from '../../schemas';

const CATEGORY_LABELS: Readonly<Record<QuestionGroup['category'], string>> = {
  TECHNIQUE: 'Technique',
  RAISONNEMENT: 'Raisonnement',
  MISE_EN_SITUATION: 'Mise en situation',
};

export interface InterviewQuestionsCardViewProps {
  props: InterviewQuestionsCardProps;
  userRole: UserRole;
}

export function InterviewQuestionsCard({ props, userRole }: InterviewQuestionsCardViewProps) {
  function handleOpenGrid() {
    const extraPayload: Record<string, unknown> = {
      candidature_id: props.candidature_id,
      ...(props.entretien_id ? { entretien_id: props.entretien_id } : {}),
    };
    if (props.open_panel) {
      openPanelFromDirective(props.open_panel, userRole, extraPayload);
      return;
    }
    openPanel({
      id: `eval-grid-${String(props.entretien_id ?? props.candidature_id)}`,
      kind: 'evaluation-grille',
      title: `Grille · ${props.candidate_label}`,
      subtitle: props.entretien_id
        ? `Entretien #${String(props.entretien_id)}`
        : `Candidature #${String(props.candidature_id)}`,
      payload: extraPayload,
    });
  }

  return (
    <section
      className="ai-card ai-card--questions"
      aria-label={`Guide d’entretien pour ${props.candidate_label}`}
    >
      <header className="ai-card__header">
        <div className="ai-card__title-group">
          <span className="ai-card__icon" aria-hidden="true">
            <ClipboardCheckIcon size={15} />
          </span>
          <div>
            <p className="ai-card__eyebrow">
              <span>Guide d’entretien IA</span>
              <span>· Candidature #{props.candidature_id}</span>
              {props.entretien_id ? <span>· Entretien #{props.entretien_id}</span> : null}
            </p>
            <h3 className="ai-card__title">{props.candidate_label}</h3>
          </div>
        </div>
        <span className="ai-card__pill">
          {props.groups.length} {props.groups.length > 1 ? 'compétences' : 'compétence'}
        </span>
      </header>

      <div className="ai-questions__groups">
        {props.groups.map((group, groupIdx) => (
          <div key={`${group.competence}-${String(groupIdx)}`} className="ai-questions__group">
            <div className="ai-questions__group-head">
              <strong>{group.competence}</strong>
              <span className={`ai-chip ai-chip--cat-${group.category.toLowerCase()}`}>
                {CATEGORY_LABELS[group.category]}
              </span>
            </div>
            <ol className="ai-questions__list">
              {group.questions.map((item, qIdx) => (
                <li key={`${group.competence}-q-${String(qIdx)}`} className="ai-questions__item">
                  <p className="ai-questions__prompt">{item.question}</p>
                  {item.expected_signal ? (
                    <p className="ai-questions__signal">
                      <strong>Signal attendu :</strong> {item.expected_signal}
                    </p>
                  ) : null}
                  {item.source_citation ? (
                    <button
                      type="button"
                      className="ai-citation-badge"
                      onClick={() => {
                        if (item.source_citation) {
                          openCitationInDocumentViewer(item.source_citation, {
                            candidatureId: props.candidature_id,
                            candidateLabel: props.candidate_label,
                          });
                        }
                      }}
                    >
                      <FileTextIcon size={12} />
                      <span>
                        Extrait CV · {item.source_citation.filename}
                        {item.source_citation.page
                          ? ` · p. ${String(item.source_citation.page)}`
                          : ''}
                      </span>
                    </button>
                  ) : null}
                </li>
              ))}
            </ol>
          </div>
        ))}
      </div>

      <footer className="ai-card__footer">
        <button type="button" className="btn btn--secondary btn--sm" onClick={handleOpenGrid}>
          <PanelRightIcon size={14} />
          <span>Ouvrir la grille d’évaluation</span>
          <ArrowRightIcon size={13} />
        </button>
      </footer>
    </section>
  );
}
