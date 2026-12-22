import { type SyntheticEvent, useMemo, useState } from 'react';

import { ApiError } from '@/shared/api/http';
import { openPanel } from '@/shared/panelStore';
import {
  AlertTriangleIcon,
  CheckCircleIcon,
  FileTextIcon,
  HelpCircleIcon,
  PlusIcon,
  ShieldIcon,
  XCircleIcon,
} from '@/shared/ui/Icons';
import { EmptyState, ErrorState, LoadingState } from '@/shared/ui/StateViews';
import { StatusBadge } from '@/shared/ui/StatusBadge';

import {
  useDepartmentsQuery,
  useDrhDemandeDetailQuery,
  useDrhDemandesQuery,
  useExaminerDemandeMutation,
} from './drhApi';
import {
  DEMANDE_CAUSE_LABELS,
  type DemandeDetailRead,
  type DemandeStatus,
  type ExamenDecision,
  MODE_VERIFICATION_LABELS,
  PRECISION_CHAMP_OPTIONS,
  examinerDemandePayloadSchema,
} from './drhSchemas';

interface QuestionDraft {
  uid: string;
  question: string;
  champ_vise: string;
}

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

function formatExperience(months: number): string {
  if (months <= 0) return 'Aucune exigée';
  if (months < 12) return `${String(months)} mois`;
  const years = Math.floor(months / 12);
  const rem = months % 12;
  if (rem === 0) return `${String(years)} an${years > 1 ? 's' : ''}`;
  return `${String(years)} an${years > 1 ? 's' : ''} et ${String(rem)} mois`;
}

function createQuestionDraft(index: number): QuestionDraft {
  return { uid: `q-${String(Date.now())}-${String(index)}`, question: '', champ_vise: '' };
}

interface DrhExamDecisionFormProps {
  detail: DemandeDetailRead;
  onSuccessMessage: (msg: string) => void;
}

