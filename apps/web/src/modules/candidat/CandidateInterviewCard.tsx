import { type SyntheticEvent, useMemo, useState } from 'react';

import { ApiError } from '@/shared/api/http';
import {
  AlertTriangleIcon,
  CalendarIcon,
  CheckCircleIcon,
  ClockIcon,
  ExternalLinkIcon,
  HelpCircleIcon,
} from '@/shared/ui/Icons';
import { StatusBadge } from '@/shared/ui/StatusBadge';

import { useCandidateInterviewResponseMutation } from './api';
import {
  type CandidateResponseAction,
  DEFAULT_PREPARATION_CONSIGNES,
  type EntretienRead,
  INTERVIEW_MODALITE_LABELS,
  INTERVIEW_STATUS_LABELS,
  INTERVIEW_TYPE_LABELS,
  type ProposedSlotRead,
  candidateResponsePayloadSchema,
} from './schemas';

function formatFullDateTime(debutIso: string, finIso: string): string {
  const start = new Date(debutIso);
  const end = new Date(finIso);
  if (Number.isNaN(start.getTime()) || Number.isNaN(end.getTime())) {
    return `${debutIso} – ${finIso}`;
  }
  const dayLabel = new Intl.DateTimeFormat('fr-FR', {
    weekday: 'long',
    day: 'numeric',
    month: 'long',
    year: 'numeric',
  }).format(start);
  const startTime = new Intl.DateTimeFormat('fr-FR', {
    hour: '2-digit',
    minute: '2-digit',
  }).format(start);
  const endTime = new Intl.DateTimeFormat('fr-FR', {
    hour: '2-digit',
    minute: '2-digit',
  }).format(end);
  const capitalized = dayLabel.charAt(0).toUpperCase() + dayLabel.slice(1);
  return `${capitalized} · ${startTime} – ${endTime}`;
}

function isHttpUrl(value: string): boolean {
  try {
    const parsed = new URL(value);
    return parsed.protocol === 'http:' || parsed.protocol === 'https:';
  } catch {
    return false;
  }
}

export interface CandidateInterviewCardProps {
  entretien: EntretienRead;
  offreTitre?: string | null;
  slotToken?: string | null;
  onResponded?: (updated: EntretienRead) => void;
}

