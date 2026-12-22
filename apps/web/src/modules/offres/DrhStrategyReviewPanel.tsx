import { type SyntheticEvent, useMemo, useState } from 'react';

import { ApiError } from '@/shared/api/http';
import { openPanel } from '@/shared/panelStore';
import {
  AlertTriangleIcon,
  BriefcaseIcon,
  CheckCircleIcon,
  CompassIcon,
  HelpCircleIcon,
  ShieldIcon,
} from '@/shared/ui/Icons';
import { EmptyState, ErrorState, LoadingState } from '@/shared/ui/StateViews';
import { StatusBadge } from '@/shared/ui/StatusBadge';

import { useOffreDetailQuery, useOffresQuery, useValiderStrategieMutation } from './api';
import {
  CANAL_DIFFUSION_LABELS,
  type DiffusionStrategyRead,
  type OffreDetailRead,
  type OffreStatus,
  PIECE_REQUISE_LABELS,
  type StrategieValidationDecision,
  validerStrategiePayloadSchema,
} from './schemas';

function formatDate(iso: string | null | undefined): string {
  if (!iso) return '—';
  const parsed = new Date(iso);
  if (Number.isNaN(parsed.getTime())) return iso;
  return new Intl.DateTimeFormat('fr-FR', {
    day: '2-digit',
    month: 'short',
    year: 'numeric',
  }).format(parsed);
}

function hasCabinetDetails(strategy: DiffusionStrategyRead): boolean {
  return (
    strategy.canaux.includes('CABINET_SPECIALISE') ||
    Boolean(strategy.cabinet_nom_ou_type) ||
    Boolean(strategy.motif_penurie) ||
    Boolean(strategy.delai_budget_indicatif)
  );
}

interface StrategyDecisionFormProps {
  detail: OffreDetailRead;
  onSuccessMessage: (message: string) => void;
}

function StrategyDecisionForm({ detail, onSuccessMessage }: StrategyDecisionFormProps) {
  const [decision, setDecision] = useState<StrategieValidationDecision>('VALIDER');
  const [motifRevision, setMotifRevision] = useState('');
  const [validationError, setValidationError] = useState<string | null>(null);

  const mutation = useValiderStrategieMutation(detail.id);

  function handleSubmit(event: SyntheticEvent<HTMLFormElement>) {
    event.preventDefault();
    setValidationError(null);

    const parsed = validerStrategiePayloadSchema.safeParse({
      decision,
      motif_revision: motifRevision.trim() || null,
    });

    if (!parsed.success) {
      setValidationError(
        parsed.error.issues[0]?.message ?? 'Veuillez renseigner un motif de révision.',
      );
      return;
    }

    mutation.mutate(parsed.data, {
      onSuccess: (updated) => {
        setMotifRevision('');
        if (updated.statut === 'OUVERTE_PRESELECTION') {
          onSuccessMessage(
            `Stratégie validée : l’offre #${String(updated.id)} passe au statut « Ouverte · présélection ».`,
          );
        } else {
          onSuccessMessage(
            `Révision demandée sur l’offre #${String(updated.id)} : le recruteur a été notifié avec votre motif.`,
          );
        }
      },
    });
  }

  return (
    <form className="drh-decision-form" onSubmit={handleSubmit} noValidate>
      <div className="drh-section-heading">
        <h4>Arbitrage DRH sur la stratégie de diffusion</h4>
        <p className="drh-muted">
          La validation ouvre immédiatement la campagne à la présélection (
          <code>OUVERTE_PRESELECTION</code>).
        </p>
      </div>

      <div
        className="drh-choice-grid drh-choice-grid--two"
        role="radiogroup"
        aria-label="Décision sur la stratégie"
      >
        <button
          type="button"
          role="radio"
          aria-checked={decision === 'VALIDER'}
          className={`drh-choice-card drh-choice-card--success${decision === 'VALIDER' ? ' is-selected' : ''}`}
          onClick={() => {
            setDecision('VALIDER');
            setValidationError(null);
          }}
        >
          <span className="drh-choice-card__head">
            <CheckCircleIcon size={15} />
            <strong>Valider la stratégie</strong>
          </span>
          <span className="drh-choice-card__desc">
            Autorise la diffusion sur les canaux choisis et ouvre la présélection.
          </span>
        </button>

        <button
          type="button"
          role="radio"
          aria-checked={decision === 'REVISION_STRATEGIE_DEMANDEE'}
          className={`drh-choice-card drh-choice-card--warning${decision === 'REVISION_STRATEGIE_DEMANDEE' ? ' is-selected' : ''}`}
          onClick={() => {
            setDecision('REVISION_STRATEGIE_DEMANDEE');
            setValidationError(null);
          }}
        >
          <span className="drh-choice-card__head">
            <HelpCircleIcon size={15} />
            <strong>Demander une révision</strong>
          </span>
          <span className="drh-choice-card__desc">
            Renvoie au recruteur avec un motif obligatoire (canaux, cabinet ou budget).
          </span>
        </button>
      </div>

      {decision === 'REVISION_STRATEGIE_DEMANDEE' ? (
        <div className="drh-field">
          <label className="drh-field-label" htmlFor="drh-strategy-motif">
            Motif de révision obligatoire *
          </label>
          <textarea
            id="drh-strategy-motif"
            className="drh-textarea"
            rows={3}
            value={motifRevision}
            placeholder="Ex. : Privilégier d’abord la diffusion interne et les réseaux professionnels avant d’engager un cabinet spécialisé."
            onChange={(event) => {
              setMotifRevision(event.target.value);
            }}
          />
        </div>
      ) : null}

      {validationError ? (
        <p className="drh-form-error" role="alert">
          {validationError}
        </p>
      ) : null}

      {mutation.isError ? (
        <p className="drh-form-error" role="alert">
          {mutation.error instanceof ApiError
            ? mutation.error.detail
            : 'Impossible d’enregistrer votre décision sur la stratégie.'}
        </p>
      ) : null}

      <div className="drh-form-actions">
        <button
          type="submit"
          className={decision === 'VALIDER' ? 'btn btn--primary' : 'btn btn--warning'}
          disabled={mutation.isPending}
        >
          {mutation.isPending
            ? 'Enregistrement…'
            : decision === 'VALIDER'
              ? 'Valider et ouvrir la présélection'
              : 'Demander la révision au recruteur'}
        </button>
      </div>
    </form>
  );
}

