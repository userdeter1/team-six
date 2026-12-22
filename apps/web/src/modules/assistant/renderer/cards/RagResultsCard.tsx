import { AlertTriangleIcon, FileTextIcon, SparklesIcon, UsersIcon } from '@/shared/ui/Icons';

import { openCitationInDocumentViewer } from '../../panelBridge';
import type { RagCitation, RagResultsCardProps } from '../../schemas';

const EXPERIENCE_LABELS: Readonly<Record<string, string>> = {
  experience_pro: 'Expérience pro',
  projet: 'Projet significatif',
  formation: 'Formation',
  autre: 'Autre mention',
};

function formatCitationBadge(citation: RagCitation): string {
  const parts = [citation.filename];
  if (citation.page !== null && citation.page !== undefined) {
    parts.push(`p. ${String(citation.page)}`);
  }
  if (citation.section) {
    parts.push(citation.section);
  }
  return parts.join(' · ');
}

export interface RagResultsCardPropsView {
  props: RagResultsCardProps;
}

export function RagResultsCard({ props }: RagResultsCardPropsView) {
  return (
    <section className="ai-card ai-card--rag" aria-label={`Résultats RAG pour ${props.query}`}>
      <header className="ai-card__header">
        <div className="ai-card__title-group">
          <span className="ai-card__icon" aria-hidden="true">
            <SparklesIcon size={15} />
          </span>
          <div>
            <p className="ai-card__eyebrow">
              <span>RAG documentaire sourcé</span>
              {props.offre_id ? <span>· Offre #{props.offre_id}</span> : null}
            </p>
            <h3 className="ai-card__title">{props.query}</h3>
          </div>
        </div>
        <span className="ai-card__pill">
          <UsersIcon size={13} />
          <span>
            {props.candidates.length} {props.candidates.length > 1 ? 'retenus' : 'retenu'}
          </span>
        </span>
      </header>

      {props.candidates.length === 0 ? (
        <p className="ai-card__empty">
          Aucun profil avec preuve vérifiée n’a été retenu pour cette requête.
        </p>
      ) : (
        <ul className="ai-rag__list">
          {props.candidates.map((candidate) => (
            <li key={candidate.candidature_id} className="ai-rag__item">
              <div className="ai-rag__item-head">
                <strong>{candidate.candidate_label}</strong>
                <span className="ai-chip ai-chip--info">
                  {EXPERIENCE_LABELS[candidate.experience_type] ?? candidate.experience_type}
                </span>
              </div>
              <p className="ai-rag__summary">{candidate.summary}</p>
              <div className="ai-citation-list" aria-label="Citations vérifiées">
                {candidate.citations.map((citation, index) => (
                  <button
                    key={`${String(citation.document_id)}-${String(citation.chunk_id ?? index)}`}
                    type="button"
                    className="ai-citation-badge"
                    title={citation.excerpt}
                    onClick={() => {
                      openCitationInDocumentViewer(citation, {
                        candidatureId: candidate.candidature_id,
                        candidateLabel: candidate.candidate_label,
                        query: props.query,
                      });
                    }}
                  >
                    <FileTextIcon size={12} />
                    <span>{formatCitationBadge(citation)}</span>
                    {citation.score !== null && citation.score !== undefined ? (
                      <span className="ai-citation-badge__score">
                        {String(Math.round(citation.score * 100))} %
                      </span>
                    ) : null}
                  </button>
                ))}
              </div>
            </li>
          ))}
        </ul>
      )}

      {props.weak_mentions_excluded.length > 0 ? (
        <div
          className="ai-rag__weak-box"
          aria-label="Mentions faibles ou formations courtes écartées"
        >
          <div className="ai-rag__weak-head">
            <AlertTriangleIcon size={14} />
            <strong>
              Mentions faibles / formations courtes écartées ({props.weak_mentions_excluded.length})
            </strong>
          </div>
          <ul className="ai-rag__weak-list">
            {props.weak_mentions_excluded.map((item) => (
              <li key={item.candidature_id} className="ai-rag__weak-item">
                <div>
                  <strong>{item.candidate_label}</strong>
                  <span className="ai-rag__weak-reason"> — {item.reason}</span>
                </div>
                {item.citation ? (
                  <button
                    type="button"
                    className="ai-citation-badge ai-citation-badge--subtle"
                    onClick={() => {
                      if (item.citation) {
                        openCitationInDocumentViewer(item.citation, {
                          candidatureId: item.candidature_id,
                          candidateLabel: item.candidate_label,
                          query: props.query,
                        });
                      }
                    }}
                  >
                    <FileTextIcon size={12} />
                    <span>{formatCitationBadge(item.citation)}</span>
                  </button>
                ) : null}
              </li>
            ))}
          </ul>
        </div>
      ) : null}

      {props.uncovered_points.length > 0 ? (
        <div className="ai-card__footnote">
          <strong>Points non couverts dans les CV :</strong> {props.uncovered_points.join(' · ')}
        </div>
      ) : null}
    </section>
  );
}
