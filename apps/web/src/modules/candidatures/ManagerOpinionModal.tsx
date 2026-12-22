import { type SyntheticEvent, useState } from 'react';

import { ApiError } from '@/shared/api/http';
import { CloseIcon, MessageIcon } from '@/shared/ui/Icons';

import { useRequestAvisManagerMutation } from './api';
import { avisManagerCreatePayloadSchema } from './schemas';

export interface ManagerOpinionModalProps {
  candidatureId: number;
  candidateName: string;
  onClose: () => void;
  onSent: () => void;
}

export function ManagerOpinionModal({
  candidatureId,
  candidateName,
  onClose,
  onSent,
}: ManagerOpinionModalProps) {
  const mutation = useRequestAvisManagerMutation(candidatureId);
  const [question, setQuestion] = useState('');
  const [validationError, setValidationError] = useState<string | null>(null);

  function handleSubmit(event: SyntheticEvent<HTMLFormElement>) {
    event.preventDefault();
    setValidationError(null);

    const parsed = avisManagerCreatePayloadSchema.safeParse({ question });
    if (!parsed.success) {
      setValidationError(
        parsed.error.issues[0]?.message ?? 'Formulez une question pour le manager.',
      );
      return;
    }

    mutation.mutate(parsed.data, {
      onSuccess: () => {
        onSent();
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
        aria-labelledby="manager-opinion-modal-title"
      >
        <header className="rec-modal__header">
          <div className="rec-modal__title-row">
            <MessageIcon size={17} />
            <h3 id="manager-opinion-modal-title">Avis manager · {candidateName}</h3>
          </div>
          <button
            type="button"
            className="icon-btn"
            aria-label="Fermer la fenêtre d’avis manager"
            onClick={onClose}
          >
            <CloseIcon size={16} />
          </button>
        </header>

        <form className="rec-modal__body" onSubmit={handleSubmit} noValidate>
          <p className="drh-muted">
            Demande non bloquante : le manager pourra donner son avis consultatif (Favorable,
            Réserves ou Défavorable).
          </p>

          <div className="drh-field">
            <label className="drh-field-label" htmlFor="manager-opinion-question">
              Question adressée au manager *
            </label>
            <textarea
              id="manager-opinion-question"
              className="drh-textarea"
              rows={3}
              value={question}
              placeholder="Ex. : Ce profil vient du secteur télécom plutôt que bancaire, souhaitez-vous tout de même le recevoir en entretien ?"
              onChange={(event) => {
                setQuestion(event.target.value);
                setValidationError(null);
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
                : 'Impossible d’envoyer la demande d’avis.'}
            </p>
          ) : null}

          <div className="drh-form-actions">
            <button type="button" className="btn btn--secondary btn--sm" onClick={onClose}>
              Annuler
            </button>
            <button
              type="submit"
              className="btn btn--primary btn--sm"
              disabled={mutation.isPending}
            >
              {mutation.isPending ? 'Envoi…' : 'Envoyer au manager'}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