export interface DrhStrategyReviewPanelProps {
  initialOffreId?: number | null;
}

export function DrhStrategyReviewPanel({ initialOffreId = null }: DrhStrategyReviewPanelProps) {
  const [statutFilter, setStatutFilter] = useState<OffreStatus | ''>('');
  const [selectedId, setSelectedId] = useState<number | null>(initialOffreId);
  const [feedback, setFeedback] = useState<string | null>(null);

  const listQuery = useOffresQuery({
    statut: statutFilter,
    limit: 50,
  });

  const sortedItems = useMemo(() => {
    const items = listQuery.data?.items ?? [];
    const priority = (status: OffreStatus): number => {
      if (status === 'STRATEGIE_A_VALIDER') return 0;
      if (status === 'REVISION_STRATEGIE_DEMANDEE') return 1;
      if (status === 'OUVERTE_PRESELECTION') return 2;
      return 3;
    };
    return [...items].sort((a, b) => priority(a.statut) - priority(b.statut));
  }, [listQuery.data]);

  const resolvedSelectedId = useMemo(() => {
    if (selectedId !== null && sortedItems.some((item) => item.id === selectedId)) {
      return selectedId;
    }
    return sortedItems[0]?.id ?? null;
  }, [selectedId, sortedItems]);

  const detailQuery = useOffreDetailQuery(resolvedSelectedId);
  const detail = detailQuery.data ?? null;
  const currentStrategy = detail?.strategie_courante ?? null;

  const toValidateCount = listQuery.data?.counts_by_status.STRATEGIE_A_VALIDER ?? 0;

  return (
    <div className="drh-panel">
      <div className="drh-panel__intro">
        <div className="drh-kpi-strip">
          <span className="drh-kpi-pill">
            <strong>{toValidateCount}</strong> stratégie{toValidateCount > 1 ? 's' : ''} à valider
          </span>
          <span className="drh-kpi-pill">
            <strong>{listQuery.data?.total ?? 0}</strong> offre
            {(listQuery.data?.total ?? 0) > 1 ? 's' : ''}
          </span>
        </div>

        <div className="drh-filters">
          <div className="drh-filter-field">
            <label htmlFor="drh-strat-statut">Filtrer par statut</label>
            <select
              id="drh-strat-statut"
              className="drh-select"
              value={statutFilter}
              onChange={(event) => {
                setStatutFilter(event.target.value as OffreStatus | '');
              }}
            >
              <option value="">Toutes les offres</option>
              <option value="STRATEGIE_A_VALIDER">Stratégie à valider</option>
              <option value="REVISION_STRATEGIE_DEMANDEE">Révision demandée</option>
              <option value="OUVERTE_PRESELECTION">Ouverte · présélection</option>
              <option value="OFFRE_EN_PREPARATION">Offre en préparation</option>
            </select>
          </div>
        </div>
      </div>

      {feedback ? (
        <div className="drh-banner drh-banner--success" role="status">
          <CheckCircleIcon size={15} />
          <span>{feedback}</span>
        </div>
      ) : null}

      {listQuery.isPending ? (
        <LoadingState label="Chargement des stratégies de diffusion…" compact />
      ) : listQuery.isError ? (
        <ErrorState
          title="Impossible de charger les stratégies"
          message={
            listQuery.error instanceof ApiError
              ? listQuery.error.detail
              : 'Erreur lors de la récupération des offres.'
          }
          onRetry={() => {
            void listQuery.refetch();
          }}
        />
      ) : sortedItems.length === 0 ? (
        <EmptyState
          icon={<CompassIcon size={20} />}
          title="Aucune stratégie à afficher"
          description="Les stratégies proposées par les recruteurs apparaîtront ici pour validation DRH."
        />
      ) : (
        <>
          <ul className="drh-list" aria-label="Offres et stratégies de diffusion">
            {sortedItems.map((offre) => {
              const isSelected = offre.id === resolvedSelectedId;
              const usesCabinet = offre.canaux_courants.includes('CABINET_SPECIALISE');
              return (
                <li key={offre.id}>
                  <button
                    type="button"
                    className={`drh-list-card${isSelected ? ' is-selected' : ''}`}
                    aria-pressed={isSelected}
                    onClick={() => {
                      setSelectedId(offre.id);
                      setFeedback(null);
                    }}
                  >
                    <div className="drh-list-card__top">
                      <span className="drh-list-card__title">{offre.intitule_courant}</span>
                      <StatusBadge status={offre.statut} />
                    </div>
                    <div className="drh-list-card__meta">
                      <span>Offre #{offre.id}</span>
                      <span>{offre.lieu_courant}</span>
                      <span className="drh-version-pill">v{offre.version_courante}</span>
                      {usesCabinet ? (
                        <span className="drh-cabinet-pill">Cabinet spécialisé</span>
                      ) : null}
                    </div>
                  </button>
                </li>
              );
            })}
          </ul>

          {detailQuery.isPending ? (
            <LoadingState label="Chargement du détail de la stratégie…" compact />
          ) : detailQuery.isError ? (
            <ErrorState
              title="Impossible de charger l’offre"
              message={
                detailQuery.error instanceof ApiError
                  ? detailQuery.error.detail
                  : 'Erreur lors de la lecture de l’offre.'
              }
              onRetry={() => {
                void detailQuery.refetch();
              }}
            />
          ) : detail ? (
            <section
              className="drh-detail-card"
              aria-label={`Stratégie de l’offre #${String(detail.id)}`}
            >
              <header className="drh-detail-card__header">
                <div>
                  <div className="drh-detail-card__eyebrow">
                    <span>Offre #{detail.id}</span>
                    <span>Demande #{detail.demande_id}</span>
                    <span className="drh-version-pill">Offre v{detail.current_version.numero}</span>
                  </div>
                  <h3 className="drh-detail-card__title">{detail.current_version.intitule}</h3>
                </div>
                <StatusBadge status={detail.statut} />
              </header>

              <dl className="drh-meta-grid">
                <div>
                  <dt>Lieu</dt>
                  <dd>{detail.current_version.lieu}</dd>
                </div>
                <div>
                  <dt>Pièces requises</dt>
                  <dd>
                    {detail.current_version.pieces_requises
                      .map((piece) => PIECE_REQUISE_LABELS[piece])
                      .join(', ')}
                  </dd>
                </div>
                <div className="drh-meta-grid__full">
                  <dt>Conditions</dt>
                  <dd>{detail.current_version.conditions}</dd>
                </div>
              </dl>

              {currentStrategy ? (
                <div className="drh-strategy-box">
                  <div className="drh-strategy-box__head">
                    <h4>Stratégie proposée (#{currentStrategy.id})</h4>
                    <StatusBadge status={currentStrategy.statut} />
                  </div>

                  <div className="drh-canal-list" aria-label="Canaux de diffusion retenus">
                    {currentStrategy.canaux.map((canal) => (
                      <span
                        key={canal}
                        className={`drh-canal-pill${
                          canal === 'CABINET_SPECIALISE' ? ' drh-canal-pill--cabinet' : ''
                        }`}
                      >
                        {CANAL_DIFFUSION_LABELS[canal]}
                      </span>
                    ))}
                  </div>

                  <div className="drh-text-block">
                    <h5>Justification du recruteur</h5>
                    <p>{currentStrategy.justification}</p>
                  </div>

                  {hasCabinetDetails(currentStrategy) ? (
                    <section
                      className="drh-cabinet-card"
                      aria-label="Recours à un cabinet spécialisé"
                    >
                      <div className="drh-cabinet-card__head">
                        <BriefcaseIcon size={15} />
                        <strong>Recours à un cabinet spécialisé</strong>
                      </div>
                      <dl className="drh-cabinet-grid">
                        <div>
                          <dt>Cabinet (nom ou type)</dt>
                          <dd>{currentStrategy.cabinet_nom_ou_type ?? 'Non précisé'}</dd>
                        </div>
                        <div>
                          <dt>Délai & budget indicatifs</dt>
                          <dd>{currentStrategy.delai_budget_indicatif ?? 'Non précisés'}</dd>
                        </div>
                        <div className="drh-meta-grid__full">
                          <dt>Motif de pénurie / profil rare</dt>
                          <dd>{currentStrategy.motif_penurie ?? 'Non précisé'}</dd>
                        </div>
                      </dl>
                    </section>
                  ) : null}

                  {currentStrategy.motif_revision ? (
                    <div className="drh-callout drh-callout--warning">
                      <div className="drh-callout__head">
                        <HelpCircleIcon size={15} />
                        <strong>Motif de révision précédent</strong>
                      </div>
                      <p className="drh-callout__text">{currentStrategy.motif_revision}</p>
                    </div>
                  ) : null}
                </div>
              ) : (
                <div className="drh-callout drh-callout--neutral">
                  <div className="drh-callout__head">
                    <AlertTriangleIcon size={15} />
                    <strong>Aucune stratégie soumise pour le moment</strong>
                  </div>
                  <p className="drh-callout__text">
                    Le recruteur prépare encore l’offre avant de proposer les canaux de diffusion.
                  </p>
                </div>
              )}

              {detail.statut === 'STRATEGIE_A_VALIDER' && currentStrategy ? (
                <StrategyDecisionForm
                  key={`${String(detail.id)}-${String(currentStrategy.id)}`}
                  detail={detail}
                  onSuccessMessage={setFeedback}
                />
              ) : currentStrategy?.validee_le ? (
                <div className="drh-callout drh-callout--success">
                  <div className="drh-callout__head">
                    <CheckCircleIcon size={15} />
                    <strong>Stratégie validée le {formatDate(currentStrategy.validee_le)}</strong>
                  </div>
                </div>
              ) : null}

              {detail.strategies.length > 1 ? (
                <div className="drh-text-block">
                  <h4>Historique des propositions ({detail.strategies.length})</h4>
                  <ul className="drh-history-list">
                    {detail.strategies.map((strat) => (
                      <li key={strat.id} className="drh-history-item">
                        <div className="drh-history-item__top">
                          <span>
                            Proposition #{strat.id} · {formatDate(strat.created_at)}
                          </span>
                          <StatusBadge status={strat.statut} />
                        </div>
                        <p className="drh-muted">
                          {strat.canaux.map((c) => CANAL_DIFFUSION_LABELS[c]).join(' · ')}
                        </p>
                        {strat.motif_revision ? (
                          <p className="drh-history-item__motif">
                            Révision : {strat.motif_revision}
                          </p>
                        ) : null}
                      </li>
                    ))}
                  </ul>
                </div>
              ) : null}

              <footer className="drh-detail-card__footer">
                <button
                  type="button"
                  className="btn btn--secondary btn--sm"
                  onClick={() => {
                    openPanel({
                      id: `drh-audit-offre-${String(detail.id)}`,
                      kind: 'drh-audit',
                      title: 'Journal d’audit',
                      subtitle: `Traçabilité offre #${String(detail.id)}`,
                      payload: { offre_id: detail.id },
                    });
                  }}
                >
                  <ShieldIcon size={14} />
                  <span>Voir la timeline d’audit</span>
                </button>
              </footer>
            </section>
          ) : null}
        </>
      )}
    </div>
  );
}
