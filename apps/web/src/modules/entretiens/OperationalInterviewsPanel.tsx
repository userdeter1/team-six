import { useMemo, useState } from 'react';

import { useAuth } from '@/modules/auth';
import { ApiError } from '@/shared/api/http';
import { openPanel, prefillChatPrompt } from '@/shared/panelStore';
import {
  CalendarIcon,
  ClipboardCheckIcon,
  ClockIcon,
  FileTextIcon,
  MessageIcon,
  ShieldIcon,
} from '@/shared/ui/Icons';
import { EmptyState, ErrorState, LoadingState } from '@/shared/ui/StateViews';
import { StatusBadge } from '@/shared/ui/StatusBadge';

import { useEntretiensQuery } from './api';
import {
  AI_QUESTION_CATEGORY_LABELS,
  ENTRETIEN_MODALITE_LABELS,
  ENTRETIEN_TYPE_LABELS,
  parseAiQuestions,
} from './schemas';

function formatDateTime(debutIso: string, finIso: string): string {
  const start = new Date(debutIso);
  const end = new Date(finIso);
  if (Number.isNaN(start.getTime()) || Number.isNaN(end.getTime())) return debutIso;
  const day = new Intl.DateTimeFormat('fr-FR', {
    weekday: 'long',
    day: 'numeric',
    month: 'long',
  }).format(start);
  const t1 = new Intl.DateTimeFormat('fr-FR', { hour: '2-digit', minute: '2-digit' }).format(start);
  const t2 = new Intl.DateTimeFormat('fr-FR', { hour: '2-digit', minute: '2-digit' }).format(end);
  return `${day} · ${t1}–${t2}`;
}

export interface OperationalInterviewsPanelProps {
  initialEntretienId?: number | null;
}

