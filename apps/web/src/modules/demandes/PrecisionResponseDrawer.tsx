import { type SyntheticEvent, useState } from 'react';

import { ApiError } from '@/shared/api/http';
import { HelpCircleIcon } from '@/shared/ui/Icons';

import { useRespondPrecisions } from './api';
import { CriteriaOrderer } from './CriteriaOrderer';
import {
  type DemandeDetailRead,
  type EditableCriterion,
  type FicheVersionRead,
  type LieuRepartition,
  computeAutoWeights,
  computeWeightsTotal,
} from './schemas';

export interface PrecisionResponseDrawerProps {
  demande: DemandeDetailRead;
  latestVersion: FicheVersionRead;
  onSuccess?: (updated: DemandeDetailRead) => void;
}

function versionToEditableCriteria(version: FicheVersionRead): EditableCriterion[] {
  const sorted = [...version.criteres].sort((a, b) => a.rang - b.rang);
  return sorted.map((crit, idx) => ({
    clientId: `v${String(version.numero)}-c${String(crit.id)}-${String(idx)}`,
    libelle: crit.libelle,
    competence_id: crit.competence_id,
    categorie: crit.categorie,
    mode_verification: crit.mode_verification,
    description: crit.description,
    manualWeight: crit.poids,
  }));
}

