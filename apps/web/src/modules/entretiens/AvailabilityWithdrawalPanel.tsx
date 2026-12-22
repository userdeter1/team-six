import { type SyntheticEvent, useMemo, useState } from 'react';

import { ApiError } from '@/shared/api/http';
import { prefillChatPrompt } from '@/shared/panelStore';
import {
  AlertTriangleIcon,
  CheckCircleIcon,
  ClockIcon,
  MessageIcon,
  PlusIcon,
} from '@/shared/ui/Icons';
import { ErrorState, LoadingState } from '@/shared/ui/StateViews';

import {
  useCreateDisponibiliteMutation,
  useDeleteDisponibiliteMutation,
  useDesistementMutation,
  useDisponibilitesQuery,
} from './api';
import { availabilitySlotCreateSchema, desistementCreateSchema } from './schemas';

function formatSlot(debutIso: string, finIso: string): string {
  const start = new Date(debutIso);
  const end = new Date(finIso);
  if (Number.isNaN(start.getTime()) || Number.isNaN(end.getTime())) return debutIso;
  const day = new Intl.DateTimeFormat('fr-FR', {
    weekday: 'short',
    day: '2-digit',
    month: 'short',
  }).format(start);
  const t1 = new Intl.DateTimeFormat('fr-FR', { hour: '2-digit', minute: '2-digit' }).format(start);
  const t2 = new Intl.DateTimeFormat('fr-FR', { hour: '2-digit', minute: '2-digit' }).format(end);
  return `${day} · ${t1}–${t2}`;
}

