import { useState } from 'react';

import type { UserRole } from '@/modules/auth';
import { ApiError } from '@/shared/api/http';
import {
  ArrowRightIcon,
  CheckCircleIcon,
  ClockIcon,
  MailIcon,
  PanelRightIcon,
  ShieldIcon,
  XCircleIcon,
} from '@/shared/ui/Icons';
import { StatusBadge } from '@/shared/ui/StatusBadge';

import { useApproveActionMutation } from '../../api';
import { openPanelFromDirective } from '../../panelBridge';
import type { ActionApprovalResponse, ApprovalCardProps, ApprovalStatus } from '../../schemas';

const STATUS_BADGE_MAP: Readonly<
  Record<ApprovalStatus | 'NOT_FOUND', { label: string; tone: 'warning' | 'success' | 'danger' }>
> = {
  EN_ATTENTE: { label: 'En attente de confirmation', tone: 'warning' },
  CONFIRMEE: { label: 'Confirmée et exécutée', tone: 'success' },
  ANNULEE: { label: 'Refusée / annulée', tone: 'danger' },
  EXPIREE: { label: 'Expirée', tone: 'danger' },
  NOT_FOUND: { label: 'Introuvable', tone: 'danger' },
};

function formatExpiration(isoDate: string | null | undefined): string | null {
  if (!isoDate) return null;
  const parsed = new Date(isoDate);
  if (Number.isNaN(parsed.getTime())) return null;
  return parsed.toLocaleTimeString('fr-FR', { hour: '2-digit', minute: '2-digit' });
}

export interface ApprovalCardViewProps {
  props: ApprovalCardProps;
  userRole: UserRole;
  onResolved?: (response: ActionApprovalResponse) => void;
}

export function ApprovalCard({ props, userRole, onResolved }: ApprovalCardViewProps) {
  const mutation = useApproveActionMutation();
  const [resolvedResponse, setResolvedResponse] = useState<ActionApprovalResponse | null>(null);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [comment, setComment] = useState('');

  const currentStatus: ApprovalStatus | 'NOT_FOUND' = resolvedResponse?.status ?? props.status;
  const isConsumed = currentStatus !== 'EN_ATTENTE';
  const statusMeta = STATUS_BADGE_MAP[currentStatus];
  const expiresLabel = formatExpiration(props.expires_at);

  function handleDecision(decision: 'approve' | 'reject') {
    if (isConsumed || mutation.isPending) return;
    setErrorMessage(null);
    mutation.mutate(
      {
        actionId: props.action_id,
        payload: {
          decision,
          comment: comment.trim() || null,
        },
      },
      {
        onSuccess: (response) => {
          setResolvedResponse(response);
          onResolved?.(response);
        },
        onError: (err) => {
          setErrorMessage(
            err instanceof ApiError
              ? err.detail
              : 'Impossible de transmettre votre confirmation à l’API.',
          );
        },
      },
    );
  }

  return (
    <section
      className={`ai-card ai-card--approval${isConsumed ? ' is-resolved' : ''}`}
      aria-label={`Confirmation humaine requise : ${props.title}`}
    >
      <header className="ai-card__header">
        <div className="ai-card__title-group">
          <span className="ai-card__icon ai-card__icon--warning" aria-hidden="true">
            <ShieldIcon size={15} />
          </span>
          <div>
            <p className="ai-card__eyebrow">
              <span>Porte humaine · {props.action_type}</span>
              {expiresLabel && !isConsumed ? (
                <span className="ai-card__expiry">
                  <ClockIcon size={11} />
                  <span>Expire à {expiresLabel}</span>
                </span>
              ) : null}
            </p>
            <h3 className="ai-card__title">{props.title}</h3>
          </div>
        </div>
        <StatusBadge status={currentStatus} label={statusMeta.label} tone={statusMeta.tone} />
      </header>

      <p className="ai-card__summary">{props.summary}</p>

      {props.effects.length > 0 ? (
        <div className="ai-approval__section">
          <p className="ai-approval__label">Effets prévus si vous confirmez</p>
          <ul className="ai-approval__effects">
            {props.effects.map((effect, idx) => (
              <li key={`${props.action_id}-eff-${String(idx)}`}>{effect}</li>
            ))}
          </ul>
        </div>
      ) : null}

      {props.notified_recipients.length > 0 ? (
        <div className="ai-approval__section">
          <p className="ai-approval__label">
            <MailIcon size={12} />
            <span>Destinataires notifiés</span>
          </p>
          <div className="ai-chip-row">
            {props.notified_recipients.map((recipient) => (
              <span key={recipient} className="ai-chip">
                {recipient}
              </span>
            ))}
          </div>
        </div>
      ) : null}

      {!isConsumed ? (
        <div className="ai-approval__controls">
          <label className="sr-only" htmlFor={`approval-note-${props.action_id}`}>
            Commentaire optionnel
          </label>
          <input
            id={`approval-note-${props.action_id}`}
            type="text"
            className="ai-approval__input"
            placeholder="Commentaire ou motif optionnel (tracé en audit)…"
            value={comment}
            disabled={mutation.isPending}
            onChange={(event) => {
              setComment(event.target.value);
            }}
          />
          <div className="ai-approval__actions">
            <button
              type="button"
              className="btn btn--primary btn--sm"
              disabled={mutation.isPending || isConsumed}
              onClick={() => {
                handleDecision('approve');
              }}
            >
              <CheckCircleIcon size={14} />
              <span>{mutation.isPending ? 'Traitement…' : props.confirm_label}</span>
            </button>
            <button
              type="button"
              className="btn btn--secondary btn--sm"
              disabled={mutation.isPending || isConsumed}
              onClick={() => {
                handleDecision('reject');
              }}
            >
              <XCircleIcon size={14} />
              <span>{props.reject_label}</span>
            </button>
          </div>
        </div>
      ) : null}

      {resolvedResponse ? (
        <div
          className={`ai-approval__result ai-approval__result--${resolvedResponse.status === 'CONFIRMEE' ? 'success' : 'neutral'}`}
          role="status"
        >
          <p>{resolvedResponse.message}</p>
          {resolvedResponse.open_panel ? (
            <button
              type="button"
              className="btn btn--secondary btn--sm"
              onClick={() => {
                if (resolvedResponse.open_panel) {
                  openPanelFromDirective(resolvedResponse.open_panel, userRole);
                }
              }}
            >
              <PanelRightIcon size={14} />
              <span>{resolvedResponse.open_panel.title ?? 'Ouvrir le panneau associé'}</span>
              <ArrowRightIcon size={13} />
            </button>
          ) : null}
        </div>
      ) : null}

      {errorMessage ? (
        <p className="ai-card__error" role="alert">
          {errorMessage}
        </p>
      ) : null}
    </section>
  );
}
