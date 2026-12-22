import type { ReactNode } from 'react';

import { AlertTriangleIcon, RefreshIcon } from './Icons';

export interface LoadingStateProps {
  label?: string;
  compact?: boolean;
  className?: string;
}

export function LoadingState({
  label = 'Chargement en cours…',
  compact = false,
  className,
}: LoadingStateProps) {
  const classes = [
    'state-view',
    'state-view--loading',
    compact ? 'state-view--compact' : '',
    className,
  ]
    .filter(Boolean)
    .join(' ');

  return (
    <div className={classes} role="status" aria-live="polite">
      <span className="spinner" aria-hidden="true" />
      <p className="state-view__label">{label}</p>
    </div>
  );
}

export interface ErrorStateProps {
  title?: string;
  message: string;
  onRetry?: () => void;
  retryLabel?: string;
  className?: string;
}

export function ErrorState({
  title = 'Une erreur est survenue',
  message,
  onRetry,
  retryLabel = 'Réessayer',
  className,
}: ErrorStateProps) {
  const classes = ['state-view', 'state-view--error', className].filter(Boolean).join(' ');

  return (
    <div className={classes} role="alert">
      <span className="state-view__icon state-view__icon--error" aria-hidden="true">
        <AlertTriangleIcon size={18} />
      </span>
      <h3 className="state-view__title">{title}</h3>
      <p className="state-view__description">{message}</p>
      {onRetry ? (
        <button type="button" className="btn btn--secondary btn--sm" onClick={onRetry}>
          <RefreshIcon size={14} />
          <span>{retryLabel}</span>
        </button>
      ) : null}
    </div>
  );
}

export interface EmptyStateProps {
  title: string;
  description?: string;
  icon?: ReactNode;
  action?: ReactNode;
  className?: string;
}

export function EmptyState({ title, description, icon, action, className }: EmptyStateProps) {
  const classes = ['state-view', 'state-view--empty', className].filter(Boolean).join(' ');

  return (
    <div className={classes}>
      {icon ? (
        <span className="state-view__icon" aria-hidden="true">
          {icon}
        </span>
      ) : null}
      <h3 className="state-view__title">{title}</h3>
      {description ? <p className="state-view__description">{description}</p> : null}
      {action ? <div className="state-view__action">{action}</div> : null}
    </div>
  );
}
