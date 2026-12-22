import { useMemo, useState } from 'react';

import { useOffresQuery } from '@/modules/offres';
import { ApiError } from '@/shared/api/http';
import { openPanel, setActiveOffreContext, usePanelState } from '@/shared/panelStore';
import { DataTable, type DataTableColumn, type SortDirection } from '@/shared/ui/DataTable';
import { CheckCircleIcon, FileTextIcon, MessageIcon, UsersIcon } from '@/shared/ui/Icons';
import { EmptyState, LoadingState } from '@/shared/ui/StateViews';
import { StatusBadge } from '@/shared/ui/StatusBadge';

import { AddCandidatureModal } from './AddCandidatureModal';
import { ManagerOpinionModal } from './ManagerOpinionModal';
import { RejectReasonModal } from './RejectReasonModal';
import { useOffreCandidaturesQuery, useTransitionCandidatureMutation } from './api';
import {
  CANAL_SOURCE_LABELS,
  CANDIDATURE_STATUT_FILTER_OPTIONS,
  type CandidatureListItemRead,
  type CandidatureSortField,
  type CanalSource,
  type StatutCandidature,
} from './schemas';

function formatScoreValue(value: number | null): string {
  if (value === null || !Number.isFinite(value)) return '—';
  return `${value.toFixed(0)} %`;
}

export interface CandidaturesPanelProps {
  initialOffreId?: number | null;
}

