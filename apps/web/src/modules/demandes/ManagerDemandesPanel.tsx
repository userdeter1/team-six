import { useState } from 'react';

import { ApiError } from '@/shared/api/http';
import { openPanel } from '@/shared/panelStore';
import { FilePlusIcon, FileTextIcon, HelpCircleIcon, XCircleIcon } from '@/shared/ui/Icons';
import { EmptyState, ErrorState, LoadingState } from '@/shared/ui/StateViews';
import { StatusBadge } from '@/shared/ui/StatusBadge';

import { useDemandeDetail, useDemandes, useSubmitDemande } from './api';
import { NineStepTimeline, type TimelineTone } from './NineStepTimeline';
import { PrecisionResponseDrawer } from './PrecisionResponseDrawer';
import {
  CAUSE_LABELS,
  type DemandeStatus,
  MODE_VERIFICATION_LABELS,
  formatWeightPercent,
  mapDemandeStatusToStep,
} from './schemas';

export interface ManagerDemandesPanelProps {
  initialPayload?: Readonly<Record<string, unknown>>;
}

const FILTER_OPTIONS: ReadonlyArray<{ value: DemandeStatus | 'ALL'; label: string }> = [
  { value: 'ALL', label: 'Toutes' },
  { value: 'PRECISION_DEMANDEE', label: 'À préciser' },
  { value: 'EN_EXAMEN_DRH', label: 'En examen' },
  { value: 'BROUILLON', label: 'Brouillons' },
  { value: 'OFFRE_EN_PREPARATION', label: 'Validées' },
  { value: 'REFUSEE', label: 'Refusées' },
];

function getTimelineTone(statut: DemandeStatus): TimelineTone {
  if (statut === 'PRECISION_DEMANDEE') return 'warning';
  if (statut === 'REFUSEE') return 'danger';
  if (statut === 'OFFRE_EN_PREPARATION') return 'success';
  return 'accent';
}

function formatDateFr(iso: string): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  return date.toLocaleDateString('fr-FR', { day: '2-digit', month: 'short', year: 'numeric' });
}

function readInitialDemandeId(payload?: Readonly<Record<string, unknown>>): number | null {
  const raw = payload?.demandeId ?? payload?.demande_id;
  return typeof raw === 'number' && Number.isInteger(raw) && raw > 0 ? raw : null;
}

function readFlashMessage(payload?: Readonly<Record<string, unknown>>): string | null {
  const raw = payload?.flashMessage;
  return typeof raw === 'string' && raw.trim().length > 0 ? raw : null;
}