export function CandidateInterviewCard({
  entretien,
  offreTitre = null,
  slotToken = null,
  onResponded,
}: CandidateInterviewCardProps) {
  const [liveEntretien, setLiveEntretien] = useState<EntretienRead>(entretien);

  const activeSlots = useMemo(
    () => liveEntretien.proposed_slots.filter((slot) => slot.statut === 'PROPOSE'),
    [liveEntretien.proposed_slots],
  );
  const primarySlot: ProposedSlotRead | null = useMemo(
    () => activeSlots.find((slot) => slot.is_primary) ?? activeSlots[0] ?? null,
    [activeSlots],
  );
  const alternativeSlots = useMemo(
    () => activeSlots.filter((slot) => slot.id !== primarySlot?.id),
    [activeSlots, primarySlot],
  );

  const [selectedAction, setSelectedAction] = useState<CandidateResponseAction | ''>('');
  const [selectedSlotId, setSelectedSlotId] = useState<number | null>(
    alternativeSlots[0]?.id ?? null,
  );
  const [commentaire, setCommentaire] = useState('');
  const [validationError, setValidationError] = useState<string | null>(null);
  const [confirmationBanner, setConfirmationBanner] = useState<{
    title: string;
    detail: string;
    tone: 'success' | 'warning';
  } | null>(null);

  const mutation = useCandidateInterviewResponseMutation(liveEntretien.id);

  const canRespond =
    (liveEntretien.statut === 'PROPOSE' || liveEntretien.statut === 'REPROGRAMME') &&
    activeSlots.length > 0 &&
    confirmationBanner === null;

  const isSubmitBlocked =
    mutation.isPending ||
    selectedAction === '' ||
    (selectedAction === 'CHOISIR_PLAGE' && selectedSlotId === null);

  function handleSubmit(event: SyntheticEvent<HTMLFormElement>) {
    event.preventDefault();
    setValidationError(null);

    if (selectedAction === '') {
      setValidationError('Veuillez sélectionner une réponse parmi les options proposées.');
      return;
    }

    const parsed = candidateResponsePayloadSchema.safeParse({
      action: selectedAction,
      proposed_slot_id: selectedAction === 'CHOISIR_PLAGE' ? selectedSlotId : null,
      token: slotToken ?? null,
      commentaire: commentaire.trim() || null,
    });

    if (!parsed.success) {
      setValidationError(parsed.error.issues[0]?.message ?? 'Veuillez vérifier votre sélection.');
      return;
    }

    mutation.mutate(parsed.data, {
      onSuccess: (updated) => {
        setLiveEntretien(updated);
        onResponded?.(updated);
        if (updated.statut === 'REPORT_A_TRAITER') {
          setConfirmationBanner({
            title: 'Demande de report enregistrée',
            detail:
              'Notre évaluateur interne a été immédiatement alerté. Vous recevrez un nouvel e-mail avec d’autres plages horaires dès que possible.',
            tone: 'warning',
          });
        } else {
          setConfirmationBanner({
            title: 'Créneau confirmé',
            detail: `Votre entretien est confirmé pour le ${formatFullDateTime(updated.debut, updated.fin)}. Un e-mail récapitulatif vient de vous être envoyé.`,
            tone: 'success',
          });
        }
      },
    });
  }

  const locationIsLink = isHttpUrl(liveEntretien.lieu_ou_lien);

  return (
    <article
      className="cand-interview-card"
      aria-label={`Entretien ${INTERVIEW_TYPE_LABELS[liveEntretien.type]}`}
    >
      <header className="cand-interview-card__head">
        <div className="cand-interview-card__titles">
          {offreTitre ? <p className="cand-interview-card__offer">{offreTitre}</p> : null}
          <h3 className="cand-interview-card__title">
            <CalendarIcon size={16} />
            <span>{INTERVIEW_TYPE_LABELS[liveEntretien.type]}</span>
          </h3>
        </div>
        <StatusBadge
          status={liveEntretien.statut}
          label={INTERVIEW_STATUS_LABELS[liveEntretien.statut]}
        />
      </header>

      <dl className="cand-interview-details">
        <div>
          <dt>Date et heure</dt>
          <dd className="cand-interview-details__strong">
            {formatFullDateTime(liveEntretien.debut, liveEntretien.fin)}
          </dd>
        </div>
        <div>
          <dt>Type</dt>
          <dd>{INTERVIEW_TYPE_LABELS[liveEntretien.type]}</dd>
        </div>
        <div>
          <dt>Durée</dt>
          <dd>
            <span className="cand-inline-meta">
              <ClockIcon size={13} />
              <span>{liveEntretien.duree_minutes} minutes</span>
            </span>
          </dd>
        </div>
        <div>
          <dt>{liveEntretien.modalite === 'visio' ? 'Visioconférence' : 'Lieu'}</dt>
          <dd>
            <span>{INTERVIEW_MODALITE_LABELS[liveEntretien.modalite]} · </span>
            {locationIsLink ? (
              <a
                href={liveEntretien.lieu_ou_lien}
                target="_blank"
                rel="noopener noreferrer"
                className="cand-external-link"
              >
                <span>Rejoindre la visioconférence</span>
                <ExternalLinkIcon size={12} />
              </a>
            ) : (
              <span>{liveEntretien.lieu_ou_lien}</span>
            )}
          </dd>
        </div>
        <div className="cand-interview-details__full">
          <dt>Consignes de préparation</dt>
          <dd>{liveEntretien.consignes_candidat ?? DEFAULT_PREPARATION_CONSIGNES}</dd>
        </div>
      </dl>

      {confirmationBanner ? (
        <div
          className={`cand-status-banner cand-status-banner--${confirmationBanner.tone}`}
          role="status"
        >
          {confirmationBanner.tone === 'success' ? (
            <CheckCircleIcon size={18} />
          ) : (
            <HelpCircleIcon size={18} />
          )}
          <div>
            <strong>{confirmationBanner.title}</strong>
            <p>{confirmationBanner.detail}</p>
          </div>
        </div>
      ) : liveEntretien.statut === 'CONFIRME' ? (
        <div className="cand-status-banner cand-status-banner--success" role="status">
          <CheckCircleIcon size={18} />
          <div>
            <strong>Créneau confirmé</strong>
            <p>
              Rendez-vous confirmé le {formatFullDateTime(liveEntretien.debut, liveEntretien.fin)}.
              Ce créneau fait foi.
            </p>
          </div>
        </div>
      ) : liveEntretien.statut === 'REPORT_A_TRAITER' ? (
        <div className="cand-status-banner cand-status-banner--warning" role="status">
          <AlertTriangleIcon size={18} />
          <div>
            <strong>Demande de report en cours de traitement</strong>
            <p>
              L’évaluateur interne est alerté et prépare de nouvelles plages horaires. Vous recevrez
              un e-mail dès qu’un nouveau créneau sera disponible.
            </p>
          </div>
        </div>
      ) : canRespond ? (
        <form className="cand-slot-form" onSubmit={handleSubmit} noValidate>
          <fieldset className="cand-slot-fieldset">
            <legend className="cand-slot-legend">Votre réponse sur ce créneau</legend>

            {primarySlot ? (
              <label
                className={`cand-radio-option${selectedAction === 'CONFIRMER' ? ' is-selected' : ''}`}
              >
                <input
                  type="radio"
                  name={`interview-action-${String(liveEntretien.id)}`}
                  checked={selectedAction === 'CONFIRMER'}
                  onChange={() => {
                    setSelectedAction('CONFIRMER');
                    setValidationError(null);
                  }}
                />
                <span className="cand-radio-option__body">
                  <strong>Confirmer le créneau principal</strong>
                  <span className="cand-radio-option__sub">
                    {formatFullDateTime(primarySlot.debut, primarySlot.fin)}
                  </span>
                </span>
              </label>
            ) : null}

            {alternativeSlots.length > 0 ? (
              <label
                className={`cand-radio-option${selectedAction === 'CHOISIR_PLAGE' ? ' is-selected' : ''}`}
              >
                <input
                  type="radio"
                  name={`interview-action-${String(liveEntretien.id)}`}
                  checked={selectedAction === 'CHOISIR_PLAGE'}
                  onChange={() => {
                    setSelectedAction('CHOISIR_PLAGE');
                    if (selectedSlotId === null) {
                      setSelectedSlotId(alternativeSlots[0]?.id ?? null);
                    }
                    setValidationError(null);
                  }}
                />
                <span className="cand-radio-option__body">
                  <strong>Choisir une autre plage proposée</strong>
                  <span className="cand-radio-option__sub">
                    {alternativeSlots.length} autre{alternativeSlots.length > 1 ? 's' : ''} plage
                    {alternativeSlots.length > 1 ? 's' : ''} disponible
                    {alternativeSlots.length > 1 ? 's' : ''} ci-dessous
                  </span>
                </span>
              </label>
            ) : null}

            {selectedAction === 'CHOISIR_PLAGE' && alternativeSlots.length > 0 ? (
              <div
                className="cand-alt-slots"
                role="radiogroup"
                aria-label="Autres plages proposées"
              >
                {alternativeSlots.map((slot, idx) => {
                  const isPicked = selectedSlotId === slot.id;
                  return (
                    <label
                      key={slot.id}
                      className={`cand-slot-card${isPicked ? ' is-selected' : ''}`}
                    >
                      <input
                        type="radio"
                        name={`interview-slot-${String(liveEntretien.id)}`}
                        checked={isPicked}
                        onChange={() => {
                          setSelectedSlotId(slot.id);
                          setValidationError(null);
                        }}
                      />
                      <span>
                        <span className="cand-slot-card__eyebrow">Plage proposée #{idx + 2}</span>
                        <strong>{formatFullDateTime(slot.debut, slot.fin)}</strong>
                      </span>
                    </label>
                  );
                })}
              </div>
            ) : null}

            <label
              className={`cand-radio-option cand-radio-option--warning${
                selectedAction === 'AUCUNE_PLAGE' ? ' is-selected' : ''
              }`}
            >
              <input
                type="radio"
                name={`interview-action-${String(liveEntretien.id)}`}
                checked={selectedAction === 'AUCUNE_PLAGE'}
                onChange={() => {
                  setSelectedAction('AUCUNE_PLAGE');
                  setValidationError(null);
                }}
              />
              <span className="cand-radio-option__body">
                <strong>Aucune plage ne convient</strong>
                <span className="cand-radio-option__sub">
                  Alerte notre évaluateur interne pour vous proposer de nouveaux créneaux par
                  e-mail.
                </span>
              </span>
            </label>
          </fieldset>

          <div className="cand-comment-field">
            <label htmlFor={`cand-comment-${String(liveEntretien.id)}`}>
              Message complémentaire (facultatif)
            </label>
            <textarea
              id={`cand-comment-${String(liveEntretien.id)}`}
              className="cand-textarea"
              rows={2}
              maxLength={500}
              value={commentaire}
              placeholder="Ex. : Merci de privilégier les matinées ou les lundis / mardis."
              onChange={(event) => {
                setCommentaire(event.target.value);
              }}
            />
            <span className="cand-char-count">{commentaire.length} sur 500 caractères</span>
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
                : 'Impossible d’enregistrer votre réponse pour le moment.'}
            </p>
          ) : null}

          <button
            type="submit"
            className="btn btn--primary cand-submit-btn"
            disabled={isSubmitBlocked}
          >
            {mutation.isPending
              ? 'Enregistrement…'
              : selectedAction === 'CONFIRMER'
                ? 'Confirmer ce créneau'
                : selectedAction === 'CHOISIR_PLAGE'
                  ? 'Valider cette plage'
                  : selectedAction === 'AUCUNE_PLAGE'
                    ? 'Signaler qu’aucune plage ne convient'
                    : 'Envoyer ma réponse'}
          </button>
        </form>
      ) : null}
    </article>
  );
}
