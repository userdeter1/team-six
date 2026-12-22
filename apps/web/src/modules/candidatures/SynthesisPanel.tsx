import { useMemo, useState } from 'react';

import { useSyntheseQuery, useTransmettreSyntheseMutation } from '@/modules/decisions';
import { useOffresQuery } from '@/modules/offres';
import { ApiError } from '@/shared/api/http';
import { setActiveOffreContext, usePanelState } from '@/shared/panelStore';
import { AlertTriangleIcon, CheckCircleIcon, TableIcon } from '@/shared/ui/Icons';
import { EmptyState, ErrorState, LoadingState } from '@/shared/ui/StateViews';
import { StatusBadge } from '@/shared/ui/StatusBadge';

function formatScore(value: number | null): string {
  if (value === null || !Number.isFinite(value)) return '—';
  return value.toFixed(2);
}

export interface SynthesisPanelProps {
  initialOffreId?: number | null;
}

export function SynthesisPanel({ initialOffreId = null }: SynthesisPanelProps) {
  const { activeOffreId } = usePanelState();
  const offresQuery = useOffresQuery({ limit: 100 });
  const offres = useMemo(() => offresQuery.data?.items ?? [], [offresQuery.data]);

  const [selectedOffreId, setSelectedOffreId] = useState<number | null>(
    initialOffreId ?? activeOffreId,
  );
  const [successMessage, setSuccessMessage] = useState<string | null>(null);

  const resolvedOffreId = useMemo(() => {
    if (selectedOffreId !== null && offres.some((item) => item.id === selectedOffreId)) {
      return selectedOffreId;
    }
    const synthOffer = offres.find(
      (item) => item.statut === 'EN_SYNTHESE' || item.statut === 'EN_EVALUATION',
    );
    return synthOffer?.id ?? offres[0]?.id ?? null;
  }, [offres, selectedOffreId]);

  const syntheseQuery = useSyntheseQuery(resolvedOffreId);
  const transmitMutation = useTransmettreSyntheseMutation(resolvedOffreId ?? 0);

  const synthese = syntheseQuery.data ?? null;

  function handleSelectOffre(nextId: number) {
    setSelectedOffreId(nextId);
    setSuccessMessage(null);
    const matched = offres.find((item) => item.id === nextId);
    if (matched) {
      setActiveOffreContext(matched.id, matched.intitule_courant);
    }
  }

  function handleTransmit() {
    if (resolvedOffreId === null) return;
    setSuccessMessage(null);
    transmitMutation.mutate(undefined, {
      onSuccess: (res) => {
        setSuccessMessage(
          `Synthèse #${String(res.synthese_id)} transmise à la DRH et au Manager (statut : ${res.offre_statut}).`,
        );
      },
    });
  }

  if (offresQuery.isPending) {
    return <LoadingState label="Chargement des offres…" compact />;
  }

  if (offres.length === 0) {
    return (
      <EmptyState
        icon={<TableIcon size={20} />}
        title="Aucune offre disponible pour synthèse"
        description="La synthèse comparative apparaît dès que des entretiens sont évalués."
      />
    );
  }

  const missingCount = synthese?.entretiens_sans_grille_ids.length ?? 0;
  const alreadyTransmitted = Boolean(synthese?.transmise_le);

  return (
    <div className="drh-panel">
      <div className="drh-filter-field">
        <label htmlFor="rec-synth-offre-select">Campagne à synthétiser</label>
        <select
          id="rec-synth-offre-select"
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

      {successMessage ? (
        <div className="drh-banner drh-banner--success" role="status">
          <CheckCircleIcon size={15} />
          <span>{successMessage}</span>
        </div>
      ) : null}

      {syntheseQuery.isPending ? (
        <LoadingState label="Calcul de la synthèse comparative…" compact />
      ) : syntheseQuery.isError ? (
        <ErrorState
          title="Synthèse indisponible"
          message={
            syntheseQuery.error instanceof ApiError
              ? syntheseQuery.error.detail
              : 'Impossible de charger la synthèse de cette offre.'
          }
          onRetry={() => {
            void syntheseQuery.refetch();
          }}
        />
      ) : synthese ? (
        <section
          className="drh-detail-card"
          aria-label={`Synthèse comparative de l’offre #${String(synthese.offre_id)}`}
        >
          <header className="drh-detail-card__header">
            <div>
              <div className="drh-detail-card__eyebrow">
                <span>Offre #{synthese.offre_id}</span>
                <span>
                  {synthese.nb_postes} poste{synthese.nb_postes > 1 ? 's' : ''}
                </span>
                <span>
                  {synthese.nb_evaluations_soumises} grille(s) /{' '}
                  {synthese.entretiens_realises_total} entretien(s)
                </span>
              </div>
              <h3 className="drh-detail-card__title">{synthese.offre_titre}</h3>
            </div>
            <StatusBadge status={synthese.offre_statut} />
          </header>

          {missingCount > 0 ? (
            <div className="drh-callout drh-callout--warning" role="alert">
              <div className="drh-callout__head">
                <AlertTriangleIcon size={16} />
                <strong>
                  Transmission bloquée : {missingCount} grille{missingCount > 1 ? 's' : ''}{' '}
                  d’évaluation manquante{missingCount > 1 ? 's' : ''}
                </strong>
              </div>
              <p className="drh-callout__text">
                Entretien(s) réalisé(s) sans grille soumise :{' '}
                {synthese.entretiens_sans_grille_ids.map((id) => `#${String(id)}`).join(', ')}.
              </p>
            </div>
          ) : null}

          {synthese.version_mismatch_detected ? (
            <div className="drh-callout drh-callout--warning" role="alert">
              <div className="drh-callout__head">
                <AlertTriangleIcon size={16} />
                <strong>
                  Alerte divergence versioning (
                  {synthese.versions_comparees.map((v) => `v${String(v)}`).join(' vs ')})
                </strong>
              </div>
              <p className="drh-callout__text">
                Des évaluations reposent sur des versions différentes de la grille de critères.
                Cette alerte sera automatiquement transmise à la DRH et au Manager.
              </p>
            </div>
          ) : null}

          <div className="drh-text-block">
            <h4>Matrice candidats × critères ({synthese.candidats.length} candidat(s))</h4>
            {synthese.candidats.length === 0 ? (
              <p className="drh-muted">Aucune évaluation soumise pour le moment.</p>
            ) : (
              <div className="drh-table-wrap">
                <table className="drh-table">
                  <thead>
                    <tr>
                      <th>Candidat</th>
                      <th>Pondérée</th>
                      <th>Globale</th>
                      <th>Critères évalués</th>
                    </tr>
                  </thead>
                  <tbody>
                    {synthese.candidats.map((cand) => (
                      <tr key={cand.candidature_id}>
                        <td>
                          <strong>{cand.candidat_nom}</strong>
                          <div className="drh-muted">{cand.nb_evaluations} éval(s)</div>
                        </td>
                        <td>
                          <strong>{formatScore(cand.moyenne_ponderee)}</strong>
                        </td>
                        <td>{formatScore(cand.moyenne_globale)}</td>
                        <td>
                          <div className="drh-cand-criteria-mini">
                            {cand.criteres.map((crit) => (
                              <span
                                key={crit.critere_id}
                                className={`drh-score-chip${crit.ecart >= 2 ? ' drh-score-chip--div' : ''}`}
                              >
                                {crit.critere_libelle} ({crit.poids}%): {crit.moyenne.toFixed(1)}
                              </span>
                            ))}
                          </div>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>

          {transmitMutation.isError ? (
            <p className="drh-form-error" role="alert">
              {transmitMutation.error instanceof ApiError
                ? transmitMutation.error.detail
                : 'Impossible de transmettre la synthèse.'}
            </p>
          ) : null}

          <footer className="drh-detail-card__footer">
            {alreadyTransmitted ? (
              <span className="drh-lock-pill">Synthèse déjà transmise à la DRH et au Manager</span>
            ) : (
              <button
                type="button"
                className="btn btn--primary"
                disabled={!synthese.pret_pour_transmission || transmitMutation.isPending}
                onClick={handleTransmit}
              >
                {transmitMutation.isPending
                  ? 'Transmission en cours…'
                  : 'Transmettre à la DRH et au Manager'}
              </button>
            )}
          </footer>
        </section>
      ) : null}
    </div>
  );
}
