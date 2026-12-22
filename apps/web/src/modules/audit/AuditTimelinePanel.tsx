import { useMemo, useState } from 'react';

import { useOffresQuery } from '@/modules/offres';
import { ApiError } from '@/shared/api/http';
import {
  AlertTriangleIcon,
  ArrowRightIcon,
  ClockIcon,
  RefreshIcon,
  ShieldIcon,
} from '@/shared/ui/Icons';
import { EmptyState, ErrorState, LoadingState } from '@/shared/ui/StateViews';
import { StatusBadge } from '@/shared/ui/StatusBadge';

import { useAuditTimelineQuery } from './api';
import {
  type AuditLogRead,
  type TimelineSortOrder,
  formatActorRole,
  formatAuditAction,
} from './schemas';

const PAGE_SIZE = 25;

function formatDateTime(iso: string): string {
  const parsed = new Date(iso);
  if (Number.isNaN(parsed.getTime())) return iso;
  return new Intl.DateTimeFormat('fr-FR', {
    day: '2-digit',
    month: 'short',
    year: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  }).format(parsed);
}

function parseOptionalPositiveInt(raw: string): number | null {
  const trimmed = raw.trim();
  if (!trimmed) return null;
  const parsed = Number(trimmed);
  return Number.isInteger(parsed) && parsed > 0 ? parsed : null;
}

function isSecurityDeniedEntry(entry: AuditLogRead): boolean {
  return entry.action === 'document.access_denied' || entry.action.includes('denied');
}

export interface AuditTimelinePanelProps {
  initialDemandeId?: number | null;
  initialOffreId?: number | null;
}

