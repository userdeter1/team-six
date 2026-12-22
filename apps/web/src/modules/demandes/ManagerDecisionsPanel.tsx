import { type SyntheticEvent, useState } from 'react';

import { ApiError } from '@/shared/api/http';
import { AlertTriangleIcon, CheckSquareIcon } from '@/shared/ui/Icons';
import { EmptyState, ErrorState, LoadingState } from '@/shared/ui/StateViews';
import { StatusBadge } from '@/shared/ui/StatusBadge';

import {
  type ManagerAvisEnvelope,
  useManagerAvis,
  useManagerOffres,
  useOffreDecision,
  useOffreSynthese,
  useRespondManagerAvis,
  useSubmitDecisionOpinion,
} from './api';
import {
  AVIS_MANAGER_LABELS,
  OPINION_TYPE_LABELS,
  type OpinionType,
  type ValeurAvisManager,
} from './schemas';

export interface ManagerDecisionsPanelProps {
  initialPayload?: Readonly<Record<string, unknown>>;
}

const AVIS_CHOICES: readonly ValeurAvisManager[] = ['favorable', 'reserve', 'defavorable'];
const OPINION_CHOICES: readonly OpinionType[] = [
  'RETENIR',
  'NE_RETENIR_PERSONNE',
  'COMPLEMENT_DEMANDE',
];

function readOptionalInt(
  payload: Readonly<Record<string, unknown>> | undefined,
  ...keys: string[]
): number | undefined {
  for (const key of keys) {
    const raw = payload?.[key];
    if (typeof raw === 'number' && Number.isInteger(raw) && raw > 0) {
      return raw;
    }
  }
  return undefined;
}

function readInitialTab(payload?: Readonly<Record<string, unknown>>): 'avis' | 'decisions' {
  if (payload?.tab === 'avis' || payload?.candidatureId || payload?.candidature_id) {
    return 'avis';
  }
  return 'decisions';
}

function AvisManagerCard({ item }: { item: ManagerAvisEnvelope }) {
  const respondMutation = useRespondManagerAvis();
  const [selectedAvis, setSelectedAvis] = useState<ValeurAvisManager | null>(
    item.avis.avis ?? null,
  );
  const [commentaire, setCommentaire] = useState(item.avis.commentaire ?? '');
  const [error, setError] = useState<string | null>(null);
  const [sentResult, setSentResult] = useState<ValeurAvisManager | null>(
    item.avis.repondu_le ? (item.avis.avis ?? null) : null,
  );

  const candidatLabel = `${item.candidature.candidat.prenom} ${item.candidature.candidat.nom}`;
  const scoreDisplay =
    item.candidature.score_total !== null && item.candidature.score_total !== undefined
      ? Math.round(item.candidature.score_total)
      : null;

  async function handleSubmit(event: SyntheticEvent<HTMLFormElement>): Promise<void> {
    event.preventDefault();
    if (!selectedAvis) return;
    setError(null);
    try {
      await respondMutation.mutateAsync({
        candidatureId: item.candidature.id,
        avisId: item.avis.id,
        avis: selectedAvis,
        commentaire: commentaire.trim().length > 0 ? commentaire.trim() : null,
      });
      setSentResult(selectedAvis);
    } catch (err: unknown) {
      setError(err instanceof ApiError ? err.message : 'Impossible d’enregistrer votre avis.');
    }
  }

  return (
    <section className="avis-card" aria-label={`Avis demandé sur ${candidatLabel}`}>
      <div className="avis-card__header">
        <div>
          <strong className="avis-card__name">{candidatLabel}</strong>
          <p className="avis-card__meta">
            {item.offreTitle} · Canal {item.candidature.canal_source}
          </p>
        </div>
        {scoreDisplay !== null ? (
          <div className="avis-card__score">
            <strong>{scoreDisplay}</strong>
            <span>/ 100</span>
          </div>
        ) : null}
      </div>

      <div className="avis-card__question">
        <span className="avis-card__question-label">Question de la recruteuse :</span>
        <p>{item.avis.question}</p>
      </div>

      {sentResult ? (
        <div className="demande-alert demande-alert--success" role="status">
          Avis « {AVIS_MANAGER_LABELS[sentResult]} » enregistré et transmis dans le dossier.
          {commentaire.trim() ? ` — « ${commentaire.trim()} »` : ''}
        </div>
      ) : (
        <form
          className="avis-card__form"
          onSubmit={(event) => {
            void handleSubmit(event);
          }}
        >
          <div className="choice-pills" role="group" aria-label={`Votre avis sur ${candidatLabel}`}>
            {AVIS_CHOICES.map((choice) => {
              const active = selectedAvis === choice;
              return (
                <button
                  key={choice}
                  type="button"
                  className={`choice-pill${active ? ' choice-pill--active' : ''}`}
                  aria-pressed={active}
                  onClick={() => {
                    setSelectedAvis(choice);
                  }}
                  disabled={respondMutation.isPending}
                >
                  {AVIS_MANAGER_LABELS[choice]}
                </button>
              );
            })}
          </div>

          <div className="avis-card__input-row">
            <input
              type="text"
              className="form-input"
              aria-label={`Commentaire sur ${candidatLabel}`}
              placeholder="Commentaire optionnel (précision métier, point d’attention…)"
              value={commentaire}
              onChange={(event) => {
                setCommentaire(event.target.value);
              }}
              disabled={respondMutation.isPending}
            />
            <button
              type="submit"
              className="btn-primary btn-primary--sm"
              disabled={!selectedAvis || respondMutation.isPending}
            >
              {respondMutation.isPending ? 'Envoi…' : 'Envoyer l’avis'}
            </button>
          </div>

          {error ? (
            <div className="demande-alert demande-alert--danger" role="alert">
              {error}
            </div>
          ) : null}
        </form>
      )}
    </section>
  );
}