export function ManagerDemandesPanel({ initialPayload }: ManagerDemandesPanelProps) {
  const [statusFilter, setStatusFilter] = useState<DemandeStatus | 'ALL'>('ALL');
  const [selectedDemandeId, setSelectedDemandeId] = useState<number | null>(() =>
    readInitialDemandeId(initialPayload),
  );
  const [selectedVersionNum, setSelectedVersionNum] = useState<number | null>(null);
  const [submitMessage, setSubmitMessage] = useState<string | null>(() =>
    readFlashMessage(initialPayload),
  );
  const [actionError, setActionError] = useState<string | null>(null);

  const listQuery = useDemandes(statusFilter === 'ALL' ? {} : { statut: statusFilter });
  const detailQuery = useDemandeDetail(selectedDemandeId);
  const submitMutation = useSubmitDemande();

  function openNewDemandeDrawer(): void {
    openPanel({
      id: 'manager-nouvelle-demande',
      kind: 'manager-nouvelle-demande',
      title: 'Nouvelle demande',
      subtitle: 'Formulaire structuré et critères pondérés',
    });
  }

  async function handleSubmitDraft(demandeId: number): Promise<void> {
    setActionError(null);
    setSubmitMessage(null);
    try {
      const updated = await submitMutation.mutateAsync(demandeId);
      setSubmitMessage(
        `Demande #${String(updated.id)} soumise à la DRH (v${String(updated.version_courante)}).`,
      );
    } catch (err: unknown) {
      setActionError(
        err instanceof ApiError ? err.message : 'Impossible de soumettre le brouillon.',
      );
    }
  }

  // -------------------------------------------------------------------------
  // Vue détail d'une demande sélectionnée
  // -------------------------------------------------------------------------
  if (selectedDemandeId !== null) {
    if (detailQuery.isPending) {
      return <LoadingState label="Chargement du dossier de demande…" />;
    }
    if (detailQuery.isError) {
      return (
        <ErrorState
          title="Impossible de charger cette demande"
          message={detailQuery.error.message}
          onRetry={() => {
            void detailQuery.refetch();
          }}
        />
      );
    }

    const demande = detailQuery.data;
    const sortedVersions = [...demande.versions].sort((a, b) => b.numero - a.numero);
    const latestVersion = sortedVersions[0];
    const displayedVersion =
      sortedVersions.find((v) => v.numero === selectedVersionNum) ?? latestVersion;

    return (
      <div className="demandes-detail">
        <div className="demandes-detail__nav">
          <button
            type="button"
            className="btn-secondary btn-secondary--sm"
            onClick={() => {
              setSelectedDemandeId(null);
              setSelectedVersionNum(null);
              setActionError(null);
            }}
          >
            ← Retour à mes demandes
          </button>
          <span className="version-badge" data-testid="demande-version-badge">
            v{demande.version_courante}
          </span>
        </div>

        {submitMessage ? (
          <div className="demande-alert demande-alert--success" role="status">
            {submitMessage}
          </div>
        ) : null}

        {actionError ? (
          <div className="demande-alert demande-alert--danger" role="alert">
            {actionError}
          </div>
        ) : null}

        <header className="demandes-detail__header">
          <div className="demandes-detail__title-row">
            <h3 className="demandes-detail__title">
              {latestVersion?.intitule ?? `Demande #${String(demande.id)}`}
            </h3>
            <StatusBadge status={demande.statut} />
          </div>
          <p className="demandes-detail__meta">
            Demande #{demande.id} · Créée le {formatDateFr(demande.created_at)} ·{' '}
            {latestVersion?.nb_postes ?? 1} poste{(latestVersion?.nb_postes ?? 1) > 1 ? 's' : ''}
          </p>
          <NineStepTimeline
            currentStep={mapDemandeStatusToStep(demande.statut)}
            tone={getTimelineTone(demande.statut)}
          />
        </header>

        {demande.statut === 'PRECISION_DEMANDEE' && latestVersion ? (
          <PrecisionResponseDrawer
            key={`precision-${String(demande.id)}-v${String(demande.version_courante)}`}
            demande={demande}
            latestVersion={latestVersion}
            onSuccess={(updated) => {
              setSelectedVersionNum(updated.version_courante);
              setSubmitMessage(
                `Version v${String(updated.version_courante)} transmise à la DRH. La version précédente reste consultable.`,
              );
            }}
          />
        ) : null}

        {demande.statut === 'REFUSEE' ? (
          <div className="refusal-banner" role="alert" data-testid="demande-refusal-banner">
            <span className="refusal-banner__icon" aria-hidden="true">
              <XCircleIcon size={18} />
            </span>
            <div>
              <p className="refusal-banner__title">Demande refusée définitivement par la DRH</p>
              <p className="refusal-banner__desc">
                Ce dossier est clôturé et ne peut plus être modifié. Vous pouvez créer une nouvelle
                demande si le contexte budgétaire ou métier évolue.
              </p>
            </div>
          </div>
        ) : null}

        {demande.statut === 'BROUILLON' ? (
          <div className="demandes-detail__draft-cta">
            <p className="form-hint">
              Ce brouillon est privé. Soumettez-le pour déclencher l’examen par la DRH.
            </p>
            <button
              type="button"
              className="btn-primary"
              disabled={submitMutation.isPending}
              onClick={() => {
                void handleSubmitDraft(demande.id);
              }}
            >
              {submitMutation.isPending ? 'Soumission…' : 'Soumettre à la DRH'}
            </button>
          </div>
        ) : null}

        {sortedVersions.length > 1 ? (
          <div className="version-tabs" role="tablist" aria-label="Versions de la fiche">
            {sortedVersions.map((ver) => {
              const active = displayedVersion?.numero === ver.numero;
              return (
                <button
                  key={ver.id}
                  type="button"
                  role="tab"
                  aria-selected={active}
                  className={`version-tabs__btn${active ? ' version-tabs__btn--active' : ''}`}
                  onClick={() => {
                    setSelectedVersionNum(ver.numero);
                  }}
                >
                  v{ver.numero}
                  {ver.locked_at ? ' · figée' : ''}
                </button>
              );
            })}
          </div>
        ) : null}

        {displayedVersion ? (
          <section
            className="demande-version-card"
            aria-label={`Fiche version v${String(displayedVersion.numero)}`}
          >
            <div className="demande-version-card__head">
              <strong>Fiche de besoin · v{displayedVersion.numero}</strong>
              <span className="form-hint">
                {CAUSE_LABELS[displayedVersion.cause]}
                {displayedVersion.poste_remplace ? ` (${displayedVersion.poste_remplace})` : ''}
              </span>
            </div>

            <div className="demande-version-card__facts">
              <div>
                <span className="fact-label">Lieux</span>
                <span className="fact-value">
                  {displayedVersion.lieux_json
                    .map((l) => `${l.wilaya} (${String(l.nb_postes)})`)
                    .join(', ')}
                </span>
              </div>
              <div>
                <span className="fact-label">Expérience min.</span>
                <span className="fact-value">{displayedVersion.experience_min_mois} mois</span>
              </div>
              {displayedVersion.type_contrat ? (
                <div>
                  <span className="fact-label">Contrat</span>
                  <span className="fact-value">{displayedVersion.type_contrat}</span>
                </div>
              ) : null}
            </div>

            <div className="demande-version-card__text">
              <h4>Justification</h4>
              <p>{displayedVersion.justification}</p>
            </div>

            <div className="demande-version-card__text">
              <h4>Missions</h4>
              <p>{displayedVersion.missions}</p>
            </div>

            <div className="demande-version-card__criteria">
              <h4>Critères pondérés (v{displayedVersion.numero})</h4>
              <table className="doxa-table">
                <thead>
                  <tr>
                    <th scope="col">Rang</th>
                    <th scope="col">Critère</th>
                    <th scope="col">Catégorie</th>
                    <th scope="col">Vérif.</th>
                    <th scope="col" className="doxa-table__num">
                      Poids
                    </th>
                  </tr>
                </thead>
                <tbody>
                  {[...displayedVersion.criteres]
                    .sort((a, b) => a.rang - b.rang)
                    .map((crit) => (
                      <tr key={crit.id}>
                        <td>#{crit.rang}</td>
                        <td>
                          <strong>{crit.libelle}</strong>
                        </td>
                        <td>
                          <span
                            className={`criteria-pill criteria-pill--sm criteria-pill--${crit.categorie === 'INDISPENSABLE' ? 'indispensable' : 'formable'}`}
                          >
                            {crit.categorie}
                          </span>
                        </td>
                        <td>{MODE_VERIFICATION_LABELS[crit.mode_verification]}</td>
                        <td className="doxa-table__num">
                          <strong>{formatWeightPercent(crit.poids)}</strong>
                        </td>
                      </tr>
                    ))}
                </tbody>
              </table>
            </div>
          </section>
        ) : null}

        {demande.precisions.length > 0 ? (
          <section className="precision-history" aria-label="Historique des précisions DRH">
            <h4>Échanges DRH ({demande.precisions.length})</h4>
            <ul className="precision-history__list">
              {demande.precisions.map((item) => (
                <li key={item.id} className="precision-history__item">
                  <p className="precision-history__q">
                    <strong>Question DRH :</strong> {item.question}
                  </p>
                  {item.reponse ? (
                    <p className="precision-history__a">
                      <strong>Votre réponse :</strong> {item.reponse}
                    </p>
                  ) : (
                    <p className="precision-history__pending">En attente de réponse</p>
                  )}
                </li>
              ))}
            </ul>
          </section>
        ) : null}
      </div>
    );
  }

  // -------------------------------------------------------------------------
  // Vue liste compacte « Mes demandes »
  // -------------------------------------------------------------------------
  const items = listQuery.data?.items ?? [];
  const precisionCount = items.filter((item) => item.statut === 'PRECISION_DEMANDEE').length;

  return (
    <div className="demandes-panel">
      <div className="demandes-panel__toolbar">
        <button
          type="button"
          className="btn-primary btn-primary--sm"
          onClick={openNewDemandeDrawer}
        >
          <FilePlusIcon size={15} />
          <span>Nouvelle demande</span>
        </button>
        {precisionCount > 0 ? (
          <span className="demandes-panel__amber-count">
            <HelpCircleIcon size={14} />
            <span>
              {precisionCount} demande{precisionCount > 1 ? 's' : ''} à préciser
            </span>
          </span>
        ) : null}
      </div>

      {submitMessage ? (
        <div className="demande-alert demande-alert--success" role="status">
          {submitMessage}
        </div>
      ) : null}

      <div className="filter-chips" role="group" aria-label="Filtrer mes demandes par statut">
        {FILTER_OPTIONS.map((option) => {
          const active = statusFilter === option.value;
          return (
            <button
              key={option.value}
              type="button"
              className={`filter-chip${active ? ' filter-chip--active' : ''}`}
              aria-pressed={active}
              onClick={() => {
                setStatusFilter(option.value);
              }}
            >
              {option.label}
            </button>
          );
        })}
      </div>

      {listQuery.isPending ? (
        <LoadingState label="Chargement de vos demandes…" />
      ) : listQuery.isError ? (
        <ErrorState
          title="Erreur lors du chargement"
          message={listQuery.error.message}
          onRetry={() => {
            void listQuery.refetch();
          }}
        />
      ) : items.length === 0 ? (
        <EmptyState
          icon={<FileTextIcon size={20} />}
          title="Aucune demande dans cette vue"
          description="Exprimez un nouveau besoin de recrutement avec ses critères pondérés pour le transmettre à la DRH."
          action={
            <button type="button" className="btn-primary" onClick={openNewDemandeDrawer}>
              Créer une demande
            </button>
          }
        />
      ) : (
        <ul className="demande-cards-list">
          {items.map((demande) => {
            const isPrecision = demande.statut === 'PRECISION_DEMANDEE';
            const isRefused = demande.statut === 'REFUSEE';
            return (
              <li key={demande.id}>
                <button
                  type="button"
                  className={`demande-card${isPrecision ? ' demande-card--precision' : ''}${isRefused ? ' demande-card--refused' : ''}`}
                  onClick={() => {
                    setSelectedDemandeId(demande.id);
                    setSelectedVersionNum(demande.version_courante);
                    setSubmitMessage(null);
                  }}
                >
                  <div className="demande-card__top">
                    <div className="demande-card__titles">
                      <span className="demande-card__ref">
                        DR-{String(demande.id).padStart(3, '0')} ·{' '}
                        <span className="version-badge version-badge--inline">
                          v{demande.version_courante}
                        </span>
                      </span>
                      <strong className="demande-card__name">{demande.intitule_courant}</strong>
                    </div>
                    <StatusBadge status={demande.statut} />
                  </div>

                  <p className="demande-card__meta">
                    {demande.nb_postes_courant} poste{demande.nb_postes_courant > 1 ? 's' : ''} ·{' '}
                    {formatDateFr(demande.created_at)}
                  </p>

                  <NineStepTimeline
                    currentStep={mapDemandeStatusToStep(demande.statut)}
                    tone={getTimelineTone(demande.statut)}
                    compact
                  />

                  {isPrecision ? (
                    <div className="demande-card__callout demande-card__callout--amber">
                      Précisions demandées par la DRH — votre demande n’est pas refusée. Cliquez
                      pour répondre.
                    </div>
                  ) : isRefused ? (
                    <div className="demande-card__callout demande-card__callout--danger">
                      Demande refusée définitivement.
                    </div>
                  ) : null}
                </button>
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}
