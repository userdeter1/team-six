import { useMemo, useState } from 'react';

import { type OffreStatus, useOffresQuery } from '@/modules/offres';
import { ApiError } from '@/shared/api/http';
import { CheckSquareIcon, ShieldIcon } from '@/shared/ui/Icons';
import { EmptyState, ErrorState, LoadingState } from '@/shared/ui/StateViews';
import { StatusBadge } from '@/shared/ui/StatusBadge';

import { DecisionGovernanceDrawer } from './DecisionGovernanceDrawer';

type DecisionTab = 'pending' | 'history';

const PENDING_STATUSES: ReadonlySet<OffreStatus> = new Set([
  'DESACCORD_A_ARBITRER',
  'EN_DECISION_FINALE',
  'EN_SYNTHESE',
]);

const HISTORY_STATUSES: ReadonlySet<OffreStatus> = new Set([
  'CLOTUREE_RETENUE',
  'CLOTUREE_SANS_SUITE',
]);

export interface DrhDecisionsPanelProps {
  initialOffreId?: number | null;
  a8Summary?: string | null;
  a8Points?: readonly string[];
}

export function DrhDecisionsPanel({
  initialOffreId = null,
  a8Summary = null,
  a8Points = [],
}: DrhDecisionsPanelProps) {
  const [activeTab, setActiveTab] = useState<DecisionTab>('pending');
  const [selectedId, setSelectedId] = useState<number | null>(initialOffreId);

  const offresQuery = useOffresQuery({ limit: 100 });

  const { pendingOffres, historyOffres } = useMemo(() => {
    const items = offresQuery.data?.items ?? [];
    const pending = items
      .filter((item) => PENDING_STATUSES.has(item.statut))
      .sort((a, b) => {
        if (a.statut === 'DESACCORD_A_ARBITRER' && b.statut !== 'DESACCORD_A_ARBITRER') return -1;
        if (b.statut === 'DESACCORD_A_ARBITRER' && a.statut !== 'DESACCORD_A_ARBITRER') return 1;
        return b.id - a.id;
      });
    const history = items
      .filter((item) => HISTORY_STATUSES.has(item.statut))
      .sort((a, b) => b.id - a.id);
    return { pendingOffres: pending, historyOffres: history };
  }, [offresQuery.data]);

  const effectiveTab: DecisionTab = useMemo(() => {
    if (
      initialOffreId !== null &&
      selectedId === initialOffreId &&
      historyOffres.some((item) => item.id === initialOffreId)
    ) {
      return 'history';
    }
    return activeTab;
  }, [activeTab, historyOffres, initialOffreId, selectedId]);

  const visibleOffres = effectiveTab === 'pending' ? pendingOffres : historyOffres;

  const resolvedSelectedId = useMemo(() => {
    if (selectedId !== null && visibleOffres.some((item) => item.id === selectedId)) {
      return selectedId;
    }
    return visibleOffres[0]?.id ?? null;
  }, [selectedId, visibleOffres]);

  return (
    <div className="drh-panel">
      {a8Summary || a8Points.length > 0 ? (
        <section
          className="drh-callout drh-callout--info"
          aria-label="Points de vigilance A8 issus du chat"
        >
          <div className="drh-callout__head">
            <ShieldIcon size={15} />
            <strong>Synthèse factuelle A8 · Points à vérifier (0 recommandation)</strong>
          </div>
          {a8Summary ? <p className="drh-callout__text">{a8Summary}</p> : null}
          {a8Points.length > 0 ? (
            <ul className="ai-approval__effects">
              {a8Points.map((point, idx) => (
                <li key={`a8-panel-pt-${String(idx)}`}>{point}</li>
              ))}
            </ul>
          ) : null}
        </section>
      ) : null}

      <div className="drh-tabs" role="tablist" aria-label="Vue des décisions finales">
        <button
          type="button"
          role="tab"
          aria-selected={effectiveTab === 'pending'}
          className={`drh-tab${effectiveTab === 'pending' ? ' is-active' : ''}`}
          onClick={() => {
            setActiveTab('pending');
            setSelectedId(null);
          }}
        >
          <span>En attente</span>
          <span className="drh-tab__count">{pendingOffres.length}</span>
        </button>

        <button
          type="button"
          role="tab"
          aria-selected={effectiveTab === 'history'}
          className={`drh-tab${effectiveTab === 'history' ? ' is-active' : ''}`}
          onClick={() => {
            setActiveTab('history');
            setSelectedId(null);
          }}
        >
          <span>Historique</span>
          <span className="drh-tab__count">{historyOffres.length}</span>
        </button>
      </div>

      {offresQuery.isPending ? (
        <LoadingState label="Chargement des décisions finales…" compact />
      ) : offresQuery.isError ? (
        <ErrorState
          title="Impossible de charger les campagnes en décision"
          message={
            offresQuery.error instanceof ApiError
              ? offresQuery.error.detail
              : 'Erreur lors du chargement des campagnes.'
          }
          onRetry={() => {
            void offresQuery.refetch();
          }}
        />
      ) : visibleOffres.length === 0 ? (
        <EmptyState
          icon={<CheckSquareIcon size={20} />}
          title={
            effectiveTab === 'pending'
              ? 'Aucune décision en attente'
              : 'Aucune campagne clôturée dans l’historique'
          }
          description={
            effectiveTab === 'pending'
              ? 'Les campagnes transmises en synthèse ou en désaccord à arbitrer apparaîtront ici.'
              : 'Les décisions finales clôturées apparaîtront ici avec leur mode d’arbitrage.'
          }
        />
      ) : (
        <>
          <ul className="drh-list" aria-label="Campagnes en décision finale">
            {visibleOffres.map((offre) => {
              const isSelected = offre.id === resolvedSelectedId;
              return (
                <li key={offre.id}>
                  <button
                    type="button"
                    className={`drh-list-card${isSelected ? ' is-selected' : ''}`}
                    aria-pressed={isSelected}
                    onClick={() => {
                      setSelectedId(offre.id);
                    }}
                  >
                    <div className="drh-list-card__top">
                      <span className="drh-list-card__title">{offre.intitule_courant}</span>
                      <StatusBadge status={offre.statut} />
                    </div>
                    <div className="drh-list-card__meta">
                      <span>Offre #{offre.id}</span>
                      <span>Demande #{offre.demande_id}</span>
                      <span>{offre.lieu_courant}</span>
                    </div>
                  </button>
                </li>
              );
            })}
          </ul>

          {resolvedSelectedId !== null ? (
            <DecisionGovernanceDrawer key={resolvedSelectedId} offreId={resolvedSelectedId} />
          ) : null}
        </>
      )}
    </div>
  );
}