function FinalDecisionWorkspace({ offreId }: { offreId: number }) {
  const syntheseQuery = useOffreSynthese(offreId);
  const decisionQuery = useOffreDecision(offreId);
  const submitOpinionMutation = useSubmitDecisionOpinion();

  const [selectedOpinion, setSelectedOpinion] = useState<OpinionType>('RETENIR');
  const [selectedCandidateIds, setSelectedCandidateIds] = useState<number[] | null>(null);
  const [motif, setMotif] = useState('');
  const [formError, setFormError] = useState<string | null>(null);
  const [successMsg, setSuccessMsg] = useState<string | null>(null);

  if (decisionQuery.isPending || syntheseQuery.isPending) {
    return <LoadingState label="Chargement de la synthèse et de la décision finale…" />;
  }

  if (decisionQuery.isError) {
    return (
      <EmptyState
        icon={<CheckSquareIcon size={20} />}
        title="Décision finale non encore ouverte"
        description={
          decisionQuery.error instanceof ApiError
            ? decisionQuery.error.message
            : 'La synthèse comparative doit d’abord être transmise par le recruteur.'
        }
      />
    );
  }

  const decision = decisionQuery.data;
  const synthese = syntheseQuery.data;
  const isClosed =
    decision.statut === 'CLOTUREE_RETENUE' || decision.statut === 'CLOTUREE_SANS_SUITE';

  const managerOpinions = decision.opinions.filter((item) => item.role === 'manager');
  const drhOpinions = decision.opinions.filter((item) => item.role === 'drh');
  const latestDrhOpinion =
    drhOpinions.length > 0
      ? drhOpinions.reduce((acc, item) => (item.revision_number > acc.revision_number ? item : acc))
      : null;
  const isDisagreement = decision.statut === 'DESACCORD_A_ARBITRER';
  const isRevision = managerOpinions.length > 0;
  const motifRequired = isRevision || selectedOpinion !== 'RETENIR';

  function handleAlignWithDrh(): void {
    if (!latestDrhOpinion) return;
    setSelectedOpinion(latestDrhOpinion.avis);
    setSelectedCandidateIds([...latestDrhOpinion.candidature_ids]);
    setMotif(
      'Après concertation avec la DRH, je révise mon avis pour converger vers une double validation.',
    );
    setFormError(null);
  }

  const defaultCandidateIds =
    synthese && synthese.candidats.length > 0
      ? synthese.candidats.slice(0, Math.max(1, synthese.nb_postes)).map((c) => c.candidature_id)
      : [];
  const activeCandidateIds = selectedCandidateIds ?? defaultCandidateIds;

  function toggleCandidate(candidatureId: number): void {
    const current = new Set(activeCandidateIds);
    if (current.has(candidatureId)) {
      current.delete(candidatureId);
    } else {
      current.add(candidatureId);
    }
    setSelectedCandidateIds([...current]);
  }

  async function handleSubmitOpinion(event: SyntheticEvent<HTMLFormElement>): Promise<void> {
    event.preventDefault();
    setFormError(null);
    setSuccessMsg(null);

    if (selectedOpinion === 'RETENIR' && activeCandidateIds.length === 0) {
      setFormError('Sélectionnez au moins un candidat à retenir.');
      return;
    }

    if (motifRequired && motif.trim().length < 5) {
      setFormError(
        isRevision
          ? 'Un motif explicite (≥ 5 caractères) est obligatoire pour réviser votre avis.'
          : 'Un motif explicite (≥ 5 caractères) est obligatoire en cas de désapprobation ou demande de complément.',
      );
      return;
    }

    try {
      const updated = await submitOpinionMutation.mutateAsync({
        offreId,
        avis: selectedOpinion,
        candidature_ids: selectedOpinion === 'RETENIR' ? activeCandidateIds : [],
        motif: motif.trim().length > 0 ? motif.trim() : null,
      });
      setMotif('');
      setSuccessMsg(
        updated.aligned
          ? 'Avis enregistré : votre décision est alignée avec la DRH (double validation prête).'
          : updated.statut === 'DESACCORD_A_ARBITRER'
            ? 'Avis enregistré : un désaccord DRH / Manager est signalé et tracé pour arbitrage.'
            : 'Votre avis sur la décision finale a été enregistré.',
      );
    } catch (err: unknown) {
      setFormError(
        err instanceof ApiError ? err.message : 'Impossible d’enregistrer votre avis de décision.',
      );
    }
  }

  return (
    <div className="decision-workspace">
      <div className="decision-workspace__header">
        <div>
          <h4 className="decision-workspace__title">
            {synthese?.offre_titre ?? `Offre #${String(offreId)}`}
          </h4>
          <p className="form-hint">
            La clôture par double validation exige votre accord et celui de la DRH.
          </p>
        </div>
        <StatusBadge status={decision.statut} />
      </div>

      {synthese?.version_mismatch_detected ? (
        <div className="demande-alert demande-alert--warning" role="alert">
          <AlertTriangleIcon size={16} />
          <span>
            Divergence de version détectée : les grilles évaluées portent sur plusieurs versions (
            {synthese.versions_comparees.map((v) => `v${String(v)}`).join(', ')}).
          </span>
        </div>
      ) : null}

      {synthese && synthese.candidats.length > 0 ? (
        <div className="decision-table-wrap">
          <table className="doxa-table">
            <thead>
              <tr>
                <th scope="col">Candidat</th>
                <th scope="col" className="doxa-table__num">
                  Évals
                </th>
                <th scope="col" className="doxa-table__num">
                  Score pondéré
                </th>
              </tr>
            </thead>
            <tbody>
              {synthese.candidats.map((cand) => (
                <tr key={cand.candidature_id}>
                  <td>
                    <strong>{cand.candidat_nom}</strong>
                  </td>
                  <td className="doxa-table__num">{cand.nb_evaluations}</td>
                  <td className="doxa-table__num">
                    <strong>
                      {cand.moyenne_ponderee !== null
                        ? `${cand.moyenne_ponderee.toFixed(2).replace('.', ',')} / 5`
                        : '—'}
                    </strong>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : null}

      {isDisagreement && !isClosed ? (
        <div className="demande-alert demande-alert--warning" role="alert">
          <AlertTriangleIcon size={16} />
          <div style={{ display: 'flex', flexDirection: 'column', gap: '0.45rem' }}>
            <span>
              <strong>Désaccord avec la DRH :</strong> après échange hors plateforme, l’un de vous
              deux (Manager ou DRH) doit réviser son avis pour converger en double validation.
            </span>
            {latestDrhOpinion ? (
              <div
                style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', flexWrap: 'wrap' }}
              >
                <span style={{ fontSize: '0.84rem' }}>
                  Position actuelle DRH :{' '}
                  <strong>{OPINION_TYPE_LABELS[latestDrhOpinion.avis]}</strong>
                  {latestDrhOpinion.candidature_ids.length > 0 && synthese
                    ? ` (${latestDrhOpinion.candidature_ids
                        .map(
                          (cid) =>
                            synthese.candidats.find((c) => c.candidature_id === cid)
                              ?.candidat_nom ?? `#${String(cid)}`,
                        )
                        .join(', ')})`
                    : ''}
                </span>
                <button
                  type="button"
                  className="btn btn--secondary btn--sm"
                  onClick={handleAlignWithDrh}
                >
                  M’aligner sur l’avis de la DRH
                </button>
              </div>
            ) : null}
          </div>
        </div>
      ) : null}

      {decision.opinions.length > 0 ? (
        <section className="opinion-history" aria-label="Historique des avis de décision">
          <h5>Historique des avis (append-only)</h5>
          <ul className="opinion-history__list">
            {decision.opinions.map((op) => (
              <li key={op.id} className="opinion-history__item">
                <span className="opinion-history__role">
                  {op.role === 'drh' ? 'DRH' : 'Manager'} · rév. {op.revision_number}
                </span>
                <strong>{OPINION_TYPE_LABELS[op.avis]}</strong>
                {op.motif ? <p className="opinion-history__motif">Motif : {op.motif}</p> : null}
              </li>
            ))}
          </ul>
        </section>
      ) : null}

      {successMsg ? (
        <div className="demande-alert demande-alert--success" role="status">
          {successMsg}
        </div>
      ) : null}

      {isClosed ? (
        <div className="demande-alert demande-alert--info" role="status">
          Cette décision est clôturée ({decision.decision_mode ?? decision.statut}).
        </div>
      ) : (
        <form
          className="decision-form"
          onSubmit={(event) => {
            void handleSubmitOpinion(event);
          }}
          noValidate
        >
          <fieldset className="form-fieldset">
            <legend className="form-label">
              {isRevision
                ? 'Réviser mon avis (nouvelle révision tracée)'
                : 'Votre avis sur la décision finale'}
            </legend>
            <div className="choice-pills" role="group" aria-label="Avis sur la décision finale">
              {OPINION_CHOICES.map((choice) => {
                const active = selectedOpinion === choice;
                return (
                  <button
                    key={choice}
                    type="button"
                    className={`choice-pill${active ? ' choice-pill--active' : ''}`}
                    aria-pressed={active}
                    onClick={() => {
                      setSelectedOpinion(choice);
                      setFormError(null);
                    }}
                    disabled={submitOpinionMutation.isPending}
                  >
                    {OPINION_TYPE_LABELS[choice]}
                  </button>
                );
              })}
            </div>
          </fieldset>

          {selectedOpinion === 'RETENIR' && synthese && synthese.candidats.length > 0 ? (
            <fieldset className="form-fieldset">
              <legend className="form-label">Candidat(s) proposé(s) à retenir</legend>
              <div className="candidate-check-list">
                {synthese.candidats.map((cand) => {
                  const checked = activeCandidateIds.includes(cand.candidature_id);
                  return (
                    <label key={cand.candidature_id} className="candidate-check-item">
                      <input
                        type="checkbox"
                        checked={checked}
                        onChange={() => {
                          toggleCandidate(cand.candidature_id);
                        }}
                        disabled={submitOpinionMutation.isPending}
                      />
                      <span>{cand.candidat_nom}</span>
                    </label>
                  );
                })}
              </div>
            </fieldset>
          ) : null}

          <label className="form-field">
            <span className="form-label">
              Motif {motifRequired ? '(obligatoire)' : '(optionnel)'}
            </span>
            <textarea
              className="form-textarea"
              rows={3}
              placeholder={
                motifRequired
                  ? 'Précisez les raisons de votre désapprobation, demande de complément ou révision…'
                  : 'Commentaire éventuel à destination de la DRH…'
              }
              value={motif}
              onChange={(event) => {
                setMotif(event.target.value);
                setFormError(null);
              }}
              disabled={submitOpinionMutation.isPending}
            />
          </label>

          {formError ? (
            <div className="demande-alert demande-alert--danger" role="alert">
              {formError}
            </div>
          ) : null}

          <div className="decision-form__actions">
            <button
              type="submit"
              className="btn-primary"
              disabled={submitOpinionMutation.isPending}
            >
              {submitOpinionMutation.isPending
                ? 'Enregistrement…'
                : isRevision
                  ? 'Soumettre la révision de mon avis'
                  : 'Envoyer mon avis'}
            </button>
          </div>
        </form>
      )}
    </div>
  );
}

export function ManagerDecisionsPanel({ initialPayload }: ManagerDecisionsPanelProps) {
  const [activeTab, setActiveTab] = useState<'avis' | 'decisions'>(() =>
    readInitialTab(initialPayload),
  );
  const initialOffreId = readOptionalInt(initialPayload, 'offreId', 'offre_id');
  const focusedCandidatureId = readOptionalInt(initialPayload, 'candidatureId', 'candidature_id');
  const [selectedOffreId, setSelectedOffreId] = useState<number | null>(initialOffreId ?? null);

  const offresQuery = useManagerOffres();
  const offres = offresQuery.data?.items ?? [];

  const decisionCandidates = offres.filter((offre) =>
    [
      'EN_DECISION_FINALE',
      'DESACCORD_A_ARBITRER',
      'EN_SYNTHESE',
      'CLOTUREE_RETENUE',
      'CLOTUREE_SANS_SUITE',
    ].includes(offre.statut),
  );
  const selectableOffres = decisionCandidates.length > 0 ? decisionCandidates : offres;
  const resolvedOffreId = selectedOffreId ?? selectableOffres[0]?.id ?? null;

  const avisQuery = useManagerAvis(offres, focusedCandidatureId);
  const pendingAvisCount = (avisQuery.data ?? []).filter((item) => !item.avis.repondu_le).length;

  return (
    <div className="decisions-panel">
      <div
        className="segmented-control segmented-control--full"
        role="tablist"
        aria-label="Sections décisions manager"
      >
        <button
          type="button"
          role="tab"
          aria-selected={activeTab === 'decisions'}
          className={`segmented-control__btn${activeTab === 'decisions' ? ' segmented-control__btn--active' : ''}`}
          onClick={() => {
            setActiveTab('decisions');
          }}
        >
          Co-validation finale
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={activeTab === 'avis'}
          className={`segmented-control__btn${activeTab === 'avis' ? ' segmented-control__btn--active' : ''}`}
          onClick={() => {
            setActiveTab('avis');
          }}
        >
          Avis présélection{pendingAvisCount > 0 ? ` (${String(pendingAvisCount)})` : ''}
        </button>
      </div>

      {offresQuery.isPending ? (
        <LoadingState label="Chargement de vos recrutements…" />
      ) : offresQuery.isError ? (
        <ErrorState
          title="Impossible de charger vos offres"
          message={offresQuery.error.message}
          onRetry={() => {
            void offresQuery.refetch();
          }}
        />
      ) : activeTab === 'avis' ? (
        avisQuery.isPending ? (
          <LoadingState label="Recherche des avis demandés par le recruteur…" />
        ) : (avisQuery.data ?? []).length === 0 ? (
          <EmptyState
            icon={<CheckSquareIcon size={20} />}
            title="Aucun avis demandé pour le moment"
            description="Lorsque la recruteuse sollicitera votre avis sur un candidat en présélection, sa demande apparaîtra ici."
          />
        ) : (
          <div className="avis-cards-stack">
            {(avisQuery.data ?? []).map((item) => (
              <AvisManagerCard
                key={`${String(item.candidature.id)}-${String(item.avis.id)}`}
                item={item}
              />
            ))}
          </div>
        )
      ) : resolvedOffreId === null ? (
        <EmptyState
          icon={<CheckSquareIcon size={20} />}
          title="Aucune décision finale en attente"
          description="Dès qu’une synthèse d’entretiens sera transmise pour l’une de vos demandes, vous pourrez co-valider ici."
        />
      ) : (
        <div className="decision-tab-body">
          {selectableOffres.length > 1 ? (
            <label className="form-field">
              <span className="form-label">Recrutement concerné</span>
              <select
                className="form-select"
                aria-label="Recrutement concerné"
                value={resolvedOffreId}
                onChange={(event) => {
                  setSelectedOffreId(Number(event.target.value));
                }}
              >
                {selectableOffres.map((offre) => (
                  <option key={offre.id} value={offre.id}>
                    #{offre.id} — {offre.intitule_courant} ({offre.statut_libelle})
                  </option>
                ))}
              </select>
            </label>
          ) : null}

          <FinalDecisionWorkspace key={resolvedOffreId} offreId={resolvedOffreId} />
        </div>
      )}
    </div>
  );
}