function DrhExamDecisionForm({ detail, onSuccessMessage }: DrhExamDecisionFormProps) {
  const [decision, setDecision] = useState<ExamenDecision>('VALIDER');
  const [motif, setMotif] = useState('');
  const [questions, setQuestions] = useState<QuestionDraft[]>([createQuestionDraft(0)]);
  const [validationError, setValidationError] = useState<string | null>(null);

  const mutation = useExaminerDemandeMutation(detail.id);

  function handleAddQuestion() {
    setQuestions((prev) => [...prev, createQuestionDraft(prev.length)]);
  }

  function handleRemoveQuestion(uid: string) {
    setQuestions((prev) => prev.filter((item) => item.uid !== uid));
  }

  function handleQuestionChange(uid: string, field: 'question' | 'champ_vise', value: string) {
    setQuestions((prev) =>
      prev.map((item) => (item.uid === uid ? { ...item, [field]: value } : item)),
    );
  }

  function handleSubmit(event: SyntheticEvent<HTMLFormElement>) {
    event.preventDefault();
    setValidationError(null);

    const cleanedQuestions =
      decision === 'PRECISION_DEMANDEE'
        ? questions
            .filter((item) => item.question.trim().length > 0)
            .map((item) => ({
              question: item.question.trim(),
              champ_vise: item.champ_vise.trim() || null,
            }))
        : [];

    const parsed = examinerDemandePayloadSchema.safeParse({
      decision,
      motif: motif.trim() || null,
      questions: cleanedQuestions,
    });

    if (!parsed.success) {
      setValidationError(parsed.error.issues[0]?.message ?? 'Veuillez vérifier les champs saisis.');
      return;
    }

    mutation.mutate(parsed.data, {
      onSuccess: (updated) => {
        setMotif('');
        setQuestions([createQuestionDraft(0)]);
        if (updated.statut === 'OFFRE_EN_PREPARATION') {
          onSuccessMessage(
            `Demande #${String(updated.id)} validée : la fiche v${String(updated.version_courante)} est figée et transmise en préparation d’offre.`,
          );
        } else if (updated.statut === 'PRECISION_DEMANDEE') {
          onSuccessMessage(
            `Demande #${String(updated.id)} passée en « À préciser » (ce n’est pas un refus). Vos questions ont été transmises au manager.`,
          );
        } else {
          onSuccessMessage(`Demande #${String(updated.id)} refusée avec motif tracé dans l’audit.`);
        }
      },
    });
  }

  return (
    <form className="drh-decision-form" onSubmit={handleSubmit} noValidate>
      <div className="drh-section-heading">
        <h4>Décision DRH sur la fiche v{detail.version_courante}</h4>
        <p className="drh-muted">
          Choisissez une issue explicite. Toute décision est enregistrée dans le journal d’audit.
        </p>
      </div>

      <div className="drh-choice-grid" role="radiogroup" aria-label="Issue de l’examen DRH">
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
            <strong>Oui, valider</strong>
          </span>
          <span className="drh-choice-card__desc">
            Fige la fiche v{detail.version_courante} et passe en préparation d’offre.
          </span>
        </button>

        <button
          type="button"
          role="radio"
          aria-checked={decision === 'PRECISION_DEMANDEE'}
          className={`drh-choice-card drh-choice-card--warning${decision === 'PRECISION_DEMANDEE' ? ' is-selected' : ''}`}
          onClick={() => {
            setDecision('PRECISION_DEMANDEE');
            setValidationError(null);
          }}
        >
          <span className="drh-choice-card__head">
            <HelpCircleIcon size={15} />
            <strong>Demander des précisions</strong>
          </span>
          <span className="drh-choice-card__desc">
            Statut ambre « À préciser » — ce n’est pas un refus.
          </span>
        </button>

        <button
          type="button"
          role="radio"
          aria-checked={decision === 'REFUSER'}
          className={`drh-choice-card drh-choice-card--danger${decision === 'REFUSER' ? ' is-selected' : ''}`}
          onClick={() => {
            setDecision('REFUSER');
            setValidationError(null);
          }}
        >
          <span className="drh-choice-card__head">
            <XCircleIcon size={15} />
            <strong>Non, refuser</strong>
          </span>
          <span className="drh-choice-card__desc">Refus définitif avec motif obligatoire.</span>
        </button>
      </div>

      {decision === 'PRECISION_DEMANDEE' ? (
        <div className="drh-callout drh-callout--warning">
          <div className="drh-callout__head">
            <HelpCircleIcon size={15} />
            <strong>Le dossier passe en « À préciser ». Ce n’est pas un refus.</strong>
          </div>
          <p className="drh-callout__text">
            Formulez au moins une question ciblée : le manager pourra y répondre et soumettre une
            version révisée (v{detail.version_courante + 1}).
          </p>

          <div className="drh-questions-list">
            {questions.map((item, idx) => (
              <div key={item.uid} className="drh-question-row">
                <div className="drh-question-row__top">
                  <label className="drh-field-label" htmlFor={`drh-q-text-${item.uid}`}>
                    Question ciblée #{idx + 1} *
                  </label>
                  {questions.length > 1 ? (
                    <button
                      type="button"
                      className="btn-link btn-link--danger"
                      onClick={() => {
                        handleRemoveQuestion(item.uid);
                      }}
                    >
                      Retirer
                    </button>
                  ) : null}
                </div>
                <textarea
                  id={`drh-q-text-${item.uid}`}
                  className="drh-textarea"
                  rows={2}
                  value={item.question}
                  placeholder="Ex. : Pouvez-vous préciser la répartition budgétaire ou la pondération du critère SQL ?"
                  onChange={(event) => {
                    handleQuestionChange(item.uid, 'question', event.target.value);
                  }}
                />
                <label
                  className="drh-field-label drh-field-label--sub"
                  htmlFor={`drh-q-field-${item.uid}`}
                >
                  Champ concerné (optionnel)
                </label>
                <select
                  id={`drh-q-field-${item.uid}`}
                  className="drh-select"
                  value={item.champ_vise}
                  onChange={(event) => {
                    handleQuestionChange(item.uid, 'champ_vise', event.target.value);
                  }}
                >
                  {PRECISION_CHAMP_OPTIONS.map((opt) => (
                    <option key={opt.value || 'all'} value={opt.value}>
                      {opt.label}
                    </option>
                  ))}
                </select>
              </div>
            ))}
          </div>

          <button type="button" className="btn btn--secondary btn--sm" onClick={handleAddQuestion}>
            <PlusIcon size={14} />
            <span>Ajouter une question</span>
          </button>
        </div>
      ) : null}

      <div className="drh-field">
        <label className="drh-field-label" htmlFor="drh-exam-motif">
          {decision === 'REFUSER'
            ? 'Motif obligatoire du refus *'
            : decision === 'PRECISION_DEMANDEE'
              ? 'Contexte complémentaire (optionnel)'
              : 'Commentaire de validation (optionnel)'}
        </label>
        <textarea
          id="drh-exam-motif"
          className="drh-textarea"
          rows={decision === 'REFUSER' ? 3 : 2}
          value={motif}
          placeholder={
            decision === 'REFUSER'
              ? 'Précisez la raison du refus (budget gelé, poste non validé au plan effectifs…).'
              : 'Note interne tracée dans l’historique d’audit.'
          }
          onChange={(event) => {
            setMotif(event.target.value);
          }}
        />
      </div>

      {validationError ? (
        <p className="drh-form-error" role="alert">
          {validationError}
        </p>
      ) : null}

      {mutation.isError ? (
        <p className="drh-form-error" role="alert">
          {mutation.error instanceof ApiError
            ? mutation.error.detail
            : 'Impossible d’enregistrer la décision DRH.'}
        </p>
      ) : null}

      <div className="drh-form-actions">
        <button
          type="submit"
          className={
            decision === 'REFUSER'
              ? 'btn btn--danger'
              : decision === 'PRECISION_DEMANDEE'
                ? 'btn btn--warning'
                : 'btn btn--primary'
          }
          disabled={mutation.isPending}
        >
          {mutation.isPending
            ? 'Enregistrement…'
            : decision === 'VALIDER'
              ? `Valider et figer v${String(detail.version_courante)}`
              : decision === 'PRECISION_DEMANDEE'
                ? 'Envoyer les demandes de précisions'
                : 'Confirmer le refus'}
        </button>
      </div>
    </form>
  );
}

