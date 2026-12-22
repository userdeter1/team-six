import { type SyntheticEvent, useState } from 'react';

import { ApiError } from '@/shared/api/http';
import { CloseIcon, XCircleIcon } from '@/shared/ui/Icons';

import { useMotifsEcartQuery, useRejectCandidatureMutation } from './api';
import { rejectCandidaturePayloadSchema } from './schemas';

export interface RejectReasonModalProps {
  candidatureId: number;
  candidateName: string;
  onClose: () => void;
  onRejected: () => void;
}

export function RejectReasonModal({
  candidatureId,
  candidateName,
  onClose,
  onRejected,
}: RejectReasonModalProps) {
  const motifsQuery = useMotifsEcartQuery(true);
  const mutation = useRejectCandidatureMutation(candidatureId);

  const [motifId, setMotifId] = useState('');
  const [motifExplicite, setMotifExplicite] = useState('');
  const [commentaire, setCommentaire] = useState('');
  const [validationError, setValidationError] = useState<string | null>(null);

  function handleSubmit(event: SyntheticEvent<HTMLFormElement>) {
    event.preventDefault();
    setValidationError(null);

    const parsed = rejectCandidaturePayloadSchema.safeParse({
      motif_id: motifId ? Number(motifId) : null,
      motif_explicite: motifExplicite.trim() || null,
      commentaire: commentaire.trim() || null,
    });

    if (!parsed.success) {
      setValidationError(
        parsed.error.issues[0]?.message ?? 'Un motif d’écartement est obligatoire.',
      );
      return;
    }

    mutation.mutate(parsed.data, {
      onSuccess: () => {
        onRejected();
        onClose();
      },
    });
  }

  return (
    <div className="rec-modal-backdrop" role="presentation">
      <div
        className="rec-modal"
        role="dialog"
        aria-modal="true"
        aria-labelledby="reject-modal-title"
      >
        <header className="rec-modal__header">
          <div className="rec-modal__title-row">
            <XCircleIcon size={18} />
            <h3 id="reject-modal-title">Écarter {candidateName}</h3>
          </div>
          <button
            type="button"
            className="icon-btn"
            aria-label="Fermer la fenêtre d’écartement"
            onClick={onClose}
          >
            <CloseIcon size={16} />
          </button>
        </header>

        <form className="rec-modal__body" onSubmit={handleSubmit} noValidate>
          <p className="drh-muted">
            Un motif explicite est obligatoire pour écarter cette candidature (traçabilité RG-15 et
            notification candidat).
          </p>

          <div className="drh-field">
            <label className="drh-field-label" htmlFor="reject-motif-ref">
              Motif de référence
            </label>
            <select
              id="reject-motif-ref"
              className="drh-select"
              value={motifId}
              onChange={(event) => {
                setMotifId(event.target.value);
                setValidationError(null);
              }}
            >
              <option value="">Choisir un motif référentiel…</option>
              {(motifsQuery.data ?? []).map((motif) => (
                <option key={motif.id} value={String(motif.id)}>
                  {motif.libelle}
                </option>
              ))}
            </select>
          </div>

          <div className="drh-field">
            <label className="drh-field-label" htmlFor="reject-motif-explicite">
              Motif explicite {motifId ? '(facultatif)' : '*'}
            </label>
            <textarea
              id="reject-motif-explicite"
              className="drh-textarea"
              rows={2}
              value={motifExplicite}
              placeholder="Ex. : Expérience pratique sur Power BI absente du parcours."
              onChange={(event) => {
                setMotifExplicite(event.target.value);
                setValidationError(null);
              }}
            />
          </div>

          <div className="drh-field">
            <label className="drh-field-label" htmlFor="reject-commentaire">
              Commentaire interne (optionnel)
            </label>
            <textarea
              id="reject-commentaire"
              className="drh-textarea"
              rows={2}
              value={commentaire}
              onChange={(event) => {
                setCommentaire(event.target.value);
              }}
            />
          </div>

          {validationError ? (
            <p className="drh-form-error" role="alert">
              {validationError}
            </p>
          ) : null}

          {mutation.isError ? (
            <p className="drh-form-error" role="alert">
              {mutation.error instanceof ApiError
                ? mutation.error.detail
                : 'Impossible d’écarter cette candidature.'}
            </p>
          ) : null}

          <div className="drh-form-actions">
            <button type="button" className="btn btn--secondary btn--sm" onClick={onClose}>
              Annuler
            </button>
            <button type="submit" className="btn btn--danger btn--sm" disabled={mutation.isPending}>
              {mutation.isPending ? 'Enregistrement…' : 'Confirmer l’écart'}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