export function PrecisionResponseDrawer({
  demande,
  latestVersion,
  onSuccess,
}: PrecisionResponseDrawerProps) {
  const openQuestions = demande.precisions.filter((item) => !item.reponse);
  const respondMutation = useRespondPrecisions();

  const [answers, setAnswers] = useState<Record<number, string>>(() =>
    Object.fromEntries(openQuestions.map((q) => [q.id, ''])),
  );
  const [showVersionAdjustments, setShowVersionAdjustments] = useState(false);
  const [justification, setJustification] = useState(latestVersion.justification);
  const [experienceMinMois, setExperienceMinMois] = useState(latestVersion.experience_min_mois);
  const [nbPostes, setNbPostes] = useState(latestVersion.nb_postes);
  const [lieux, setLieux] = useState<LieuRepartition[]>(() =>
    latestVersion.lieux_json.length > 0
      ? latestVersion.lieux_json.map((item) => ({ ...item }))
      : [{ wilaya: 'Alger', nb_postes: latestVersion.nb_postes }],
  );
  const [criteria, setCriteria] = useState<EditableCriterion[]>(() =>
    versionToEditableCriteria(latestVersion),
  );
  const [weightMode, setWeightMode] = useState<'auto' | 'manual'>('manual');
  const [formError, setFormError] = useState<string | null>(null);
  const [submittedVersionNumber, setSubmittedVersionNumber] = useState<number | null>(null);

  const nextVersionNumber = demande.version_courante + 1;
  const lieuxTotal = lieux.reduce((acc, item) => acc + item.nb_postes, 0);
  const indispensableCount = criteria.filter((c) => c.categorie === 'INDISPENSABLE').length;
  const effectiveWeights =
    weightMode === 'auto'
      ? computeAutoWeights(criteria.length)
      : criteria.map((item) => item.manualWeight);
  const weightsTotal = computeWeightsTotal(effectiveWeights);

  function handleAnswerChange(precisionId: number, value: string): void {
    setAnswers((prev) => ({ ...prev, [precisionId]: value }));
    setFormError(null);
  }

  function handleUpdateLieu(index: number, patch: Partial<LieuRepartition>): void {
    setLieux((prev) => prev.map((item, idx) => (idx === index ? { ...item, ...patch } : item)));
  }

  async function handleSubmit(event: SyntheticEvent<HTMLFormElement>): Promise<void> {
    event.preventDefault();
    setFormError(null);

    for (const q of openQuestions) {
      if ((answers[q.id] ?? '').trim().length < 3) {
        setFormError('Répondez à chaque question de la DRH (au moins 3 caractères par réponse).');
        return;
      }
    }

    if (justification.trim().length < 30) {
      setFormError('La justification de la fiche doit contenir au moins 30 caractères.');
      return;
    }

    if (lieuxTotal !== nbPostes) {
      setFormError(
        `La répartition par lieu (${String(lieuxTotal)}) doit correspondre au total de ${String(nbPostes)} poste(s).`,
      );
      return;
    }

    if (indispensableCount < 1) {
      setFormError('Au moins un critère doit rester classé INDISPENSABLE.');
      return;
    }

    if (weightMode === 'manual' && Math.round(weightsTotal * 100) !== 10000) {
      setFormError('La somme des poids manuels doit valoir exactement 100 %.');
      return;
    }

    try {
      const updated = await respondMutation.mutateAsync({
        demandeId: demande.id,
        payload: {
          reponses: openQuestions.map((q) => ({
            precision_id: q.id,
            reponse: (answers[q.id] ?? '').trim(),
          })),
          nouvelle_version: {
            cause: latestVersion.cause,
            poste_remplace: latestVersion.poste_remplace,
            justification: justification.trim(),
            intitule: latestVersion.intitule,
            missions: latestVersion.missions,
            responsabilites: latestVersion.responsabilites,
            nb_postes: nbPostes,
            lieux: lieux.map((item) => ({
              wilaya: item.wilaya.trim(),
              nb_postes: item.nb_postes,
            })),
            experience_min_mois: experienceMinMois,
            langues: latestVersion.langues_json,
            date_souhaitee: latestVersion.date_souhaitee,
            type_contrat: latestVersion.type_contrat,
            criteres: criteria.map((crit, idx) => ({
              libelle: crit.libelle.trim(),
              competence_id: crit.competence_id,
              categorie: crit.categorie,
              rang: idx + 1,
              ...(weightMode === 'manual' ? { poids: crit.manualWeight } : {}),
              mode_verification: crit.mode_verification,
              description: crit.description,
            })),
          },
        },
      });
      setSubmittedVersionNumber(updated.version_courante);
      onSuccess?.(updated);
    } catch (err: unknown) {
      if (err instanceof ApiError) {
        setFormError(err.message);
      } else {
        setFormError('Impossible de transmettre vos précisions pour le moment.');
      }
    }
  }

  return (
    <section
      className="precision-drawer"
      data-testid="precision-response-drawer"
      aria-label="Précisions demandées par la DRH"
    >
      <div className="precision-banner" role="region" aria-label="Information importante DRH">
        <span className="precision-banner__icon" aria-hidden="true">
          <HelpCircleIcon size={18} />
        </span>
        <div>
          <p className="precision-banner__title">
            Précisions demandées par la DRH (votre demande n’est pas refusée)
          </p>
          <p className="precision-banner__desc">
            Répondez aux questions ci-dessous pour créer et soumettre la version{' '}
            <strong>v{nextVersionNumber}</strong>. La version{' '}
            <strong>v{demande.version_courante}</strong> reste consultable et intacte.
          </p>
        </div>
      </div>

      {submittedVersionNumber !== null ? (
        <div className="demande-alert demande-alert--success" role="status">
          Version v{submittedVersionNumber} transmise à la DRH. La version précédente reste
          consultable.
        </div>
      ) : (
        <form
          className="precision-form"
          onSubmit={(event) => {
            void handleSubmit(event);
          }}
          noValidate
        >
          {openQuestions.length > 0 ? (
            <div className="precision-form__questions">
              {openQuestions.map((item, idx) => (
                <label key={item.id} className="precision-question">
                  <span className="precision-question__header">
                    <strong>
                      {idx + 1}. {item.question}
                    </strong>
                    {item.champ_vise ? (
                      <span className="precision-question__field-tag">
                        Champ visé : {item.champ_vise}
                      </span>
                    ) : null}
                  </span>
                  <textarea
                    className="form-textarea"
                    rows={3}
                    placeholder="Votre réponse précise à destination de la DRH…"
                    value={answers[item.id] ?? ''}
                    onChange={(event) => {
                      handleAnswerChange(item.id, event.target.value);
                    }}
                    disabled={respondMutation.isPending}
                  />
                </label>
              ))}
            </div>
          ) : (
            <p className="precision-form__empty-hint">
              Ajustez la fiche ci-dessous puis renvoyez la version v{nextVersionNumber} à la DRH.
            </p>
          )}

          <div className="precision-form__adjust-toggle">
            <button
              type="button"
              className="btn-secondary btn-secondary--sm"
              aria-expanded={showVersionAdjustments}
              onClick={() => {
                setShowVersionAdjustments((prev) => !prev);
              }}
            >
              {showVersionAdjustments
                ? 'Masquer les ajustements de la fiche v' + String(nextVersionNumber)
                : 'Ajuster la fiche & les critères pour v' + String(nextVersionNumber)}
            </button>
          </div>

          {showVersionAdjustments ? (
            <div className="precision-form__adjustments">
              <label className="form-field">
                <span className="form-label">Justification du besoin (≥ 30 caractères)</span>
                <textarea
                  className="form-textarea"
                  rows={3}
                  value={justification}
                  onChange={(event) => {
                    setJustification(event.target.value);
                  }}
                  disabled={respondMutation.isPending}
                />
              </label>

              <div className="form-grid-2">
                <label className="form-field">
                  <span className="form-label">Nombre total de postes</span>
                  <input
                    type="number"
                    className="form-input"
                    min={1}
                    max={500}
                    value={nbPostes}
                    onChange={(event) => {
                      setNbPostes(Math.max(1, Number(event.target.value) || 1));
                    }}
                    disabled={respondMutation.isPending}
                  />
                </label>

                <label className="form-field">
                  <span className="form-label">Expérience minimale (mois)</span>
                  <input
                    type="number"
                    className="form-input"
                    min={0}
                    max={600}
                    value={experienceMinMois}
                    onChange={(event) => {
                      setExperienceMinMois(Math.max(0, Number(event.target.value) || 0));
                    }}
                    disabled={respondMutation.isPending}
                  />
                </label>
              </div>

              <div className="form-field">
                <span className="form-label">
                  Répartition par lieu ({lieuxTotal} / {nbPostes} postes)
                </span>
                <div className="lieux-list">
                  {lieux.map((lieu, idx) => (
                    <div key={`${lieu.wilaya}-${String(idx)}`} className="lieux-list__row">
                      <input
                        type="text"
                        className="form-input"
                        aria-label={`Wilaya ou lieu ${String(idx + 1)}`}
                        value={lieu.wilaya}
                        onChange={(event) => {
                          handleUpdateLieu(idx, { wilaya: event.target.value });
                        }}
                        disabled={respondMutation.isPending}
                      />
                      <input
                        type="number"
                        className="form-input lieux-list__count"
                        aria-label={`Nombre de postes pour lieu ${String(idx + 1)}`}
                        min={1}
                        max={500}
                        value={lieu.nb_postes}
                        onChange={(event) => {
                          handleUpdateLieu(idx, {
                            nb_postes: Math.max(1, Number(event.target.value) || 1),
                          });
                        }}
                        disabled={respondMutation.isPending}
                      />
                    </div>
                  ))}
                </div>
              </div>

              <CriteriaOrderer
                criteria={criteria}
                weightMode={weightMode}
                onChangeCriteria={setCriteria}
                onChangeWeightMode={setWeightMode}
                disabled={respondMutation.isPending}
              />
            </div>
          ) : null}

          {formError ? (
            <div className="demande-alert demande-alert--danger" role="alert">
              {formError}
            </div>
          ) : null}

          <div className="precision-form__actions">
            <button type="submit" className="btn-primary" disabled={respondMutation.isPending}>
              {respondMutation.isPending
                ? 'Envoi en cours…'
                : `Renvoyer la version v${String(nextVersionNumber)} à la DRH`}
            </button>
          </div>
        </form>
      )}
    </section>
  );
}