export function CandidaturesPanel({ initialOffreId = null }: CandidaturesPanelProps) {
  const { activeOffreId } = usePanelState();
  const offresQuery = useOffresQuery({ limit: 100 });
  const offres = useMemo(() => offresQuery.data?.items ?? [], [offresQuery.data]);

  const [selectedOffreId, setSelectedOffreId] = useState<number | null>(
    initialOffreId ?? activeOffreId,
  );
  const resolvedOffreId = useMemo(() => {
    if (selectedOffreId !== null && offres.some((item) => item.id === selectedOffreId)) {
      return selectedOffreId;
    }
    return offres[0]?.id ?? null;
  }, [offres, selectedOffreId]);

  const [search, setSearch] = useState('');
  const [statutFilter, setStatutFilter] = useState<StatutCandidature | ''>('');
  const [canalFilter, setCanalFilter] = useState<CanalSource | ''>('');
  const [sortBy, setSortBy] = useState<CandidatureSortField>('score_total');
  const [sortDir, setSortDir] = useState<SortDirection>('desc');
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(20);

  const [selectedCandidatureId, setSelectedCandidatureId] = useState<number | null>(null);
  const [rejectTarget, setRejectTarget] = useState<CandidatureListItemRead | null>(null);
  const [opinionTarget, setOpinionTarget] = useState<CandidatureListItemRead | null>(null);
  const [showAddForm, setShowAddForm] = useState(false);
  const [feedback, setFeedback] = useState<string | null>(null);

  const candidaturesQuery = useOffreCandidaturesQuery(resolvedOffreId, {
    q: search,
    statut: statutFilter,
    canalSource: canalFilter,
    sortBy,
    sortDir,
    page,
    pageSize,
  });
  const transitionMutation = useTransitionCandidatureMutation();

  const rows = useMemo(() => candidaturesQuery.data?.items ?? [], [candidaturesQuery.data]);
  const countsByStatut = candidaturesQuery.data?.counts_by_statut ?? {};

  const selectedRow = useMemo(() => {
    if (selectedCandidatureId === null) return rows[0] ?? null;
    return rows.find((row) => row.id === selectedCandidatureId) ?? rows[0] ?? null;
  }, [rows, selectedCandidatureId]);

  function handleSelectOffre(nextId: number) {
    setSelectedOffreId(nextId);
    setPage(1);
    setSelectedCandidatureId(null);
    setFeedback(null);
    const matched = offres.find((item) => item.id === nextId);
    if (matched) {
      setActiveOffreContext(matched.id, matched.intitule_courant);
    }
  }

  function handlePreselect(row: CandidatureListItemRead) {
    setFeedback(null);
    const nextTarget: StatutCandidature = row.statut === 'RECUE' ? 'EN_ANALYSE' : 'PRESELECTIONNEE';
    transitionMutation.mutate(
      { candidatureId: row.id, vers: nextTarget },
      {
        onSuccess: () => {
          setFeedback(
            nextTarget === 'PRESELECTIONNEE'
              ? `${row.candidat.prenom} ${row.candidat.nom} a été présélectionné(e).`
              : `${row.candidat.prenom} ${row.candidat.nom} est passé(e) en analyse.`,
          );
        },
      },
    );
  }

  function handleOpenCv(row: CandidatureListItemRead) {
    openPanel({
      id: `doc-viewer-cand-${String(row.id)}`,
      kind: 'document-viewer',
      title: `CV · ${row.candidat.prenom} ${row.candidat.nom}`,
      subtitle: `Candidature #${String(row.id)}`,
      payload: {
        candidature_id: row.id,
        candidate_label: `${row.candidat.prenom} ${row.candidat.nom}`,
      },
    });
  }

  const columns: readonly DataTableColumn<CandidatureListItemRead>[] = useMemo(
    () => [
      {
        id: 'candidat',
        header: 'Candidat',
        cell: (row) => (
          <div className="rec-cand-cell">
            <strong>
              {row.candidat.prenom} {row.candidat.nom}
            </strong>
            <span className="rec-cand-cell__sub">
              #{row.id} · {CANAL_SOURCE_LABELS[row.canal_source]}
            </span>
            {row.pieces_manquantes.length > 0 ? (
              <span className="rec-missing-badge">
                Manquant : {row.pieces_manquantes.join(', ')}
              </span>
            ) : null}
          </div>
        ),
      },
      {
        id: 'score_indispensables',
        header: 'Indisp.',
        sortable: true,
        align: 'right',
        cell: (row) => (
          <span className="rec-score-pill rec-score-pill--req">
            {formatScoreValue(row.score_indispensables)}
          </span>
        ),
      },
      {
        id: 'score_formables',
        header: 'Form.',
        align: 'right',
        hideOnCompact: true,
        cell: (row) => (
          <span className="rec-score-pill">{formatScoreValue(row.score_formables)}</span>
        ),
      },
      {
        id: 'score_total',
        header: 'Total',
        sortable: true,
        align: 'right',
        cell: (row) => (
          <strong className="rec-score-total">{formatScoreValue(row.score_total)}</strong>
        ),
      },
      {
        id: 'statut',
        header: 'Statut',
        cell: (row) => <StatusBadge status={row.statut} />,
      },
    ],
    [],
  );

  if (offresQuery.isPending) {
    return <LoadingState label="Chargement des offres…" compact />;
  }

  if (offres.length === 0) {
    return (
      <EmptyState
        icon={<UsersIcon size={20} />}
        title="Aucune offre disponible"
        description="Les candidatures apparaîtront ici dès qu’une offre sera ouverte."
      />
    );
  }

  return (
    <div className="drh-panel">
      <div className="drh-filter-field">
        <div
          style={{
            display: 'flex',
            justifyContent: 'space-between',
            alignItems: 'center',
            gap: '0.5rem',
          }}
        >
          <label htmlFor="rec-cand-offre-select">Offre active</label>
          {resolvedOffreId !== null ? (
            <button
              type="button"
              className="btn btn--primary btn--sm"
              onClick={() => {
                setShowAddForm((prev) => !prev);
              }}
            >
              + Ajouter une candidature / CV
            </button>
          ) : null}
        </div>
        <select
          id="rec-cand-offre-select"
          className="drh-select"
          value={resolvedOffreId !== null ? String(resolvedOffreId) : ''}
          onChange={(event) => {
            handleSelectOffre(Number(event.target.value));
          }}
        >
          {offres.map((offre) => (
            <option key={offre.id} value={String(offre.id)}>
              #{offre.id} · {offre.intitule_courant} ({offre.statut_libelle})
            </option>
          ))}
        </select>
      </div>

      {showAddForm && resolvedOffreId !== null ? (
        <AddCandidatureModal
          offreId={resolvedOffreId}
          onClose={() => {
            setShowAddForm(false);
          }}
          onSuccess={(msg) => {
            setFeedback(msg);
          }}
        />
      ) : null}

      {feedback ? (
        <div className="drh-banner drh-banner--success" role="status">
          <CheckCircleIcon size={15} />
          <span>{feedback}</span>
        </div>
      ) : null}

      {transitionMutation.isError ? (
        <p className="drh-form-error" role="alert">
          {transitionMutation.error instanceof ApiError
            ? transitionMutation.error.detail
            : 'Transition non autorisée pour ce statut.'}
        </p>
      ) : null}

      <DataTable
        columns={columns}
        rows={rows}
        getRowKey={(row) => row.id}
        ariaLabel="Tableau des candidatures"
        searchValue={search}
        onSearchChange={(val) => {
          setSearch(val);
          setPage(1);
        }}
        searchPlaceholder="Rechercher un candidat par nom ou e-mail…"
        filters={[
          {
            id: 'statut',
            label: 'Statut',
            value: statutFilter,
            placeholder: 'Tous les statuts',
            options: CANDIDATURE_STATUT_FILTER_OPTIONS.map((opt) => ({
              value: opt.value,
              label: opt.label,
              count: countsByStatut[opt.value],
            })),
            onChange: (value) => {
              setStatutFilter(value as StatutCandidature | '');
              setPage(1);
            },
          },
          {
            id: 'canal_source',
            label: 'Canal',
            value: canalFilter,
            placeholder: 'Tous les canaux',
            options: (Object.entries(CANAL_SOURCE_LABELS) as [CanalSource, string][]).map(
              ([value, label]) => ({ value, label }),
            ),
            onChange: (value) => {
              setCanalFilter(value as CanalSource | '');
              setPage(1);
            },
          },
        ]}
        onResetFilters={() => {
          setSearch('');
          setStatutFilter('');
          setCanalFilter('');
          setPage(1);
        }}
        sortBy={sortBy}
        sortDir={sortDir}
        onSortChange={(colId, nextDir) => {
          if (colId === 'score_total' || colId === 'score_indispensables' || colId === 'recue_le') {
            setSortBy(colId);
            setSortDir(nextDir);
            setPage(1);
          }
        }}
        page={page}
        pageSize={pageSize}
        total={candidaturesQuery.data?.total ?? 0}
        totalPages={candidaturesQuery.data?.total_pages}
        pageSizeOptions={[10, 20, 50]}
        onPageChange={setPage}
        onPageSizeChange={(nextSize) => {
          setPageSize(nextSize);
          setPage(1);
        }}
        selectedRowKey={selectedRow?.id ?? null}
        onRowClick={(row) => {
          setSelectedCandidatureId(row.id);
          setFeedback(null);
        }}
        isLoading={candidaturesQuery.isPending}
        isFetching={candidaturesQuery.isFetching}
        error={
          candidaturesQuery.isError
            ? candidaturesQuery.error instanceof ApiError
              ? candidaturesQuery.error.detail
              : 'Impossible de charger les candidatures.'
            : null
        }
        onRetry={() => {
          void candidaturesQuery.refetch();
        }}
        emptyTitle="Aucune candidature pour cette offre"
        filteredEmptyTitle="Aucun candidat ne correspond aux filtres"
      />

      {selectedRow ? (
        <section
          className="drh-detail-card"
          aria-label={`Actions pour ${selectedRow.candidat.prenom} ${selectedRow.candidat.nom}`}
        >
          <header className="drh-detail-card__header">
            <div>
              <div className="drh-detail-card__eyebrow">
                <span>Candidature #{selectedRow.id}</span>
                <span>{CANAL_SOURCE_LABELS[selectedRow.canal_source]}</span>
              </div>
              <h3 className="drh-detail-card__title">
                {selectedRow.candidat.prenom} {selectedRow.candidat.nom}
              </h3>
              <p className="drh-muted">{selectedRow.candidat.email}</p>
            </div>
            <StatusBadge status={selectedRow.statut} />
          </header>

          <div className="rec-scores-grid">
            <div className="rec-score-box">
              <span>Indispensables</span>
              <strong>{formatScoreValue(selectedRow.score_indispensables)}</strong>
            </div>
            <div className="rec-score-box">
              <span>Formables</span>
              <strong>{formatScoreValue(selectedRow.score_formables)}</strong>
            </div>
            <div className="rec-score-box rec-score-box--total">
              <span>Score total</span>
              <strong>{formatScoreValue(selectedRow.score_total)}</strong>
            </div>
          </div>

          <div className="rec-quick-actions">
            <button
              type="button"
              className="btn btn--secondary btn--sm"
              onClick={() => {
                handleOpenCv(selectedRow);
              }}
            >
              <FileTextIcon size={14} />
              <span>Voir CV</span>
            </button>

            {selectedRow.statut === 'RECUE' || selectedRow.statut === 'EN_ANALYSE' ? (
              <button
                type="button"
                className="btn btn--primary btn--sm"
                disabled={transitionMutation.isPending}
                onClick={() => {
                  handlePreselect(selectedRow);
                }}
              >
                {selectedRow.statut === 'RECUE' ? 'Passer en analyse' : 'Présélectionner'}
              </button>
            ) : null}

            <button
              type="button"
              className="btn btn--secondary btn--sm"
              onClick={() => {
                setOpinionTarget(selectedRow);
              }}
            >
              <MessageIcon size={14} />
              <span>Demander avis Manager</span>
            </button>

            {selectedRow.statut !== 'ECARTEE' &&
            selectedRow.statut !== 'RETENUE' &&
            selectedRow.statut !== 'NON_RETENUE' ? (
              <button
                type="button"
                className="btn btn--danger btn--sm"
                onClick={() => {
                  setRejectTarget(selectedRow);
                }}
              >
                Écarter
              </button>
            ) : null}
          </div>
        </section>
      ) : null}

      {rejectTarget ? (
        <RejectReasonModal
          candidatureId={rejectTarget.id}
          candidateName={`${rejectTarget.candidat.prenom} ${rejectTarget.candidat.nom}`}
          onClose={() => {
            setRejectTarget(null);
          }}
          onRejected={() => {
            setFeedback(
              `${rejectTarget.candidat.prenom} ${rejectTarget.candidat.nom} a été écarté(e) avec motif enregistré.`,
            );
          }}
        />
      ) : null}

      {opinionTarget ? (
        <ManagerOpinionModal
          candidatureId={opinionTarget.id}
          candidateName={`${opinionTarget.candidat.prenom} ${opinionTarget.candidat.nom}`}
          onClose={() => {
            setOpinionTarget(null);
          }}
          onSent={() => {
            setFeedback(
              `Demande d’avis envoyée au manager pour ${opinionTarget.candidat.prenom} ${opinionTarget.candidat.nom}.`,
            );
          }}
        />
      ) : null}
    </div>
  );
}