export interface DrhReviewPanelProps {
  initialDemandeId?: number | null;
}

export function DrhReviewPanel({ initialDemandeId = null }: DrhReviewPanelProps) {
  const [departmentFilter, setDepartmentFilter] = useState<string>('');
  const [statutFilter, setStatutFilter] = useState<DemandeStatus | ''>('');
  const [selectedId, setSelectedId] = useState<number | null>(initialDemandeId);
  const [feedback, setFeedback] = useState<string | null>(null);

  const departmentsQuery = useDepartmentsQuery();
  const departmentId = departmentFilter ? Number(departmentFilter) : null;

  const listQuery = useDrhDemandesQuery({
    departmentId,
    statut: statutFilter,
  });

  const departmentNameById = useMemo(() => {
    const map = new Map<number, string>();
    for (const dept of departmentsQuery.data?.items ?? []) {
      map.set(dept.id, dept.nom);
    }
    return map;
  }, [departmentsQuery.data]);

  const sortedItems = useMemo(() => {
    const items = listQuery.data?.items ?? [];
    const priority: Readonly<Record<DemandeStatus, number>> = {
      EN_EXAMEN_DRH: 0,
      PRECISION_DEMANDEE: 1,
      OFFRE_EN_PREPARATION: 2,
      REFUSEE: 3,
      BROUILLON: 4,
    };
    return [...items].sort((a, b) => priority[a.statut] - priority[b.statut]);
  }, [listQuery.data]);

  const resolvedSelectedId = useMemo(() => {
    if (selectedId !== null && sortedItems.some((item) => item.id === selectedId)) {
      return selectedId;
    }
    return sortedItems[0]?.id ?? null;
  }, [selectedId, sortedItems]);

  const detailQuery = useDrhDemandeDetailQuery(resolvedSelectedId);
  const detail = detailQuery.data ?? null;

  const currentVersion = useMemo(() => {
    if (!detail || detail.versions.length === 0) return null;
    return (
      detail.versions.find((version) => version.numero === detail.version_courante) ??
      detail.versions[detail.versions.length - 1] ??
      null
    );
  }, [detail]);

  const pendingCount = useMemo(
    () => (listQuery.data?.items ?? []).filter((item) => item.statut === 'EN_EXAMEN_DRH').length,
    [listQuery.data],
  );

  return (
    <div className="drh-panel">
      <div className="drh-panel__intro">
        <div className="drh-kpi-strip">
          <span className="drh-kpi-pill">
            <strong>{pendingCount}</strong> à examiner
          </span>
          <span className="drh-kpi-pill">
            <strong>{listQuery.data?.total ?? 0}</strong> demande
            {(listQuery.data?.total ?? 0) > 1 ? 's' : ''}
          </span>
        </div>

        <div className="drh-filters">
          <div className="drh-filter-field">
            <label htmlFor="drh-demandes-dept">Département</label>
            <select
              id="drh-demandes-dept"
              className="drh-select"
              value={departmentFilter}
              onChange={(event) => {
                setDepartmentFilter(event.target.value);
              }}
            >
              <option value="">Tous les départements</option>
              {(departmentsQuery.data?.items ?? []).map((dept) => (
                <option key={dept.id} value={String(dept.id)}>
                  {dept.nom}
                </option>
              ))}
            </select>
          </div>

          <div className="drh-filter-field">
            <label htmlFor="drh-demandes-statut">Statut</label>
            <select
              id="drh-demandes-statut"
              className="drh-select"
              value={statutFilter}
              onChange={(event) => {
                setStatutFilter(event.target.value as DemandeStatus | '');
              }}
            >
              <option value="">Tous les statuts</option>
              <option value="EN_EXAMEN_DRH">En examen DRH</option>
              <option value="PRECISION_DEMANDEE">À préciser (non refusée)</option>
              <option value="OFFRE_EN_PREPARATION">Validée · offre en préparation</option>
              <option value="REFUSEE">Refusée</option>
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
        <LoadingState label="Chargement des demandes à examiner…" compact />
      ) : listQuery.isError ? (
        <ErrorState
          title="Impossible de charger les demandes"
          message={
            listQuery.error instanceof ApiError
              ? listQuery.error.detail
              : 'Erreur lors de la récupération des demandes.'
          }
          onRetry={() => {
            void listQuery.refetch();
          }}
        />
      ) : sortedItems.length === 0 ? (
        <EmptyState
          icon={<FileTextIcon size={20} />}
          title="Aucune demande dans ce filtre"
          description="Modifiez les filtres de département ou de statut pour afficher d’autres demandes."
        />
      ) : (
        <>
          <ul className="drh-list" aria-label="Liste des demandes de recrutement">
            {sortedItems.map((item) => {
              const isSelected = item.id === resolvedSelectedId;
              const deptName =
                departmentNameById.get(item.department_id) ??
                `Département #${String(item.department_id)}`;
              return (
                <li key={item.id}>
                  <button
                    type="button"
                    className={`drh-list-card${isSelected ? ' is-selected' : ''}`}
                    aria-pressed={isSelected}
                    onClick={() => {
                      setSelectedId(item.id);
                      setFeedback(null);
                    }}
                  >
                    <div className="drh-list-card__top">
                      <span className="drh-list-card__title">{item.intitule_courant}</span>
                      <StatusBadge status={item.statut} />
                    </div>
                    <div className="drh-list-card__meta">
                      <span>#{item.id}</span>
                      <span>{deptName}</span>
                      <span>
                        {item.nb_postes_courant} poste{item.nb_postes_courant > 1 ? 's' : ''}
                      </span>
                      <span className="drh-version-pill">v{item.version_courante}</span>
                    </div>
                  </button>
                </li>
              );
            })}
          </ul>

          {detailQuery.isPending ? (
            <LoadingState label="Chargement du dossier…" compact />
          ) : detailQuery.isError ? (
            <ErrorState
              title="Impossible d’ouvrir la demande"
              message={
                detailQuery.error instanceof ApiError
                  ? detailQuery.error.detail
                  : 'Erreur lors du chargement du détail.'
              }
              onRetry={() => {
                void detailQuery.refetch();
              }}
            />
          ) : detail && currentVersion ? (
            <section
              className="drh-detail-card"
              aria-label={`Détail de la demande #${String(detail.id)}`}
            >
              <header className="drh-detail-card__header">
                <div>
                  <div className="drh-detail-card__eyebrow">
                    <span>Demande #{detail.id}</span>
                    <span className="drh-version-pill">Fiche v{currentVersion.numero}</span>
                    {currentVersion.locked_at ? (
                      <span className="drh-lock-pill">
                        Figée le {formatDate(currentVersion.locked_at)}
                      </span>
                    ) : null}
                  </div>
                  <h3 className="drh-detail-card__title">{currentVersion.intitule}</h3>
                </div>
                <StatusBadge status={detail.statut} />
              </header>

              <dl className="drh-meta-grid">
                <div>
                  <dt>Département</dt>
                  <dd>
                    {departmentNameById.get(detail.department_id) ??
                      `Département #${String(detail.department_id)}`}
                  </dd>
                </div>
                <div>
                  <dt>Motif du besoin</dt>
                  <dd>{DEMANDE_CAUSE_LABELS[currentVersion.cause]}</dd>
                </div>
                <div>
                  <dt>Postes & lieux</dt>
                  <dd>
                    {currentVersion.nb_postes} poste{currentVersion.nb_postes > 1 ? 's' : ''} ·{' '}
                    {currentVersion.lieux_json
                      .map((lieu) => `${lieu.wilaya} (${String(lieu.nb_postes)})`)
                      .join(', ')}
                  </dd>
                </div>
                <div>
                  <dt>Expérience & contrat</dt>
                  <dd>
                    {formatExperience(currentVersion.experience_min_mois)}
                    {currentVersion.type_contrat ? ` · ${currentVersion.type_contrat}` : ''}
                  </dd>
                </div>
                <div>
                  <dt>Date souhaitée</dt>
                  <dd>{formatDate(currentVersion.date_souhaitee)}</dd>
                </div>
                <div>
                  <dt>Langues</dt>
                  <dd>
                    {currentVersion.langues_json.length > 0
                      ? currentVersion.langues_json
                          .map((lang) => `${lang.langue} (${lang.niveau})`)
                          .join(', ')
                      : 'Aucune spécifiée'}
                  </dd>
                </div>
              </dl>

              <div className="drh-text-block">
                <h4>Justification du besoin</h4>
                <p>{currentVersion.justification}</p>
              </div>

              <div className="drh-text-block">
                <h4>Missions principales</h4>
                <p>{currentVersion.missions}</p>
              </div>

              <div className="drh-text-block">
                <h4>Critères pondérés ({currentVersion.criteres.length})</h4>
                <div className="drh-table-wrap">
                  <table className="drh-table">
                    <thead>
                      <tr>
                        <th>#</th>
                        <th>Critère</th>
                        <th>Catégorie</th>
                        <th>Poids</th>
                        <th>Vérif.</th>
                      </tr>
                    </thead>
                    <tbody>
                      {[...currentVersion.criteres]
                        .sort((a, b) => a.rang - b.rang)
                        .map((critere) => (
                          <tr key={critere.id}>
                            <td>{critere.rang}</td>
                            <td>{critere.libelle}</td>
                            <td>
                              <span
                                className={`drh-cat-pill drh-cat-pill--${
                                  critere.categorie === 'INDISPENSABLE' ? 'required' : 'trainable'
                                }`}
                              >
                                {critere.categorie === 'INDISPENSABLE'
                                  ? 'Indispensable'
                                  : 'Formable'}
                              </span>
                            </td>
                            <td>{critere.poids}%</td>
                            <td>{MODE_VERIFICATION_LABELS[critere.mode_verification]}</td>
                          </tr>
                        ))}
                    </tbody>
                  </table>
                </div>
              </div>

              {detail.precisions.length > 0 ? (
                <div className="drh-text-block">
                  <h4>Échanges de précisions ({detail.precisions.length})</h4>
                  <ul className="drh-precision-list">
                    {detail.precisions.map((precision) => (
                      <li key={precision.id} className="drh-precision-item">
                        <div className="drh-precision-item__q">
                          <strong>Question DRH</strong>
                          {precision.champ_vise ? (
                            <span className="drh-chip">{precision.champ_vise}</span>
                          ) : null}
                          <p>{precision.question}</p>
                        </div>
                        {precision.reponse ? (
                          <div className="drh-precision-item__a">
                            <strong>Réponse manager</strong>
                            <p>{precision.reponse}</p>
                          </div>
                        ) : (
                          <p className="drh-muted">En attente de réponse du manager.</p>
                        )}
                      </li>
                    ))}
                  </ul>
                </div>
              ) : null}

              {detail.statut === 'EN_EXAMEN_DRH' ? (
                <DrhExamDecisionForm
                  key={`${String(detail.id)}-${String(detail.version_courante)}`}
                  detail={detail}
                  onSuccessMessage={setFeedback}
                />
              ) : (
                <div className="drh-callout drh-callout--neutral">
                  <div className="drh-callout__head">
                    <AlertTriangleIcon size={15} />
                    <strong>
                      {detail.statut === 'PRECISION_DEMANDEE'
                        ? 'En attente des précisions du manager (ce n’est pas un refus).'
                        : detail.statut === 'OFFRE_EN_PREPARATION'
                          ? `Demande validée · fiche v${String(detail.version_courante)} figée pour le recruteur.`
                          : `Demande au statut « ${detail.statut_libelle} » — lecture seule.`}
                    </strong>
                  </div>
                </div>
              )}

              <footer className="drh-detail-card__footer">
                <button
                  type="button"
                  className="btn btn--secondary btn--sm"
                  onClick={() => {
                    openPanel({
                      id: `drh-audit-demande-${String(detail.id)}`,
                      kind: 'drh-audit',
                      title: 'Journal d’audit',
                      subtitle: `Traçabilité demande #${String(detail.id)}`,
                      payload: { demande_id: detail.id },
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
