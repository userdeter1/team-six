import { type SyntheticEvent, useMemo, useState } from 'react';

import { ApiError } from '@/shared/api/http';
import { openPanel } from '@/shared/panelStore';
import { AlertTriangleIcon, CheckCircleIcon, HelpCircleIcon, ShieldIcon } from '@/shared/ui/Icons';
import { ErrorState, LoadingState } from '@/shared/ui/StateViews';
import { StatusBadge } from '@/shared/ui/StatusBadge';

import {
  useCloturerDecisionMutation,
  useDecisionQuery,
  useSubmitDecisionAvisMutation,
  useSyntheseQuery,
} from './api';
import {
  type ClotureDecisionResponse,
  DECISION_MODE_LABELS,
  type DecisionOpinionRead,
  OPINION_TYPE_LABELS,
  type OpinionType,
  avisDecisionPayloadSchema,
  clotureDecisionPayloadSchema,
} from './schemas';

type DisagreementPath = 'COMPLEMENT' | 'REVISION' | 'OVERRIDE';

function formatDateTime(iso: string | null | undefined): string {
  if (!iso) return '—';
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

function formatScore(value: number | null): string {
  if (value === null || !Number.isFinite(value)) return '—';
  return value.toFixed(2);
}

function getLatestOpinion(
  opinions: readonly DecisionOpinionRead[],
  role: 'drh' | 'manager',
): DecisionOpinionRead | null {
  let latest: DecisionOpinionRead | null = null;
  for (const opinion of opinions) {
    if (opinion.role !== role) continue;
    if (latest === null || opinion.revision_number > latest.revision_number) {
      latest = opinion;
    }
  }
  return latest;
}

export interface DecisionGovernanceDrawerProps {
  offreId: number;
}

export function DecisionGovernanceDrawer({ offreId }: DecisionGovernanceDrawerProps) {
  const syntheseQuery = useSyntheseQuery(offreId);
  const decisionQuery = useDecisionQuery(offreId);
  const avisMutation = useSubmitDecisionAvisMutation(offreId);
  const clotureMutation = useCloturerDecisionMutation(offreId);

  const [avisType, setAvisType] = useState<OpinionType>('RETENIR');
  const [selectedCandidateIds, setSelectedCandidateIds] = useState<number[]>([]);
  const [avisMotif, setAvisMotif] = useState('');
  const [avisError, setAvisError] = useState<string | null>(null);
  const [avisSuccess, setAvisSuccess] = useState<string | null>(null);

  const [governanceMode, setGovernanceMode] = useState<'CO_VALIDATE' | 'DRH_ALONE'>('CO_VALIDATE');
  const [disagreementPath, setDisagreementPath] = useState<DisagreementPath>('OVERRIDE');
  const [overrideOutcome, setOverrideOutcome] = useState<
    'CLOTURER_RETENUE' | 'CLOTURER_SANS_SUITE'
  >('CLOTURER_RETENUE');
  const [overrideCandidateIds, setOverrideCandidateIds] = useState<number[]>([]);
  const [arbitrageMotif, setArbitrageMotif] = useState('');
  const [clotureError, setClotureError] = useState<string | null>(null);
  const [closureResult, setClosureResult] = useState<ClotureDecisionResponse | null>(null);

  const synthese = syntheseQuery.data ?? null;
  const decision = decisionQuery.data ?? null;

  const candidateNameById = useMemo(() => {
    const map = new Map<number, string>();
    for (const candidate of synthese?.candidats ?? []) {
      map.set(candidate.candidature_id, candidate.candidat_nom);
    }
    return map;
  }, [synthese]);

  const latestDrhOpinion = useMemo(
    () => (decision ? getLatestOpinion(decision.opinions, 'drh') : null),
    [decision],
  );
  const latestManagerOpinion = useMemo(
    () => (decision ? getLatestOpinion(decision.opinions, 'manager') : null),
    [decision],
  );

  const isClosed =
    decision?.statut === 'CLOTUREE_RETENUE' || decision?.statut === 'CLOTUREE_SANS_SUITE';
  const isDisagreement = decision?.statut === 'DESACCORD_A_ARBITRER';
  const hasExistingDrhOpinion = latestDrhOpinion !== null;

  function formatCandidateList(ids: readonly number[]): string {
    if (ids.length === 0) return 'Aucun candidat retenu';
    return ids.map((id) => candidateNameById.get(id) ?? `Candidature #${String(id)}`).join(', ');
  }

  function toggleCandidate(
    current: number[],
    setter: (next: number[]) => void,
    candidatureId: number,
  ) {
    if (current.includes(candidatureId)) {
      setter(current.filter((id) => id !== candidatureId));
    } else {
      setter([...current, candidatureId]);
    }
  }

  function handleSubmitAvis(event: SyntheticEvent<HTMLFormElement>) {
    event.preventDefault();
    setAvisError(null);
    setAvisSuccess(null);

    const parsed = avisDecisionPayloadSchema.safeParse({
      avis: avisType,
      candidature_ids: avisType === 'RETENIR' ? selectedCandidateIds : [],
      motif: avisMotif.trim() || null,
      isRevision: hasExistingDrhOpinion,
    });

    if (!parsed.success) {
      setAvisError(parsed.error.issues[0]?.message ?? 'Veuillez vérifier votre avis.');
      return;
    }

    avisMutation.mutate(parsed.data, {
      onSuccess: (updated) => {
        setAvisMotif('');
        setAvisSuccess(
          updated.statut === 'DESACCORD_A_ARBITRER'
            ? 'Avis DRH enregistré : un désaccord avec le manager est constaté et requiert un arbitrage.'
            : updated.closure_ready_double_validation
              ? 'Avis DRH enregistré : vos avis sont alignés, vous pouvez clôturer en double validation.'
              : 'Avis DRH enregistré dans l’historique append-only.',
        );
      },
    });
  }

  function handleAlignWithManager() {
    if (!latestManagerOpinion) return;
    setAvisType(latestManagerOpinion.avis);
    setSelectedCandidateIds([...latestManagerOpinion.candidature_ids]);
    setAvisMotif(
      'Après concertation externe avec le Manager, je révise mon avis pour converger vers une double validation.',
    );
    setAvisError(null);
    setDisagreementPath('REVISION');
  }

  function handleAutonomousDrhClosure(event: SyntheticEvent<HTMLFormElement>) {
    event.preventDefault();
    setClotureError(null);

    const parsed = clotureDecisionPayloadSchema.safeParse({
      action: overrideOutcome,
      decision_mode: 'DRH_UNILATERAL_OVERRIDE',
      candidature_ids_retenues: overrideOutcome === 'CLOTURER_RETENUE' ? overrideCandidateIds : [],
      motif_arbitrage: arbitrageMotif.trim() || null,
    });

    if (!parsed.success) {
      setClotureError(
        parsed.error.issues[0]?.message ??
          'Le motif de décision autonome DRH (DRH_UNILATERAL_OVERRIDE) est obligatoire.',
      );
      return;
    }

    clotureMutation.mutate(parsed.data, {
      onSuccess: (res) => {
        setArbitrageMotif('');
        setClosureResult(res);
      },
    });
  }

  function handleDoubleValidationClosure() {
    if (!decision || !latestDrhOpinion) return;
    setClotureError(null);

    const action =
      latestDrhOpinion.avis === 'NE_RETENIR_PERSONNE' ? 'CLOTURER_SANS_SUITE' : 'CLOTURER_RETENUE';
    const candidateIds = action === 'CLOTURER_RETENUE' ? latestDrhOpinion.candidature_ids : [];

    const parsed = clotureDecisionPayloadSchema.safeParse({
      action,
      decision_mode: 'DOUBLE_VALIDATION',
      candidature_ids_retenues: candidateIds,
      motif_arbitrage: null,
    });

    if (!parsed.success) {
      setClotureError(parsed.error.issues[0]?.message ?? 'Impossible de clôturer.');
      return;
    }

    clotureMutation.mutate(parsed.data, {
      onSuccess: (res) => {
        setClosureResult(res);
      },
    });
  }

  function handleDisagreementAction(event: SyntheticEvent<HTMLFormElement>) {
    event.preventDefault();
    setClotureError(null);

    if (disagreementPath === 'COMPLEMENT') {
      const parsed = clotureDecisionPayloadSchema.safeParse({
        action: 'DEMANDER_COMPLEMENT',
        decision_mode: null,
        candidature_ids_retenues: [],
        motif_arbitrage: arbitrageMotif.trim() || null,
      });

      if (!parsed.success) {
        setClotureError(
          parsed.error.issues[0]?.message ?? 'Précisez le complément d’évaluation attendu.',
        );
        return;
      }

      clotureMutation.mutate(parsed.data, {
        onSuccess: (res) => {
          setArbitrageMotif('');
          setClosureResult(res);
        },
      });
      return;
    }

    if (disagreementPath === 'OVERRIDE') {
      const parsed = clotureDecisionPayloadSchema.safeParse({
        action: overrideOutcome,
        decision_mode: 'DRH_UNILATERAL_OVERRIDE',
        candidature_ids_retenues:
          overrideOutcome === 'CLOTURER_RETENUE' ? overrideCandidateIds : [],
        motif_arbitrage: arbitrageMotif.trim() || null,
      });

      if (!parsed.success) {
        setClotureError(
          parsed.error.issues[0]?.message ??
            'Le motif d’arbitrage DRH (DRH_UNILATERAL_OVERRIDE) est obligatoire.',
        );
        return;
      }

      clotureMutation.mutate(parsed.data, {
        onSuccess: (res) => {
          setArbitrageMotif('');
          setClosureResult(res);
        },
      });
    }
  }

  if (syntheseQuery.isPending || decisionQuery.isPending) {
    return <LoadingState label="Chargement de la synthèse et de la décision…" compact />;
  }

  if (syntheseQuery.isError) {
    return (
      <ErrorState
        title="Synthèse indisponible"
        message={
          syntheseQuery.error instanceof ApiError
            ? syntheseQuery.error.detail
            : 'Impossible de charger la synthèse comparative.'
        }
        onRetry={() => {
          void syntheseQuery.refetch();
        }}
      />
    );
  }

  if (!synthese) return null;

  const decisionNotStarted =
    decisionQuery.isError &&
    decisionQuery.error instanceof ApiError &&
    decisionQuery.error.status === 404;

  return (
    <section
      className="drh-detail-card"
      aria-label={`Décision finale pour l’offre #${String(synthese.offre_id)}`}
    >
      <header className="drh-detail-card__header">
        <div>
          <div className="drh-detail-card__eyebrow">
            <span>Offre #{synthese.offre_id}</span>
            <span>
              {synthese.nb_postes} poste{synthese.nb_postes > 1 ? 's' : ''}
            </span>
            <span>{synthese.nb_evaluations_soumises} évaluation(s) soumise(s)</span>
          </div>
          <h3 className="drh-detail-card__title">{synthese.offre_titre}</h3>
        </div>
        <StatusBadge status={decision?.statut ?? synthese.offre_statut} />
      </header>

      {synthese.version_mismatch_detected ? (
        <div className="drh-callout drh-callout--warning" role="alert">
          <div className="drh-callout__head">
            <AlertTriangleIcon size={16} />
            <strong>
              Alerte versioning : grilles hétérogènes (
              {synthese.versions_comparees.map((v) => `v${String(v)}`).join(' vs ')})
            </strong>
          </div>
          <p className="drh-callout__text">
            Les candidats de cette campagne ont été évalués sur des versions différentes de la
            grille de critères. Vérifiez la comparabilité des scores avant arbitrage.
          </p>
          {synthese.version_mismatch_details.length > 0 ? (
            <ul className="drh-mismatch-list">
              {synthese.version_mismatch_details.map((item) => (
                <li key={item.grille_version_id}>
                  <strong>Grille v{item.grille_version_numero}</strong> :{' '}
                  {item.candidature_ids.length} candidature(s) ({item.evaluation_ids.length}{' '}
                  évaluation(s))
                </li>
              ))}
            </ul>
          ) : null}
        </div>
      ) : null}

      <div className="drh-text-block">
        <h4>Synthèse comparative ({synthese.candidats.length} candidat(s))</h4>
        {synthese.candidats.length === 0 ? (
          <p className="drh-muted">Aucun candidat évalué dans cette synthèse.</p>
        ) : (
          <div className="drh-table-wrap">
            <table className="drh-table">
              <thead>
                <tr>
                  <th>Candidat</th>
                  <th>Pondérée</th>
                  <th>Globale</th>
                  <th>Évals</th>
                  <th>Versions</th>
                </tr>
              </thead>
              <tbody>
                {synthese.candidats.map((cand) => (
                  <tr key={cand.candidature_id}>
                    <td>
                      <strong>{cand.candidat_nom}</strong>
                      <div className="drh-cand-criteria-mini">
                        {cand.criteres.map((crit) => (
                          <span
                            key={crit.critere_id}
                            className={`drh-score-chip${crit.ecart >= 2 ? ' drh-score-chip--div' : ''}`}
                            title={`Min ${String(crit.note_min)} / Max ${String(crit.note_max)} (poids ${String(crit.poids)}%)`}
                          >
                            {crit.critere_libelle}: {crit.moyenne.toFixed(1)}
                          </span>
                        ))}
                      </div>
                    </td>
                    <td>
                      <strong>{formatScore(cand.moyenne_ponderee)}</strong>
                    </td>
                    <td>{formatScore(cand.moyenne_globale)}</td>
                    <td>{cand.nb_evaluations}</td>
                    <td>
                      {cand.grille_version_ids.map((vid) => (
                        <span key={vid} className="drh-version-pill">
                          G#{vid}
                        </span>
                      ))}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {decisionNotStarted ? (
        <div className="drh-callout drh-callout--neutral">
          <div className="drh-callout__head">
            <HelpCircleIcon size={15} />
            <strong>Synthèse non encore transmise en décision finale</strong>
          </div>
          <p className="drh-callout__text">
            Le recruteur doit transmettre la synthèse pour ouvrir le recueil des avis DRH et
            Manager.
          </p>
        </div>
      ) : decisionQuery.isError ? (
        <ErrorState
          title="Impossible de charger la décision"
          message={
            decisionQuery.error instanceof ApiError
              ? decisionQuery.error.detail
              : 'Erreur lors de la lecture de la décision.'
          }
          onRetry={() => {
            void decisionQuery.refetch();
          }}
        />
      ) : decision ? (
        <>
          <div className="drh-opinions-compare" aria-label="Comparaison des avis DRH et Manager">
            <div className="drh-opinion-card">
              <div className="drh-opinion-card__head">
                <strong>Avis DRH (Samira)</strong>
                {latestDrhOpinion ? (
                  <span className="drh-version-pill">Rév. #{latestDrhOpinion.revision_number}</span>
                ) : (
                  <span className="drh-chip">En attente</span>
                )}
              </div>
              {latestDrhOpinion ? (
                <>
                  <p className="drh-opinion-card__avis">
                    {OPINION_TYPE_LABELS[latestDrhOpinion.avis]}
                  </p>
                  {latestDrhOpinion.avis === 'RETENIR' ? (
                    <p className="drh-opinion-card__cands">
                      {formatCandidateList(latestDrhOpinion.candidature_ids)}
                    </p>
                  ) : null}
                  {latestDrhOpinion.motif ? (
                    <p className="drh-opinion-card__motif">« {latestDrhOpinion.motif} »</p>
                  ) : null}
                </>
              ) : (
                <p className="drh-muted">Aucun avis DRH enregistré.</p>
              )}
            </div>

            <div className="drh-opinion-card">
              <div className="drh-opinion-card__head">
                <strong>Avis Manager</strong>
                {latestManagerOpinion ? (
                  <span className="drh-version-pill">
                    Rév. #{latestManagerOpinion.revision_number}
                  </span>
                ) : (
                  <span className="drh-chip">En attente</span>
                )}
              </div>
              {latestManagerOpinion ? (
                <>
                  <p className="drh-opinion-card__avis">
                    {OPINION_TYPE_LABELS[latestManagerOpinion.avis]}
                  </p>
                  {latestManagerOpinion.avis === 'RETENIR' ? (
                    <p className="drh-opinion-card__cands">
                      {formatCandidateList(latestManagerOpinion.candidature_ids)}
                    </p>
                  ) : null}
                  {latestManagerOpinion.motif ? (
                    <p className="drh-opinion-card__motif">« {latestManagerOpinion.motif} »</p>
                  ) : null}
                </>
              ) : (
                <p className="drh-muted">En attente de l’avis du manager.</p>
              )}
            </div>
          </div>

          {avisSuccess ? (
            <div className="drh-banner drh-banner--success" role="status">
              <CheckCircleIcon size={15} />
              <span>{avisSuccess}</span>
            </div>
          ) : null}

          {closureResult ? (
            <div className="drh-banner drh-banner--success" role="status">
              <CheckCircleIcon size={15} />
              <div>
                <strong>
                  {closureResult.decision.statut === 'CLOTUREE_RETENUE'
                    ? 'Campagne clôturée avec recrutement retenu.'
                    : closureResult.decision.statut === 'CLOTUREE_SANS_SUITE'
                      ? 'Campagne clôturée sans suite.'
                      : 'Complément d’évaluation demandé.'}
                </strong>
                <p className="drh-banner__sub">
                  {closureResult.decision.decision_mode
                    ? `${DECISION_MODE_LABELS[closureResult.decision.decision_mode]} · `
                    : ''}
                  {closureResult.acces_evaluateurs_revoques} accès évaluateur(s) révoqué(s) ·{' '}
                  {closureResult.notifications_envoyees} notification(s) envoyée(s).
                </p>
              </div>
            </div>
          ) : null}

          {isClosed ? (
            <div className="drh-callout drh-callout--success">
              <div className="drh-callout__head">
                <CheckCircleIcon size={15} />
                <strong>
                  Décision clôturée le {formatDateTime(decision.cloturee_le)}
                  {decision.decision_mode
                    ? ` · ${DECISION_MODE_LABELS[decision.decision_mode]}`
                    : ''}
                </strong>
              </div>
              <p className="drh-callout__text">
                Candidat(s) retenu(s) : {formatCandidateList(decision.candidature_ids_retenues)}.
              </p>
              {decision.motif_arbitrage ? (
                <p className="drh-callout__text">
                  <strong>Motif d’arbitrage :</strong> {decision.motif_arbitrage}
                </p>
              ) : null}
            </div>
          ) : (
            <>
              {decision.aligned && decision.closure_ready_double_validation ? (
                <div className="drh-callout drh-callout--success">
                  <div className="drh-callout__head">
                    <CheckCircleIcon size={16} />
                    <strong>Accord DRH + Manager confirmé — Double validation prête</strong>
                  </div>
                  <p className="drh-callout__text">
                    Les deux avis convergent (
                    {latestDrhOpinion ? OPINION_TYPE_LABELS[latestDrhOpinion.avis] : ''}). La
                    clôture révoquera automatiquement les accès temporaires des évaluateurs.
                  </p>
                  {clotureError ? (
                    <p className="drh-form-error" role="alert">
                      {clotureError}
                    </p>
                  ) : null}
                  {clotureMutation.isError ? (
                    <p className="drh-form-error" role="alert">
                      {clotureMutation.error instanceof ApiError
                        ? clotureMutation.error.detail
                        : 'Erreur lors de la clôture en double validation.'}
                    </p>
                  ) : null}
                  <button
                    type="button"
                    className="btn btn--primary"
                    disabled={clotureMutation.isPending}
                    onClick={handleDoubleValidationClosure}
                  >
                    {clotureMutation.isPending
                      ? 'Clôture en cours…'
                      : 'Enregistrer & Clôturer (Double Validation)'}
                  </button>
                </div>
              ) : null}

              {!isDisagreement ? (
                <div className="drh-callout drh-callout--neutral">
                  <div className="drh-callout__head">
                    <strong>Mode de gouvernance de la décision DRH</strong>
                  </div>
                  <p className="drh-callout__text">
                    Choisissez de co-valider avec le Manager (double validation) ou de trancher
                    seule directement avec justification tracée.
                  </p>
                  <div
                    className="drh-choice-grid"
                    role="radiogroup"
                    aria-label="Mode de gouvernance DRH"
                  >
                    <button
                      type="button"
                      role="radio"
                      aria-checked={governanceMode === 'CO_VALIDATE'}
                      className={`drh-choice-card${
                        governanceMode === 'CO_VALIDATE' ? ' is-selected' : ''
                      }`}
                      onClick={() => {
                        setGovernanceMode('CO_VALIDATE');
                        setClotureError(null);
                      }}
                    >
                      <span className="drh-choice-card__head">
                        <strong>Co-valider avec le Manager</strong>
                      </span>
                      <span className="drh-choice-card__desc">
                        Recueil des deux avis. En cas de désaccord, l’un des deux révise son avis
                        après concertation.
                      </span>
                    </button>
                    <button
                      type="button"
                      role="radio"
                      aria-checked={governanceMode === 'DRH_ALONE'}
                      className={`drh-choice-card drh-choice-card--disagreement${
                        governanceMode === 'DRH_ALONE' ? ' is-selected' : ''
                      }`}
                      onClick={() => {
                        setGovernanceMode('DRH_ALONE');
                        setClotureError(null);
                      }}
                    >
                      <span className="drh-choice-card__head">
                        <strong>Trancher seule (Décision autonome DRH)</strong>
                      </span>
                      <span className="drh-choice-card__desc">
                        Clôturer directement sans attendre le Manager (`DRH_UNILATERAL_OVERRIDE`)
                        avec motif obligatoire.
                      </span>
                    </button>
                  </div>

                  {governanceMode === 'DRH_ALONE' ? (
                    <form className="drh-subform" onSubmit={handleAutonomousDrhClosure} noValidate>
                      <div className="drh-field">
                        <label className="drh-field-label" htmlFor="drh-alone-outcome">
                          Issue de la décision autonome DRH
                        </label>
                        <select
                          id="drh-alone-outcome"
                          className="drh-select"
                          value={overrideOutcome}
                          onChange={(event) => {
                            setOverrideOutcome(
                              event.target.value as 'CLOTURER_RETENUE' | 'CLOTURER_SANS_SUITE',
                            );
                          }}
                        >
                          <option value="CLOTURER_RETENUE">
                            Clôturer en retenant un ou des candidats
                          </option>
                          <option value="CLOTURER_SANS_SUITE">
                            Clôturer sans suite (aucun candidat retenu)
                          </option>
                        </select>
                      </div>

                      {overrideOutcome === 'CLOTURER_RETENUE' ? (
                        <fieldset className="drh-checkbox-fieldset">
                          <legend className="drh-field-label">
                            Candidat(s) retenu(s) par décision DRH *
                          </legend>
                          {synthese.candidats.map((cand) => (
                            <label key={cand.candidature_id} className="drh-checkbox-row">
                              <input
                                type="checkbox"
                                checked={overrideCandidateIds.includes(cand.candidature_id)}
                                onChange={() => {
                                  toggleCandidate(
                                    overrideCandidateIds,
                                    setOverrideCandidateIds,
                                    cand.candidature_id,
                                  );
                                }}
                              />
                              <span>
                                {cand.candidat_nom} (score {formatScore(cand.moyenne_ponderee)})
                              </span>
                            </label>
                          ))}
                        </fieldset>
                      ) : null}

                      <div className="drh-field">
                        <label className="drh-field-label" htmlFor="drh-alone-motif">
                          Motif obligatoire de la décision autonome DRH *
                        </label>
                        <textarea
                          id="drh-alone-motif"
                          className="drh-textarea"
                          rows={3}
                          value={arbitrageMotif}
                          placeholder="Expliquez la raison de la décision autonome DRH (urgence, délégation, critères objectifs…)."
                          onChange={(event) => {
                            setArbitrageMotif(event.target.value);
                          }}
                        />
                      </div>

                      {clotureError ? (
                        <p className="drh-form-error" role="alert">
                          {clotureError}
                        </p>
                      ) : null}

                      {clotureMutation.isError ? (
                        <p className="drh-form-error" role="alert">
                          {clotureMutation.error instanceof ApiError
                            ? clotureMutation.error.detail
                            : 'Impossible d’enregistrer la décision autonome DRH.'}
                        </p>
                      ) : null}

                      <button
                        type="submit"
                        className="btn btn--disagreement"
                        disabled={clotureMutation.isPending}
                      >
                        {clotureMutation.isPending
                          ? 'Clôture en cours…'
                          : 'Clôturer seule (Décision autonome DRH)'}
                      </button>
                    </form>
                  ) : null}
                </div>
              ) : null}

              {isDisagreement ? (
                <div className="drh-callout drh-callout--disagreement">
                  <div className="drh-callout__head">
                    <AlertTriangleIcon size={16} />
                    <strong>Désaccord DRH / Manager à arbitrer</strong>
                  </div>
                  <p className="drh-callout__text">
                    Les avis divergent. Après concertation externe entre la DRH et le Manager, l’un
                    des deux peut réviser son avis pour converger en double validation, ou
                    choisissez une autre voie de gouvernance ci-dessous :
                  </p>
                  {latestManagerOpinion ? (
                    <div style={{ marginBottom: '0.5rem' }}>
                      <button
                        type="button"
                        className="btn btn--secondary btn--sm"
                        onClick={handleAlignWithManager}
                      >
                        M’aligner sur l’avis du Manager (
                        {OPINION_TYPE_LABELS[latestManagerOpinion.avis]})
                      </button>
                    </div>
                  ) : null}

                  <div
                    className="drh-choice-grid"
                    role="radiogroup"
                    aria-label="Voie de résolution du désaccord"
                  >
                    <button
                      type="button"
                      role="radio"
                      aria-checked={disagreementPath === 'COMPLEMENT'}
                      className={`drh-choice-card drh-choice-card--warning${
                        disagreementPath === 'COMPLEMENT' ? ' is-selected' : ''
                      }`}
                      onClick={() => {
                        setDisagreementPath('COMPLEMENT');
                        setClotureError(null);
                      }}
                    >
                      <span className="drh-choice-card__head">
                        <strong>1. Complément</strong>
                      </span>
                      <span className="drh-choice-card__desc">
                        Demander un complément d’évaluation ou d’entretien.
                      </span>
                    </button>

                    <button
                      type="button"
                      role="radio"
                      aria-checked={disagreementPath === 'REVISION'}
                      className={`drh-choice-card${
                        disagreementPath === 'REVISION' ? ' is-selected' : ''
                      }`}
                      onClick={() => {
                        setDisagreementPath('REVISION');
                        setClotureError(null);
                      }}
                    >
                      <span className="drh-choice-card__head">
                        <strong>2. Réviser mon avis</strong>
                      </span>
                      <span className="drh-choice-card__desc">
                        Enregistrer une révision motivée pour converger.
                      </span>
                    </button>

                    <button
                      type="button"
                      role="radio"
                      aria-checked={disagreementPath === 'OVERRIDE'}
                      className={`drh-choice-card drh-choice-card--disagreement${
                        disagreementPath === 'OVERRIDE' ? ' is-selected' : ''
                      }`}
                      onClick={() => {
                        setDisagreementPath('OVERRIDE');
                        setClotureError(null);
                      }}
                    >
                      <span className="drh-choice-card__head">
                        <strong>3. Arbitrage DRH</strong>
                      </span>
                      <span className="drh-choice-card__desc">
                        Décision seule DRH (`DRH_UNILATERAL_OVERRIDE`) avec motif obligatoire.
                      </span>
                    </button>
                  </div>

                  {disagreementPath === 'COMPLEMENT' ? (
                    <form className="drh-subform" onSubmit={handleDisagreementAction} noValidate>
                      <label className="drh-field-label" htmlFor="drh-complement-motif">
                        Précisions sur le complément d’évaluation attendu *
                      </label>
                      <textarea
                        id="drh-complement-motif"
                        className="drh-textarea"
                        rows={3}
                        value={arbitrageMotif}
                        placeholder="Ex. : Organiser une mise en situation complémentaire sur le critère Architecture avant arbitrage final."
                        onChange={(event) => {
                          setArbitrageMotif(event.target.value);
                        }}
                      />
                      {clotureError ? (
                        <p className="drh-form-error" role="alert">
                          {clotureError}
                        </p>
                      ) : null}
                      <button
                        type="submit"
                        className="btn btn--warning"
                        disabled={clotureMutation.isPending}
                      >
                        {clotureMutation.isPending
                          ? 'Envoi…'
                          : 'Demander un complément d’évaluation'}
                      </button>
                    </form>
                  ) : null}

                  {disagreementPath === 'OVERRIDE' ? (
                    <form className="drh-subform" onSubmit={handleDisagreementAction} noValidate>
                      <div className="drh-field">
                        <label className="drh-field-label" htmlFor="drh-override-outcome">
                          Issue de l’arbitrage unilatéral DRH
                        </label>
                        <select
                          id="drh-override-outcome"
                          className="drh-select"
                          value={overrideOutcome}
                          onChange={(event) => {
                            setOverrideOutcome(
                              event.target.value as 'CLOTURER_RETENUE' | 'CLOTURER_SANS_SUITE',
                            );
                          }}
                        >
                          <option value="CLOTURER_RETENUE">
                            Clôturer en retenant un ou des candidats
                          </option>
                          <option value="CLOTURER_SANS_SUITE">
                            Clôturer sans suite (aucun candidat retenu)
                          </option>
                        </select>
                      </div>

                      {overrideOutcome === 'CLOTURER_RETENUE' ? (
                        <fieldset className="drh-checkbox-fieldset">
                          <legend className="drh-field-label">
                            Candidat(s) retenu(s) par arbitrage DRH *
                          </legend>
                          {synthese.candidats.map((cand) => (
                            <label key={cand.candidature_id} className="drh-checkbox-row">
                              <input
                                type="checkbox"
                                checked={overrideCandidateIds.includes(cand.candidature_id)}
                                onChange={() => {
                                  toggleCandidate(
                                    overrideCandidateIds,
                                    setOverrideCandidateIds,
                                    cand.candidature_id,
                                  );
                                }}
                              />
                              <span>
                                {cand.candidat_nom} (score {formatScore(cand.moyenne_ponderee)})
                              </span>
                            </label>
                          ))}
                        </fieldset>
                      ) : null}

                      <div className="drh-field">
                        <label className="drh-field-label" htmlFor="drh-override-motif">
                          Motif d’arbitrage obligatoire (DRH_UNILATERAL_OVERRIDE) *
                        </label>
                        <textarea
                          id="drh-override-motif"
                          className="drh-textarea"
                          rows={3}
                          value={arbitrageMotif}
                          placeholder="Justifiez l’arbitrage DRH au regard des scores pondérés, des exigences du poste et du désaccord manager."
                          onChange={(event) => {
                            setArbitrageMotif(event.target.value);
                          }}
                        />
                      </div>

                      {clotureError ? (
                        <p className="drh-form-error" role="alert">
                          {clotureError}
                        </p>
                      ) : null}

                      {clotureMutation.isError ? (
                        <p className="drh-form-error" role="alert">
                          {clotureMutation.error instanceof ApiError
                            ? clotureMutation.error.detail
                            : 'Impossible d’enregistrer l’arbitrage DRH.'}
                        </p>
                      ) : null}

                      <button
                        type="submit"
                        className="btn btn--disagreement"
                        disabled={clotureMutation.isPending}
                      >
                        {clotureMutation.isPending
                          ? 'Arbitrage en cours…'
                          : 'Arbitrer & Clôturer (Décision seule DRH)'}
                      </button>
                    </form>
                  ) : null}
                </div>
              ) : null}

              {(!isDisagreement && governanceMode === 'CO_VALIDATE') ||
              (isDisagreement && disagreementPath === 'REVISION') ? (
                <form className="drh-decision-form" onSubmit={handleSubmitAvis} noValidate>
                  <div className="drh-section-heading">
                    <h4>
                      {hasExistingDrhOpinion
                        ? 'Réviser l’avis DRH (nouvelle entrée append-only)'
                        : 'Enregistrer l’avis DRH'}
                    </h4>
                    <p className="drh-muted">
                      {hasExistingDrhOpinion
                        ? 'Un motif obligatoire est requis pour toute révision d’avis.'
                        : 'Sélectionnez votre position sur la base de la synthèse comparative.'}
                    </p>
                  </div>

                  <div className="drh-field">
                    <label className="drh-field-label" htmlFor="drh-avis-type">
                      Position DRH
                    </label>
                    <select
                      id="drh-avis-type"
                      className="drh-select"
                      value={avisType}
                      onChange={(event) => {
                        setAvisType(event.target.value as OpinionType);
                        setAvisError(null);
                      }}
                    >
                      <option value="RETENIR">Retenir un ou plusieurs candidats</option>
                      <option value="NE_RETENIR_PERSONNE">Ne retenir personne</option>
                      <option value="COMPLEMENT_DEMANDE">
                        Demander un complément d’évaluation
                      </option>
                    </select>
                  </div>

                  {avisType === 'RETENIR' ? (
                    <fieldset className="drh-checkbox-fieldset">
                      <legend className="drh-field-label">Candidat(s) retenu(s) *</legend>
                      {synthese.candidats.map((cand) => (
                        <label key={cand.candidature_id} className="drh-checkbox-row">
                          <input
                            type="checkbox"
                            checked={selectedCandidateIds.includes(cand.candidature_id)}
                            onChange={() => {
                              toggleCandidate(
                                selectedCandidateIds,
                                setSelectedCandidateIds,
                                cand.candidature_id,
                              );
                            }}
                          />
                          <span>
                            {cand.candidat_nom} (pondérée {formatScore(cand.moyenne_ponderee)})
                          </span>
                        </label>
                      ))}
                    </fieldset>
                  ) : null}

                  <div className="drh-field">
                    <label className="drh-field-label" htmlFor="drh-avis-motif">
                      {hasExistingDrhOpinion || avisType !== 'RETENIR'
                        ? 'Motif obligatoire *'
                        : 'Commentaire (optionnel)'}
                    </label>
                    <textarea
                      id="drh-avis-motif"
                      className="drh-textarea"
                      rows={2}
                      value={avisMotif}
                      placeholder="Argumentez votre avis ou les raisons de votre révision."
                      onChange={(event) => {
                        setAvisMotif(event.target.value);
                      }}
                    />
                  </div>

                  {avisError ? (
                    <p className="drh-form-error" role="alert">
                      {avisError}
                    </p>
                  ) : null}

                  {avisMutation.isError ? (
                    <p className="drh-form-error" role="alert">
                      {avisMutation.error instanceof ApiError
                        ? avisMutation.error.detail
                        : 'Impossible d’enregistrer votre avis DRH.'}
                    </p>
                  ) : null}

                  <div className="drh-form-actions">
                    <button
                      type="submit"
                      className="btn btn--primary"
                      disabled={avisMutation.isPending}
                    >
                      {avisMutation.isPending
                        ? 'Enregistrement…'
                        : hasExistingDrhOpinion
                          ? 'Enregistrer la révision d’avis'
                          : 'Soumettre l’avis DRH'}
                    </button>
                  </div>
                </form>
              ) : null}
            </>
          )}

          {decision.opinions.length > 0 ? (
            <div className="drh-text-block">
              <h4>Historique immuable des avis ({decision.opinions.length})</h4>
              <ul className="drh-history-list">
                {decision.opinions.map((op) => (
                  <li key={op.id} className="drh-history-item">
                    <div className="drh-history-item__top">
                      <strong>
                        {op.role === 'drh' ? 'DRH' : 'Manager'} · Rév. #{op.revision_number}
                      </strong>
                      <span className="drh-muted">{formatDateTime(op.created_at)}</span>
                    </div>
                    <p>
                      {OPINION_TYPE_LABELS[op.avis]}
                      {op.candidature_ids.length > 0
                        ? ` — ${formatCandidateList(op.candidature_ids)}`
                        : ''}
                    </p>
                    {op.motif ? (
                      <p className="drh-history-item__motif">Motif : {op.motif}</p>
                    ) : null}
                  </li>
                ))}
              </ul>
            </div>
          ) : null}
        </>
      ) : null}

      <footer className="drh-detail-card__footer">
        <button
          type="button"
          className="btn btn--secondary btn--sm"
          onClick={() => {
            openPanel({
              id: `drh-audit-decision-${String(synthese.offre_id)}`,
              kind: 'drh-audit',
              title: 'Journal d’audit',
              subtitle: `Traçabilité décision offre #${String(synthese.offre_id)}`,
              payload: { offre_id: synthese.offre_id },
            });
          }}
        >
          <ShieldIcon size={14} />
          <span>Voir la timeline complète</span>
        </button>
      </footer>
    </section>
  );
}
