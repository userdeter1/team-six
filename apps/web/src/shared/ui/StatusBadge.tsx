import { AlertTriangleIcon, CheckCircleIcon, HelpCircleIcon, XCircleIcon } from './Icons';

export type StatusTone = 'neutral' | 'info' | 'success' | 'warning' | 'danger' | 'disagreement';

interface StatusMeta {
  label: string;
  tone: StatusTone;
}

/**
 * Référentiel sémantique aligné sur les enums backend (`demandes`, `offres`, `candidatures`,
 * `entretiens`, `evaluations`, `decisions`).
 * Règle UX critique : `PRECISION_DEMANDEE` est ambre (`warning`) — jamais rouge refus.
 */
const STATUS_CATALOG: Readonly<Record<string, StatusMeta>> = {
  // Demandes
  BROUILLON: { label: 'Brouillon', tone: 'neutral' },
  EN_EXAMEN_DRH: { label: 'En examen DRH', tone: 'info' },
  PRECISION_DEMANDEE: { label: 'À préciser', tone: 'warning' },
  REFUSEE: { label: 'Refusée', tone: 'danger' },
  OFFRE_EN_PREPARATION: { label: 'Offre en préparation', tone: 'success' },

  // Offres & stratégies
  STRATEGIE_A_VALIDER: { label: 'Stratégie à valider', tone: 'info' },
  REVISION_STRATEGIE_DEMANDEE: { label: 'Révision demandée', tone: 'warning' },
  OUVERTE_PRESELECTION: { label: 'Ouverte · présélection', tone: 'info' },
  EN_EVALUATION: { label: 'En évaluation', tone: 'info' },
  EN_SYNTHESE: { label: 'En synthèse', tone: 'info' },
  EN_DECISION_FINALE: { label: 'En décision finale', tone: 'info' },
  DESACCORD_A_ARBITRER: { label: 'Désaccord à arbitrer', tone: 'disagreement' },
  CLOTUREE_RETENUE: { label: 'Clôturée · retenue', tone: 'success' },
  CLOTUREE_SANS_SUITE: { label: 'Clôturée sans suite', tone: 'neutral' },
  PROPOSEE: { label: 'Proposée', tone: 'neutral' },
  VALIDEE: { label: 'Validée', tone: 'success' },

  // Candidatures
  RECUE: { label: 'Reçue', tone: 'neutral' },
  EN_ANALYSE: { label: 'En analyse', tone: 'info' },
  PRESELECTIONNEE: { label: 'Présélectionnée', tone: 'info' },
  ECARTEE: { label: 'Écartée', tone: 'danger' },
  ENTRETIEN_PLANIFIE: { label: 'Entretien planifié', tone: 'info' },
  REPORT_A_TRAITER: { label: 'Report à traiter', tone: 'warning' },
  REPROGRAMME: { label: 'Reprogrammé', tone: 'info' },
  EVALUEE: { label: 'Évaluée', tone: 'info' },
  EN_DECISION: { label: 'En décision', tone: 'info' },
  RETENUE: { label: 'Retenue', tone: 'success' },
  NON_RETENUE: { label: 'Non retenue', tone: 'danger' },

  // Entretiens & évaluations
  PROPOSE: { label: 'Proposé', tone: 'neutral' },
  CONFIRME: { label: 'Confirmé', tone: 'success' },
  REALISE: { label: 'Réalisé', tone: 'success' },
  ANNULE: { label: 'Annulé', tone: 'danger' },
  ACCEPTE: { label: 'Accepté', tone: 'success' },
  REFUSE: { label: 'Refusé', tone: 'danger' },
  EXPIRE: { label: 'Expiré', tone: 'danger' },
  ASSIGNEE: { label: 'Assignée', tone: 'neutral' },
  EN_COURS: { label: 'En cours', tone: 'info' },
  SOUMISE: { label: 'Soumise', tone: 'success' },
  REVOQUEE: { label: 'Révoquée', tone: 'danger' },
};

function formatFallbackLabel(status: string): string {
  const cleaned = status.replace(/_/g, ' ').trim().toLowerCase();
  if (cleaned.length === 0) return 'Inconnu';
  return cleaned.charAt(0).toUpperCase() + cleaned.slice(1);
}

function StatusGlyph({ tone }: { tone: StatusTone }) {
  switch (tone) {
    case 'warning':
      return <HelpCircleIcon size={13} />;
    case 'danger':
      return <XCircleIcon size={13} />;
    case 'disagreement':
      return <AlertTriangleIcon size={13} />;
    case 'success':
      return <CheckCircleIcon size={13} />;
    case 'info':
    case 'neutral':
      return <span className="status-badge__dot" aria-hidden="true" />;
  }
}

export interface StatusBadgeProps {
  status: string;
  label?: string;
  tone?: StatusTone;
  className?: string;
}

export function StatusBadge({ status, label, tone, className }: StatusBadgeProps) {
  const meta = STATUS_CATALOG[status];
  const resolvedTone: StatusTone = tone ?? meta?.tone ?? 'neutral';
  const resolvedLabel = label ?? meta?.label ?? formatFallbackLabel(status);
  const classes = ['status-badge', `status-badge--${resolvedTone}`, className]
    .filter(Boolean)
    .join(' ');

  return (
    <span className={classes} data-status={status} data-tone={resolvedTone}>
      <StatusGlyph tone={resolvedTone} />
      <span>{resolvedLabel}</span>
    </span>
  );
}