export function OperationalInterviewsPanel({
  initialEntretienId = null,
}: OperationalInterviewsPanelProps) {
  const { user } = useAuth();
  const [selectedId, setSelectedId] = useState<number | null>(initialEntretienId);
  const [closedDocIdInput, setClosedDocIdInput] = useState('1');

  const entretiensQuery = useEntretiensQuery({ limit: 50 });
  const items = useMemo(() => entretiensQuery.data?.items ?? [], [entretiensQuery.data]);

  const resolvedSelectedId = useMemo(() => {
    if (selectedId !== null && items.some((item) => item.id === selectedId)) {
      return selectedId;
    }
    return items[0]?.id ?? null;
  }, [items, selectedId]);

  const selected = useMemo(
    () => items.find((item) => item.id === resolvedSelectedId) ?? null,
    [items, resolvedSelectedId],
  );

  const myAssignment = useMemo(() => {
    if (!selected) return null;
    if (user) {
      const own = selected.assignments.find((a) => a.evaluator_id === user.id);
      if (own) return own;
    }
    return selected.assignments[0] ?? null;
  }, [selected, user]);

  const aiQuestions = useMemo(
    () => parseAiQuestions(myAssignment?.questions_json ?? []),
    [myAssignment],
  );

  function handleOpenCv(candidatureId: number) {
    openPanel({
      id: `doc-viewer-eval-${String(candidatureId)}`,
      kind: 'document-viewer',
      title: `CV · Candidature #${String(candidatureId)}`,
      subtitle: 'Accès temporaire ABAC',
      payload: { candidature_id: candidatureId },
    });
  }

  function handleOpenClosedCvDemo() {
    const docId = Number(closedDocIdInput);
    if (!Number.isInteger(docId) || docId <= 0) return;
    openPanel({
      id: `doc-viewer-403-demo-${String(docId)}`,
      kind: 'document-viewer',
      title: `Vérification ABAC · Document #${String(docId)}`,
      subtitle: 'Test d’accès sur dossier hors périmètre / clôturé',
      payload: { document_id: docId },
    });
  }

  return (
    <div className="drh-panel">
      {entretiensQuery.isPending ? (
        <LoadingState label="Chargement de vos entretiens assignés…" compact />
      ) : entretiensQuery.isError ? (
        <ErrorState
          title="Impossible de charger vos entretiens"
          message={
            entretiensQuery.error instanceof ApiError
              ? entretiensQuery.error.detail
              : 'Erreur lors du chargement de vos entretiens.'
          }
          onRetry={() => {
            void entretiensQuery.refetch();
          }}
        />
      ) : items.length === 0 ? (
        <EmptyState
          icon={<CalendarIcon size={20} />}
          title="Aucun entretien assigné"
          description="Seuls les entretiens qui vous sont activement affectés apparaissent dans votre espace."
        />
      ) : (
        <>
          <ul className="drh-list" aria-label="Mes entretiens assignés">
            {items.map((item) => {
              const isSelected = item.id === resolvedSelectedId;
              return (
                <li key={item.id}>
                  <button
                    type="button"
                    className={`drh-list-card${isSelected ? ' is-selected' : ''}`}
                    aria-pressed={isSelected}
                    onClick={() => {
                      setSelectedId(item.id);
                    }}
                  >
                    <div className="drh-list-card__top">
                      <span className="drh-list-card__title">
                        {ENTRETIEN_TYPE_LABELS[item.type]} ·{' '}
                        {item.candidat_nom ?? `Candidature #${String(item.candidature_id)}`}
                      </span>
                      <StatusBadge status={item.statut} />
                    </div>
                    <div className="drh-list-card__meta">
                      <span>{item.offre_titre ?? `Entretien #${String(item.id)}`}</span>
                      <span>{formatDateTime(item.debut, item.fin)}</span>
                    </div>
                  </button>
                </li>
              );
            })}
          </ul>

          {selected ? (
            <section
              className="drh-detail-card"
              aria-label={`Fiche de préparation · Entretien #${String(selected.id)}`}
            >
              <header className="drh-detail-card__header">
                <div>
                  <div className="drh-detail-card__eyebrow">
                    <span>Entretien #{selected.id}</span>
                    <span>
                      {selected.candidat_nom ?? `Candidature #${String(selected.candidature_id)}`}
                    </span>
                    {selected.offre_titre ? <span>{selected.offre_titre}</span> : null}
                    {myAssignment ? <StatusBadge status={myAssignment.status} /> : null}
                  </div>
                  <h3 className="drh-detail-card__title">
                    Fiche de préparation · {ENTRETIEN_TYPE_LABELS[selected.type]}
                  </h3>
                </div>
                <StatusBadge status={selected.statut} />
              </header>

              <dl className="drh-meta-grid">
                <div>
                  <dt>Créneau</dt>
                  <dd>{formatDateTime(selected.debut, selected.fin)}</dd>
                </div>
                <div>
                  <dt>Durée & modalité</dt>
                  <dd>
                    <ClockIcon size={12} /> {selected.duree_minutes} min ·{' '}
                    {ENTRETIEN_MODALITE_LABELS[selected.modalite]}
                  </dd>
                </div>
                <div className="drh-meta-grid__full">
                  <dt>Lieu ou lien</dt>
                  <dd>{selected.lieu_ou_lien}</dd>
                </div>
              </dl>

              {myAssignment && myAssignment.critere_ids.length > 0 ? (
                <div className="drh-text-block">
                  <h4>Critères assignés ({myAssignment.critere_ids.length})</h4>
                  <div className="drh-canal-list">
                    {myAssignment.critere_ids.map((cid) => (
                      <span key={cid} className="drh-version-pill">
                        Critère #{cid}
                      </span>
                    ))}
                  </div>
                </div>
              ) : null}

              <div className="drh-text-block">
                <h4>Questions IA proposées (Copilote A9)</h4>
                {aiQuestions.length === 0 ? (
                  <p className="drh-muted">
                    Aucune question générée pour le moment. Demandez au copilote A9 dans le chat de
                    préparer vos questions d’entretien.
                  </p>
                ) : (
                  <ol className="eval-questions-list" aria-label="Questions IA d’entretien">
                    {aiQuestions.map((q, idx) => (
                      <li key={`${q.category}-${String(idx)}`} className="eval-question-item">
                        <div className="eval-question-item__head">
                          <span
                            className={`eval-qcat-pill eval-qcat-pill--${q.category.toLowerCase()}`}
                          >
                            {AI_QUESTION_CATEGORY_LABELS[q.category]}
                          </span>
                          {q.critereLabel ? (
                            <span className="drh-chip">{q.critereLabel}</span>
                          ) : null}
                        </div>
                        <p className="eval-question-item__text">{q.question}</p>
                        {q.expectedSignals ? (
                          <p className="drh-muted">Signaux attendus : {q.expectedSignals}</p>
                        ) : null}
                      </li>
                    ))}
                  </ol>
                )}
              </div>

              <div className="rec-quick-actions">
                <button
                  type="button"
                  className="btn btn--secondary btn--sm"
                  onClick={() => {
                    handleOpenCv(selected.candidature_id);
                  }}
                >
                  <FileTextIcon size={14} />
                  <span>Ouvrir le CV sécurisé</span>
                </button>

                <button
                  type="button"
                  className="btn btn--primary btn--sm"
                  onClick={() => {
                    openPanel({
                      id: `evaluation-grille-${String(selected.id)}`,
                      kind: 'evaluation-grille',
                      title: `Grille d’évaluation · Entretien #${String(selected.id)}`,
                      subtitle: `Candidature #${String(selected.candidature_id)}`,
                      payload: {
                        entretien_id: selected.id,
                        candidature_id: selected.candidature_id,
                      },
                    });
                  }}
                >
                  <ClipboardCheckIcon size={14} />
                  <span>Remplir la grille</span>
                </button>

                <button
                  type="button"
                  className="btn btn--ghost btn--sm"
                  onClick={() => {
                    prefillChatPrompt(
                      `Je dois me désister pour l’entretien #${String(selected.id)} (${formatDateTime(selected.debut, selected.fin)}). Préviens l’évaluateur interne pour replanifier.`,
                    );
                  }}
                >
                  <MessageIcon size={13} />
                  <span>Désistement par chat</span>
                </button>
              </div>
            </section>
          ) : null}
        </>
      )}

      <section className="eval-abac-demo" aria-label="Vérification cloisonnement ABAC 403">
        <div className="eval-abac-demo__head">
          <ShieldIcon size={15} />
          <strong>Cloisonnement ABAC temps réel (démo 403)</strong>
        </div>
        <p className="drh-muted">
          Votre accès aux CV expire immédiatement après soumission de la grille ou clôture de
          l’offre. Testez un identifiant de document clôturé ou hors périmètre :
        </p>
        <div className="eval-abac-demo__row">
          <label className="sr-only" htmlFor="eval-closed-doc-id">
            Identifiant document hors périmètre
          </label>
          <input
            id="eval-closed-doc-id"
            type="number"
            min={1}
            className="drh-input"
            value={closedDocIdInput}
            onChange={(event) => {
              setClosedDocIdInput(event.target.value);
            }}
          />
          <button
            type="button"
            className="btn btn--secondary btn--sm"
            onClick={handleOpenClosedCvDemo}
          >
            Tester l’accès CV (403)
          </button>
        </div>
      </section>
    </div>
  );
}
