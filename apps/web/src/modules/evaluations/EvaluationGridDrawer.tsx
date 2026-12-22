import { type SyntheticEvent, useState } from 'react';

import { ApiError } from '@/shared/api/http';
import { openPanel } from '@/shared/panelStore';
import {
  AlertTriangleIcon,
  CheckCircleIcon,
  ClipboardCheckIcon,
  FileTextIcon,
  ShieldIcon,
} from '@/shared/ui/Icons';
import { EmptyState, ErrorState, LoadingState } from '@/shared/ui/StateViews';
import { StatusBadge } from '@/shared/ui/StatusBadge';

import {
  useMyEvaluationQuery,
  useSaveEvaluationDraftMutation,
  useSubmitEvaluationMutation,
} from './api';
import {
  type EvaluationNoteInput,
  RECOMMANDATION_LABELS,
  type RecommandationEvaluation,
  evaluationSubmitPayloadSchema,
} from './schemas';

const SCORE_SCALE = [1, 2, 3, 4, 5] as const;
const RECO_OPTIONS: readonly RecommandationEvaluation[] = ['favorable', 'reserve', 'defavorable'];

export interface EvaluationGridDrawerProps {
  entretienId: number | null;
  candidatureId?: number | null;
}

export function EvaluationGridDrawer({
  entretienId,
  candidatureId = null,
}: EvaluationGridDrawerProps) {
  const query = useMyEvaluationQuery(entretienId);
  const draftMutation = useSaveEvaluationDraftMutation(entretienId ?? 0);
  const submitMutation = useSubmitEvaluationMutation(entretienId ?? 0);

  const evaluation = query.data ?? null;

  const [hydratedId, setHydratedId] = useState<number | null>(null);
  const [notesByCritere, setNotesByCritere] = useState<Record<number, EvaluationNoteInput>>({});
  const [appreciation, setAppreciation] = useState('');
  const [recommandation, setRecommandation] = useState<RecommandationEvaluation | null>(null);
  const [validationError, setValidationError] = useState<string | null>(null);
  const [feedback, setFeedback] = useState<string | null>(null);

  if (evaluation && hydratedId !== evaluation.id) {
    setHydratedId(evaluation.id);
    const nextNotes: Record<number, EvaluationNoteInput> = {};
    for (const item of evaluation.notes) {
      nextNotes[item.critere_id] = {
        critere_id: item.critere_id,
        note: item.note,
        observation: item.observation,
      };
    }
    for (const cid of evaluation.assigned_critere_ids) {
      if (!nextNotes[cid]) {
        nextNotes[cid] = { critere_id: cid, note: null, observation: '' };
      }
    }
    setNotesByCritere(nextNotes);
    setAppreciation(evaluation.appreciation_generale ?? '');
    setRecommandation(evaluation.recommandation);
  }

  if (entretienId === null) {
    return (
      <EmptyState
        icon={<ClipboardCheckIcon size={20} />}
        title="Aucun entretien sélectionné"
        description="Ouvrez une grille depuis « Mes entretiens » pour noter vos critères assignés."
      />
    );
  }

  if (query.isPending) {
    return <LoadingState label="Chargement de votre grille d’évaluation…" compact />;
  }

  if (query.isError) {
    return (
      <ErrorState
        title="Grille d’évaluation indisponible"
        message={
          query.error instanceof ApiError
            ? query.error.detail
            : 'Impossible de charger la grille pour cet entretien.'
        }
        onRetry={() => {
          void query.refetch();
        }}
      />
    );
  }

  if (!evaluation) return null;

  const isLocked = evaluation.statut === 'SOUMISE';
  const versionLabel =
    evaluation.grille_version_numero !== null && evaluation.grille_version_numero !== undefined
      ? `v${String(evaluation.grille_version_numero)}`
      : `v#${String(evaluation.grille_version_id)}`;
  const targetCandidatureId = candidatureId ?? evaluation.candidature_id;

  const criteriaRows =
    evaluation.notes.length > 0
      ? evaluation.notes
      : evaluation.assigned_critere_ids.map((cid) => ({
          critere_id: cid,
          critere_libelle: `Critère #${String(cid)}`,
          categorie: null,
          poids: null,
          rang: null,
          note: null,
          observation: '',
        }));

  function updateCriterion(critereId: number, patch: Partial<EvaluationNoteInput>) {
    setValidationError(null);
    setFeedback(null);
    setNotesByCritere((prev) => {
      const existing = prev[critereId] ?? { critere_id: critereId, note: null, observation: '' };
      return {
        ...prev,
        [critereId]: { ...existing, ...patch },
      };
    });
  }

  function buildNotesArray(): EvaluationNoteInput[] {
    return criteriaRows.map((row) => {
      const draft = notesByCritere[row.critere_id];
      return {
        critere_id: row.critere_id,
        note: draft?.note ?? row.note ?? null,
        observation: draft?.observation ?? row.observation,
      };
    });
  }

  function handleSaveDraft() {
    setValidationError(null);
    setFeedback(null);
    draftMutation.mutate(
      {
        notes: buildNotesArray(),
        appreciation_generale: appreciation.trim() || null,
        recommandation,
      },
      {
        onSuccess: () => {
          setFeedback('Brouillon privé enregistré.');
        },
      },
    );
  }

  function handleSubmitGrid(event: SyntheticEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!evaluation) return;
    setValidationError(null);
    setFeedback(null);

    const payload = {
      assigned_critere_ids: evaluation.assigned_critere_ids,
      notes: buildNotesArray(),
      appreciation_generale: appreciation.trim() || null,
      recommandation,
    };

    const parsed = evaluationSubmitPayloadSchema.safeParse(payload);
    if (!parsed.success) {
      setValidationError(
        parsed.error.issues[0]?.message ?? 'Complétez toutes les notes (1..5) et observations.',
      );
      return;
    }

    submitMutation.mutate(parsed.data, {
      onSuccess: () => {
        setFeedback(
          'Grille soumise définitivement. Votre accès au CV de ce candidat est désormais révoqué (contrôle ABAC 403).',
        );
      },
    });
  }

  return (
    <section className="drh-detail-card" aria-label={`Grille d’évaluation version ${versionLabel}`}>
      <header className="drh-detail-card__header">
        <div>
          <div className="drh-detail-card__eyebrow">
            <span>Entretien #{evaluation.entretien_id}</span>
            <span>Candidature #{targetCandidatureId}</span>
            <span className="drh-version-pill">Grille {versionLabel}</span>
          </div>
          <h3 className="drh-detail-card__title">Grille d’évaluation versionnée</h3>
        </div>
        <StatusBadge status={evaluation.statut} />
      </header>

      {feedback ? (
        <div className="drh-banner drh-banner--success" role="status">
          <CheckCircleIcon size={15} />
          <span>{feedback}</span>
        </div>
      ) : null}

      {isLocked ? (
        <div className="drh-callout drh-callout--success">
          <div className="drh-callout__head">
            <ShieldIcon size={16} />
            <strong>Grille soumise ({versionLabel}) — lecture seule & accès CV révoqué</strong>
          </div>
          <p className="drh-callout__text">
            Conformément à la politique ABAC, votre accès au CV de cette candidature a été révoqué
            dès la soumission.
          </p>
          <button
            type="button"
            className="btn btn--secondary btn--sm"
            onClick={() => {
              openPanel({
                id: `doc-viewer-revoked-${String(targetCandidatureId)}`,
                kind: 'document-viewer',
                title: `CV · Candidature #${String(targetCandidatureId)}`,
                subtitle: 'Vérification révocation ABAC (403)',
                payload: { candidature_id: targetCandidatureId },
              });
            }}
          >
            <FileTextIcon size={14} />
            <span>Tenter d’ouvrir le CV (vérifier 403)</span>
          </button>
        </div>
      ) : null}

      <form className="drh-decision-form" onSubmit={handleSubmitGrid} noValidate>
        {criteriaRows.map((row) => {
          const current = notesByCritere[row.critere_id] ?? {
            critere_id: row.critere_id,
            note: row.note,
            observation: row.observation,
          };
          const label = row.critere_libelle ?? `Critère #${String(row.critere_id)}`;
          return (
            <section key={row.critere_id} className="eval-criterion-card">
              <div className="eval-criterion-card__head">
                <div>
                  <strong>{label}</strong>
                  {row.poids !== null ? (
                    <span className="drh-muted"> · Poids {row.poids}%</span>
                  ) : null}
                </div>
                <div
                  className="eval-scale-group"
                  role="radiogroup"
                  aria-label={`Note de 1 à 5 pour ${label}`}
                >
                  {SCORE_SCALE.map((score) => {
                    const isPicked = current.note === score;
                    return (
                      <button
                        key={score}
                        type="button"
                        role="radio"
                        aria-checked={isPicked}
                        disabled={isLocked}
                        className={`eval-scale-btn${isPicked ? ' is-selected' : ''}`}
                        onClick={() => {
                          updateCriterion(row.critere_id, { note: score });
                        }}
                      >
                        {score}
                      </button>
                    );
                  })}
                </div>
              </div>

              <div className="drh-field">
                <label className="drh-field-label" htmlFor={`eval-obs-${String(row.critere_id)}`}>
                  Observation obligatoire *
                </label>
                <textarea
                  id={`eval-obs-${String(row.critere_id)}`}
                  className="drh-textarea"
                  rows={2}
                  disabled={isLocked}
                  value={current.observation}
                  placeholder="Appuyez votre note par des faits observés durant l’entretien."
                  onChange={(event) => {
                    updateCriterion(row.critere_id, { observation: event.target.value });
                  }}
                />
              </div>
            </section>
          );
        })}

        <div className="drh-field">
          <label className="drh-field-label" htmlFor="eval-appreciation">
            Appréciation générale *
          </label>
          <textarea
            id="eval-appreciation"
            className="drh-textarea"
            rows={3}
            disabled={isLocked}
            value={appreciation}
            placeholder="Synthèse qualitative globale sur la candidature."
            onChange={(event) => {
              setAppreciation(event.target.value);
              setValidationError(null);
            }}
          />
        </div>

        <fieldset className="drh-checkbox-fieldset">
          <legend className="drh-field-label">Recommandation finale *</legend>
          <div className="eval-reco-row" role="radiogroup" aria-label="Recommandation finale">
            {RECO_OPTIONS.map((opt) => {
              const isSelected = recommandation === opt;
              return (
                <button
                  key={opt}
                  type="button"
                  role="radio"
                  aria-checked={isSelected}
                  disabled={isLocked}
                  className={`eval-reco-btn eval-reco-btn--${opt}${isSelected ? ' is-selected' : ''}`}
                  onClick={() => {
                    setRecommandation(opt);
                    setValidationError(null);
                  }}
                >
                  {RECOMMANDATION_LABELS[opt]}
                </button>
              );
            })}
          </div>
        </fieldset>

        {!isLocked ? (
          <div className="drh-callout drh-callout--warning">
            <div className="drh-callout__head">
              <AlertTriangleIcon size={15} />
              <strong>Avertissement de révocation immédiate</strong>
            </div>
            <p className="drh-callout__text">
              La soumission définitive fige la grille ({versionLabel}) et révoque immédiatement
              votre accès au CV du candidat (HTTP 403).
            </p>
          </div>
        ) : null}

        {validationError ? (
          <p className="drh-form-error" role="alert">
            {validationError}
          </p>
        ) : null}

        {draftMutation.isError ? (
          <p className="drh-form-error" role="alert">
            {draftMutation.error instanceof ApiError
              ? draftMutation.error.detail
              : 'Impossible d’enregistrer le brouillon.'}
          </p>
        ) : null}

        {submitMutation.isError ? (
          <p className="drh-form-error" role="alert">
            {submitMutation.error instanceof ApiError
              ? submitMutation.error.detail
              : 'Impossible de soumettre la grille.'}
          </p>
        ) : null}

        {!isLocked ? (
          <div className="drh-form-actions">
            <button
              type="button"
              className="btn btn--secondary"
              disabled={draftMutation.isPending || submitMutation.isPending}
              onClick={handleSaveDraft}
            >
              {draftMutation.isPending ? 'Sauvegarde…' : 'Enregistrer le brouillon'}
            </button>
            <button type="submit" className="btn btn--primary" disabled={submitMutation.isPending}>
              {submitMutation.isPending ? 'Soumission…' : 'Soumettre la grille'}
            </button>
          </div>
        ) : null}
      </form>
    </section>
  );
}