export function AvailabilityWithdrawalPanel() {
  const disposQuery = useDisponibilitesQuery({ limit: 50 });
  const createMutation = useCreateDisponibiliteMutation();
  const deleteMutation = useDeleteDisponibiliteMutation();
  const desistementMutation = useDesistementMutation();

  const [slotStart, setSlotStart] = useState('');
  const [slotEnd, setSlotEnd] = useState('');
  const [slotError, setSlotError] = useState<string | null>(null);
  const [slotSuccess, setSlotSuccess] = useState<string | null>(null);

  const [urgentStart, setUrgentStart] = useState('');
  const [urgentEnd, setUrgentEnd] = useState('');
  const [urgentMotif, setUrgentMotif] = useState('');
  const [urgentError, setUrgentError] = useState<string | null>(null);
  const [urgentSuccess, setUrgentSuccess] = useState<string | null>(null);

  const slots = useMemo(() => disposQuery.data?.items ?? [], [disposQuery.data]);

  function handleCreateSlot(event: SyntheticEvent<HTMLFormElement>) {
    event.preventDefault();
    setSlotError(null);
    setSlotSuccess(null);

    const parsed = availabilitySlotCreateSchema.safeParse({
      debut: slotStart,
      fin: slotEnd,
      disponible: true,
    });
    if (!parsed.success) {
      setSlotError(parsed.error.issues[0]?.message ?? 'Plage horaire invalide.');
      return;
    }

    createMutation.mutate(parsed.data, {
      onSuccess: () => {
        setSlotStart('');
        setSlotEnd('');
        setSlotSuccess('Plage de disponibilité enregistrée.');
      },
    });
  }

  function handleUrgentSubmit(event: SyntheticEvent<HTMLFormElement>) {
    event.preventDefault();
    setUrgentError(null);
    setUrgentSuccess(null);

    const parsed = desistementCreateSchema.safeParse({
      debut: urgentStart,
      fin: urgentEnd,
      motif: urgentMotif,
    });
    if (!parsed.success) {
      setUrgentError(parsed.error.issues[0]?.message ?? 'Veuillez préciser la plage et le motif.');
      return;
    }

    desistementMutation.mutate(parsed.data, {
      onSuccess: (res) => {
        setUrgentStart('');
        setUrgentEnd('');
        setUrgentMotif('');
        setUrgentSuccess(
          `Désistement enregistré : ${String(res.impacted_count)} entretien(s) basculé(s) en REPORT_A_TRAITER et évaluateur interne alerté.`,
        );
      },
    });
  }

  function handleUrgentChatPrefill() {
    const detail =
      urgentMotif.trim().length > 0
        ? `Motif : ${urgentMotif.trim()}.`
        : 'Motif : empêchement client de dernière minute.';
    prefillChatPrompt(
      `Désistement d’urgence : je ne suis plus disponible sur mon créneau d’entretien. ${detail} Déclare mon indisponibilité et lance la reprogrammation.`,
    );
  }

  return (
    <div className="drh-panel">
      <section className="drh-detail-card" aria-label="Déclaration de disponibilités">
        <div className="drh-section-heading">
          <h4>Déclarer une plage disponible</h4>
          <p className="drh-muted">
            Vos créneaux libres servent au calcul des plages Option B sans conflit (RG-20).
          </p>
        </div>

        <form className="drh-subform" onSubmit={handleCreateSlot} noValidate>
          <div className="drh-filters">
            <div className="drh-filter-field">
              <label htmlFor="eval-dispo-start">Début *</label>
              <input
                id="eval-dispo-start"
                type="datetime-local"
                className="drh-input"
                value={slotStart}
                onChange={(event) => {
                  setSlotStart(event.target.value);
                  setSlotError(null);
                }}
              />
            </div>
            <div className="drh-filter-field">
              <label htmlFor="eval-dispo-end">Fin *</label>
              <input
                id="eval-dispo-end"
                type="datetime-local"
                className="drh-input"
                value={slotEnd}
                onChange={(event) => {
                  setSlotEnd(event.target.value);
                  setSlotError(null);
                }}
              />
            </div>
          </div>

          {slotError ? (
            <p className="drh-form-error" role="alert">
              {slotError}
            </p>
          ) : null}

          {createMutation.isError ? (
            <p className="drh-form-error" role="alert">
              {createMutation.error instanceof ApiError
                ? createMutation.error.detail
                : 'Impossible d’enregistrer cette plage.'}
            </p>
          ) : null}

          {slotSuccess ? (
            <div className="drh-banner drh-banner--success" role="status">
              <CheckCircleIcon size={15} />
              <span>{slotSuccess}</span>
            </div>
          ) : null}

          <div className="drh-form-actions">
            <button
              type="submit"
              className="btn btn--primary btn--sm"
              disabled={createMutation.isPending}
            >
              <PlusIcon size={14} />
              <span>{createMutation.isPending ? 'Ajout…' : 'Ajouter la plage'}</span>
            </button>
          </div>
        </form>

        <div className="drh-text-block">
          <h4>Plages enregistrées ({slots.length})</h4>
          {disposQuery.isPending ? (
            <LoadingState label="Chargement de vos disponibilités…" compact />
          ) : disposQuery.isError ? (
            <ErrorState
              title="Disponibilités indisponibles"
              message={
                disposQuery.error instanceof ApiError
                  ? disposQuery.error.detail
                  : 'Erreur de chargement.'
              }
              onRetry={() => {
                void disposQuery.refetch();
              }}
            />
          ) : slots.length === 0 ? (
            <p className="drh-muted">Aucune plage déclarée pour le moment.</p>
          ) : (
            <ul className="drh-history-list">
              {slots.map((slot) => (
                <li key={slot.id} className="drh-history-item">
                  <div className="drh-history-item__top">
                    <span>
                      <ClockIcon size={12} /> {formatSlot(slot.debut, slot.fin)}
                    </span>
                    <div className="eval-badges-row">
                      <span
                        className={
                          slot.disponible
                            ? 'drh-lock-pill'
                            : 'eval-flag-pill eval-flag-pill--danger'
                        }
                      >
                        {slot.disponible ? 'Disponible' : 'Indisponible'}
                      </span>
                      <button
                        type="button"
                        className="btn-link btn-link--danger"
                        disabled={deleteMutation.isPending}
                        onClick={() => {
                          deleteMutation.mutate(slot.id);
                        }}
                      >
                        Supprimer
                      </button>
                    </div>
                  </div>
                </li>
              ))}
            </ul>
          )}
        </div>
      </section>

      <section className="drh-callout drh-callout--disagreement" aria-label="Désistement d’urgence">
        <div className="drh-callout__head">
          <AlertTriangleIcon size={16} />
          <strong>Désistement d’urgence (reprogrammation automatique)</strong>
        </div>
        <p className="drh-callout__text">
          En cas d’imprévu (cas Mehdi), déclarez votre empêchement ou pré-remplissez directement le
          message dans le chat A6 pour prévenir l’évaluateur interne et les candidats.
        </p>

        <button
          type="button"
          className="btn btn--secondary btn--sm"
          onClick={handleUrgentChatPrefill}
        >
          <MessageIcon size={14} />
          <span>Pré-remplir le désistement dans le chat (A6)</span>
        </button>

        <form className="drh-subform" onSubmit={handleUrgentSubmit} noValidate>
          <div className="drh-filters">
            <div className="drh-filter-field">
              <label htmlFor="eval-urgent-start">Début empêchement *</label>
              <input
                id="eval-urgent-start"
                type="datetime-local"
                className="drh-input"
                value={urgentStart}
                onChange={(event) => {
                  setUrgentStart(event.target.value);
                  setUrgentError(null);
                }}
              />
            </div>
            <div className="drh-filter-field">
              <label htmlFor="eval-urgent-end">Fin empêchement *</label>
              <input
                id="eval-urgent-end"
                type="datetime-local"
                className="drh-input"
                value={urgentEnd}
                onChange={(event) => {
                  setUrgentEnd(event.target.value);
                  setUrgentError(null);
                }}
              />
            </div>
          </div>

          <div className="drh-field">
            <label className="drh-field-label" htmlFor="eval-urgent-motif">
              Motif du désistement *
            </label>
            <textarea
              id="eval-urgent-motif"
              className="drh-textarea"
              rows={2}
              value={urgentMotif}
              placeholder="Ex. : Déplacement client urgent mardi après-midi."
              onChange={(event) => {
                setUrgentMotif(event.target.value);
                setUrgentError(null);
              }}
            />
          </div>

          {urgentError ? (
            <p className="drh-form-error" role="alert">
              {urgentError}
            </p>
          ) : null}

          {desistementMutation.isError ? (
            <p className="drh-form-error" role="alert">
              {desistementMutation.error instanceof ApiError
                ? desistementMutation.error.detail
                : 'Impossible d’enregistrer le désistement.'}
            </p>
          ) : null}

          {urgentSuccess ? (
            <div className="drh-banner drh-banner--success" role="status">
              <CheckCircleIcon size={15} />
              <span>{urgentSuccess}</span>
            </div>
          ) : null}

          <div className="drh-form-actions">
            <button
              type="submit"
              className="btn btn--danger btn--sm"
              disabled={desistementMutation.isPending}
            >
              {desistementMutation.isPending ? 'Enregistrement…' : 'Déclarer le désistement'}
            </button>
          </div>
        </form>
      </section>
    </div>
  );
}