export function AuditTimelinePanel({
  initialDemandeId = null,
  initialOffreId = null,
}: AuditTimelinePanelProps) {
  const [demandeIdInput, setDemandeIdInput] = useState(
    initialDemandeId !== null ? String(initialDemandeId) : '',
  );
  const [offreIdInput, setOffreIdInput] = useState(
    initialOffreId !== null ? String(initialOffreId) : '',
  );
  const [actorRole, setActorRole] = useState('');
  const [actionFilter, setActionFilter] = useState('');
  const [viaIaFilter, setViaIaFilter] = useState<'all' | 'true' | 'false'>('all');
  const [order, setOrder] = useState<TimelineSortOrder>(
    initialDemandeId !== null || initialOffreId !== null ? 'asc' : 'desc',
  );
  const [offset, setOffset] = useState(0);

  const offresQuery = useOffresQuery({ limit: 100 });

  const historicalOffres = useMemo(() => {
    const items = offresQuery.data?.items ?? [];
    return items.filter(
      (item) => item.statut === 'CLOTUREE_RETENUE' || item.statut === 'CLOTUREE_SANS_SUITE',
    );
  }, [offresQuery.data]);

  const parsedDemandeId = parseOptionalPositiveInt(demandeIdInput);
  const parsedOffreId = parseOptionalPositiveInt(offreIdInput);

  const timelineQuery = useAuditTimelineQuery({
    demandeId: parsedDemandeId,
    offreId: parsedOffreId,
    actorRole: actorRole || undefined,
    action: actionFilter || undefined,
    viaIa: viaIaFilter === 'all' ? null : viaIaFilter === 'true',
    order,
    limit: PAGE_SIZE,
    offset,
  });

  const items = timelineQuery.data?.items ?? [];
  const total = timelineQuery.data?.total ?? 0;
  const hasPrev = offset > 0;
  const hasNext = offset + items.length < total;

  function handleSelectHistoricalDossier(offreId: number) {
    setOffreIdInput(String(offreId));
    setDemandeIdInput('');
    setActorRole('');
    setActionFilter('');
    setViaIaFilter('all');
    setOrder('asc');
    setOffset(0);
  }

  function handleResetFilters() {
    setDemandeIdInput('');
    setOffreIdInput('');
    setActorRole('');
    setActionFilter('');
    setViaIaFilter('all');
    setOrder('desc');
    setOffset(0);
  }

  return (
    <div className="drh-panel">
      <div className="drh-audit-banner">
        <ShieldIcon size={15} />
        <div>
          <strong>Journal d’audit immuable (lecture seule)</strong>
          <p className="drh-muted">
            Chaque validation, révision, arbitrage DRH ou refus d’accès (403) est horodaté sans
            modification possible.
          </p>
        </div>
      </div>

      {historicalOffres.length > 0 ? (
        <div className="drh-quick-dossiers">
          <span className="drh-field-label">
            <ClockIcon size={13} /> Reconstitution rapide d’un dossier clôturé (historique)
          </span>
          <div className="drh-quick-dossiers__chips">
            {historicalOffres.map((offre) => {
              const isSelected = parsedOffreId === offre.id;
              return (
                <button
                  key={offre.id}
                  type="button"
                  className={`drh-quick-chip${isSelected ? ' is-active' : ''}`}
                  aria-pressed={isSelected}
                  onClick={() => {
                    handleSelectHistoricalDossier(offre.id);
                  }}
                >
                  <span>
                    #{offre.id} · {offre.intitule_courant}
                  </span>
                </button>
              );
            })}
          </div>
        </div>
      ) : null}

      <div className="drh-audit-filters" aria-label="Filtres du journal d’audit">
        <div className="drh-filter-field">
          <label htmlFor="audit-offre-id">Offre #</label>
          <input
            id="audit-offre-id"
            type="number"
            min={1}
            className="drh-input"
            placeholder="Toutes"
            value={offreIdInput}
            onChange={(event) => {
              setOffreIdInput(event.target.value);
              setOffset(0);
            }}
          />
        </div>

        <div className="drh-filter-field">
          <label htmlFor="audit-demande-id">Demande #</label>
          <input
            id="audit-demande-id"
            type="number"
            min={1}
            className="drh-input"
            placeholder="Toutes"
            value={demandeIdInput}
            onChange={(event) => {
              setDemandeIdInput(event.target.value);
              setOffset(0);
            }}
          />
        </div>

        <div className="drh-filter-field">
          <label htmlFor="audit-role">Acteur (rôle)</label>
          <select
            id="audit-role"
            className="drh-select"
            value={actorRole}
            onChange={(event) => {
              setActorRole(event.target.value);
              setOffset(0);
            }}
          >
            <option value="">Tous les rôles</option>
            <option value="drh">DRH</option>
            <option value="manager">Manager</option>
            <option value="recruteur">Recruteur</option>
            <option value="evaluateur_interne">Évaluateur interne</option>
            <option value="evaluateur">Évaluateur opérationnel</option>
            <option value="candidat">Candidat</option>
          </select>
        </div>

        <div className="drh-filter-field">
          <label htmlFor="audit-via-ia">Origine</label>
          <select
            id="audit-via-ia"
            className="drh-select"
            value={viaIaFilter}
            onChange={(event) => {
              setViaIaFilter(event.target.value as 'all' | 'true' | 'false');
              setOffset(0);
            }}
          >
            <option value="all">Toutes (UI + IA)</option>
            <option value="false">Interface directe</option>
            <option value="true">Assistant IA</option>
          </select>
        </div>

        <div className="drh-filter-field">
          <label htmlFor="audit-action">Action</label>
          <select
            id="audit-action"
            className="drh-select"
            value={actionFilter}
            onChange={(event) => {
              setActionFilter(event.target.value);
              setOffset(0);
            }}
          >
            <option value="">Toutes les actions</option>
            <option value="demande.validated">Validation demande</option>
            <option value="demande.precision_requested">Demande de précisions</option>
            <option value="demande.refused">Refus demande</option>
            <option value="strategie.validated">Validation stratégie</option>
            <option value="strategie.revision_requested">Révision stratégie</option>
            <option value="decision.opinion_submitted">Avis de décision</option>
            <option value="decision.closed">Clôture décision finale</option>
            <option value="document.access_denied">Accès document refusé (403)</option>
          </select>
        </div>

        <div className="drh-filter-field">
          <label htmlFor="audit-order">Ordre</label>
          <select
            id="audit-order"
            className="drh-select"
            value={order}
            onChange={(event) => {
              setOrder(event.target.value as TimelineSortOrder);
              setOffset(0);
            }}
          >
            <option value="asc">Chronologique (du début à la fin)</option>
            <option value="desc">Plus récents d’abord</option>
          </select>
        </div>
      </div>

      <div className="drh-audit-toolbar">
        <span className="drh-muted">
          <strong>{total}</strong> événement{total > 1 ? 's' : ''} tracé{total > 1 ? 's' : ''}
        </span>
        <div className="drh-audit-toolbar__actions">
          <button type="button" className="btn btn--secondary btn--sm" onClick={handleResetFilters}>
            Réinitialiser
          </button>
          <button
            type="button"
            className="btn btn--secondary btn--sm"
            onClick={() => {
              void timelineQuery.refetch();
            }}
          >
            <RefreshIcon size={13} />
            <span>Actualiser</span>
          </button>
        </div>
      </div>

      {timelineQuery.isPending ? (
        <LoadingState label="Chargement du journal d’audit…" compact />
      ) : timelineQuery.isError ? (
        <ErrorState
          title="Journal d’audit indisponible"
          message={
            timelineQuery.error instanceof ApiError
              ? timelineQuery.error.detail
              : 'Impossible de consulter la timeline d’audit.'
          }
          onRetry={() => {
            void timelineQuery.refetch();
          }}
        />
      ) : items.length === 0 ? (
        <EmptyState
          icon={<ShieldIcon size={20} />}
          title="Aucun événement d’audit pour ces critères"
          description="Élargissez les filtres pour consulter l’historique complet des dossiers."
        />
      ) : (
        <>
          <ol className="drh-timeline" aria-label="Timeline chronologique d’audit">
            {items.map((entry) => {
              const isSecurityAlert = isSecurityDeniedEntry(entry);
              return (
                <li
                  key={entry.id}
                  className={`drh-timeline-item${isSecurityAlert ? ' drh-timeline-item--security' : ''}`}
                >
                  <div className="drh-timeline-item__top">
                    <div className="drh-timeline-item__action">
                      {isSecurityAlert ? <AlertTriangleIcon size={14} /> : null}
                      <strong>{formatAuditAction(entry.action)}</strong>
                    </div>
                    <time className="drh-timeline-item__time" dateTime={entry.created_at}>
                      {formatDateTime(entry.created_at)}
                    </time>
                  </div>

                  <div className="drh-timeline-item__badges">
                    <span className="drh-chip">
                      {formatActorRole(entry.actor_role)} · #{entry.actor_id}
                    </span>
                    <span
                      className={`drh-source-pill${entry.via_ia ? ' drh-source-pill--ia' : ''}`}
                    >
                      {entry.via_ia ? 'Assistant IA' : 'Interface'}
                    </span>
                    {entry.demande_id !== null ? (
                      <span className="drh-chip">Demande #{entry.demande_id}</span>
                    ) : null}
                    {entry.offre_id !== null ? (
                      <span className="drh-chip">Offre #{entry.offre_id}</span>
                    ) : null}
                    {entry.fiche_version_id !== null ? (
                      <span className="drh-version-pill">Fiche #{entry.fiche_version_id}</span>
                    ) : null}
                    {entry.decision_mode ? (
                      <span
                        className={`drh-mode-pill${
                          entry.decision_mode === 'DRH_UNILATERAL_OVERRIDE'
                            ? ' drh-mode-pill--override'
                            : ''
                        }`}
                      >
                        {entry.decision_mode === 'DRH_UNILATERAL_OVERRIDE'
                          ? 'Arbitrage unilatéral DRH'
                          : 'Double validation'}
                      </span>
                    ) : null}
                  </div>

                  {entry.old_status || entry.new_status ? (
                    <div className="drh-timeline-item__transition">
                      {entry.old_status ? <StatusBadge status={entry.old_status} /> : null}
                      {entry.old_status && entry.new_status ? <ArrowRightIcon size={13} /> : null}
                      {entry.new_status ? <StatusBadge status={entry.new_status} /> : null}
                    </div>
                  ) : null}

                  {entry.motif ? (
                    <blockquote className="drh-timeline-item__motif">{entry.motif}</blockquote>
                  ) : null}

                  <div className="drh-timeline-item__meta">
                    <code>{entry.action}</code>
                    <span>
                      {entry.entity_type} #{entry.entity_id}
                    </span>
                  </div>
                </li>
              );
            })}
          </ol>

          <nav className="drh-pagination" aria-label="Pagination du journal d’audit">
            <button
              type="button"
              className="btn btn--secondary btn--sm"
              disabled={!hasPrev}
              onClick={() => {
                setOffset((prev) => Math.max(0, prev - PAGE_SIZE));
              }}
            >
              Précédent
            </button>
            <span className="drh-muted">
              {offset + 1}–{offset + items.length} sur {total}
            </span>
            <button
              type="button"
              className="btn btn--secondary btn--sm"
              disabled={!hasNext}
              onClick={() => {
                setOffset((prev) => prev + PAGE_SIZE);
              }}
            >
              Suivant
            </button>
          </nav>
        </>
      )}
    </div>
  );
}
