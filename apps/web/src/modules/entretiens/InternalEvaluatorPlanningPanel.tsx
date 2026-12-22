import { type SubmitEvent, useMemo, useState } from 'react';

import { ApiError } from '@/shared/api/http';
import { prefillChatPrompt } from '@/shared/panelStore';
import {
  AlertTriangleIcon,
  CalendarIcon,
  ClockIcon,
  MessageIcon,
  PlusIcon,
} from '@/shared/ui/Icons';
import { EmptyState, ErrorState, LoadingState } from '@/shared/ui/StateViews';
import { StatusBadge } from '@/shared/ui/StatusBadge';

import {
  useCreateEntretienMutation,
  useDisponibilitesQuery,
  useEntretiensQuery,
  useEvaluateursDirectoryQuery,
  usePlanifiableCandidaturesQuery,
} from './api';
import {
  type AvailabilitySlotRead,
  ENTRETIEN_MODALITE_LABELS,
  ENTRETIEN_TYPE_LABELS,
  type EntretienRead,
  type ModaliteEntretien,
  type StatutEntretien,
  type TypeEntretien,
} from './schemas';

function formatSlotRange(debutIso: string, finIso: string): string {
  const start = new Date(debutIso);
  const end = new Date(finIso);
  if (Number.isNaN(start.getTime()) || Number.isNaN(end.getTime())) {
    return `${debutIso} – ${finIso}`;
  }
  const day = new Intl.DateTimeFormat('fr-FR', {
    weekday: 'short',
    day: '2-digit',
    month: 'short',
  }).format(start);
  const t1 = new Intl.DateTimeFormat('fr-FR', { hour: '2-digit', minute: '2-digit' }).format(start);
  const t2 = new Intl.DateTimeFormat('fr-FR', { hour: '2-digit', minute: '2-digit' }).format(end);
  return `${day} · ${t1}–${t2}`;
}

function intervalsOverlap(aStart: string, aEnd: string, bStart: string, bEnd: string): boolean {
  const s1 = new Date(aStart).getTime();
  const e1 = new Date(aEnd).getTime();
  const s2 = new Date(bStart).getTime();
  const e2 = new Date(bEnd).getTime();
  return s1 < e2 && s2 < e1;
}

function detectFlags(
  item: EntretienRead,
  allItems: readonly EntretienRead[],
  unavailabilities: readonly AvailabilitySlotRead[],
): { hasConflict: boolean; hasWithdrawal: boolean } {
  if (item.statut === 'ANNULE') {
    return { hasConflict: false, hasWithdrawal: false };
  }
  const activeEvaluatorIds = new Set(
    item.assignments.filter((a) => a.status !== 'REVOQUEE').map((a) => a.evaluator_id),
  );
  const hasRevokedAssignment = item.assignments.some((a) => a.status === 'REVOQUEE');

  const hasConflict = allItems.some((other) => {
    if (other.id === item.id || other.statut === 'ANNULE') return false;
    const sharesEvaluator = other.assignments.some(
      (a) => a.status !== 'REVOQUEE' && activeEvaluatorIds.has(a.evaluator_id),
    );
    return sharesEvaluator && intervalsOverlap(item.debut, item.fin, other.debut, other.fin);
  });

  const overlapsUnavailability = unavailabilities.some(
    (slot) =>
      !slot.disponible &&
      activeEvaluatorIds.has(slot.user_id) &&
      intervalsOverlap(item.debut, item.fin, slot.debut, slot.fin),
  );

  return {
    hasConflict,
    hasWithdrawal:
      overlapsUnavailability || (hasRevokedAssignment && item.statut === 'REPORT_A_TRAITER'),
  };
}

export interface InternalEvaluatorPlanningPanelProps {
  initialOffreId?: number | null;
}

export function InternalEvaluatorPlanningPanel({
  initialOffreId = null,
}: InternalEvaluatorPlanningPanelProps) {
  const [statutFilter, setStatutFilter] = useState<StatutEntretien | ''>('');
  const [chatNotice, setChatNotice] = useState<string | null>(null);
  const [showCreateForm, setShowCreateForm] = useState(false);
  const [selectedCandidatureId, setSelectedCandidatureId] = useState('');
  const [selectedEvaluatorIds, setSelectedEvaluatorIds] = useState<number[]>([]);
  const [interviewType, setInterviewType] = useState<TypeEntretien>('technique');
  const [modalite, setModalite] = useState<ModaliteEntretien>('visio');
  const [lieuOuLien, setLieuOuLien] = useState('Visioconférence Doxa');
  const [debutInput, setDebutInput] = useState('');
  const [dureeMinutes, setDureeMinutes] = useState(60);
  const [formError, setFormError] = useState<string | null>(null);

  const entretiensQuery = useEntretiensQuery({
    offreId: initialOffreId,
    statut: statutFilter,
    limit: 50,
  });
  const unavailQuery = useDisponibilitesQuery({ disponible: false, limit: 100 });
  const planifiablesQuery = usePlanifiableCandidaturesQuery(initialOffreId, {
    enabled: showCreateForm,
  });
  const evaluatorsQuery = useEvaluateursDirectoryQuery(
    {
      niveauMin: 0,
      includeAll: true,
    },
    { enabled: showCreateForm },
  );
  const createEntretienMutation = useCreateEntretienMutation();

  function toggleEvaluator(evId: number) {
    setSelectedEvaluatorIds((prev) =>
      prev.includes(evId) ? prev.filter((id) => id !== evId) : [...prev, evId],
    );
  }

  function handleCreateSubmit(event: SubmitEvent<HTMLFormElement>) {
    event.preventDefault();
    setFormError(null);
    const cid = Number(selectedCandidatureId);
    if (!Number.isInteger(cid) || cid <= 0) {
      setFormError('Sélectionnez un candidat à convoquer.');
      return;
    }
    if (selectedEvaluatorIds.length === 0) {
      setFormError('Sélectionnez au moins un évaluateur opérationnel.');
      return;
    }
    const start = new Date(debutInput);
    if (!debutInput || Number.isNaN(start.getTime())) {
      setFormError('Indiquez une date et une heure de début valides.');
      return;
    }
    const end = new Date(start.getTime() + dureeMinutes * 60_000);

    createEntretienMutation.mutate(
      {
        candidature_id: cid,
        type: interviewType,
        modalite,
        lieu_ou_lien: lieuOuLien.trim() || 'Visioconférence Doxa',
        debut: start.toISOString(),
        fin: end.toISOString(),
        duree_minutes: dureeMinutes,
        evaluator_ids: selectedEvaluatorIds,
      },
      {
        onSuccess: (created) => {
          setShowCreateForm(false);
          setSelectedCandidatureId('');
          setSelectedEvaluatorIds([]);
          setDebutInput('');
          setChatNotice(
            `Entretien #${String(created.id)} planifié et transmis immédiatement aux évaluateurs affectés (« Mes entretiens »).`,
          );
        },
        onError: (err) => {
          setFormError(
            err instanceof ApiError ? err.detail : 'Impossible de planifier cet entretien.',
          );
        },
      },
    );
  }

  const items = useMemo(() => entretiensQuery.data?.items ?? [], [entretiensQuery.data]);
  const unavailabilities = useMemo(() => unavailQuery.data?.items ?? [], [unavailQuery.data]);

  const enriched = useMemo(() => {
    const priority: Readonly<Record<StatutEntretien, number>> = {
      REPORT_A_TRAITER: 0,
      PROPOSE: 1,
      REPROGRAMME: 2,
      CONFIRME: 3,
      REALISE: 4,
      ANNULE: 5,
    };
    return [...items]
      .sort((a, b) => priority[a.statut] - priority[b.statut])
      .map((item) => ({
        item,
        ...detectFlags(item, items, unavailabilities),
      }));
  }, [items, unavailabilities]);

  const reportCount = enriched.filter((entry) => entry.item.statut === 'REPORT_A_TRAITER').length;
  const confirmedCount = enriched.filter((entry) => entry.item.statut === 'CONFIRME').length;
  const alertCount = enriched.filter((entry) => entry.hasConflict || entry.hasWithdrawal).length;

  function handleReplanInChat(item: EntretienRead, reason: string) {
    const prompt = `Replanifier l’entretien #${String(item.id)} (candidature #${String(item.candidature_id)}, statut ${item.statut}) — ${reason}. Propose de nouvelles plages Option B sans conflit.`;
    prefillChatPrompt(prompt);
    setChatNotice(`Instruction pré-remplie dans le chat pour l’entretien #${String(item.id)}.`);
  }

  return (
    <div className="drh-panel">
      <div className="drh-panel__intro">
        <div className="drh-kpi-strip">
          <span className="drh-kpi-pill">
            <strong>{confirmedCount}</strong> confirmé{confirmedCount > 1 ? 's' : ''}
          </span>
          {reportCount > 0 ? (
            <span className="drh-kpi-pill rec-kpi-pill--warning">
              <AlertTriangleIcon size={12} />
              <strong>{reportCount}</strong> report{reportCount > 1 ? 's' : ''} à traiter
            </span>
          ) : null}
          {alertCount > 0 ? (
            <span className="drh-kpi-pill eval-kpi-pill--danger">
              <strong>{alertCount}</strong> conflit / désistement
            </span>
          ) : null}
        </div>

        <div className="drh-filter-field">
          <label htmlFor="eval-planning-statut">Filtrer par statut</label>
          <select
            id="eval-planning-statut"
            className="drh-select"
            value={statutFilter}
            onChange={(event) => {
              setStatutFilter(event.target.value as StatutEntretien | '');
            }}
          >
            <option value="">Tous les entretiens</option>
            <option value="REPORT_A_TRAITER">Report à traiter</option>
            <option value="PROPOSE">Créneau proposé</option>
            <option value="CONFIRME">Confirmé</option>
            <option value="REPROGRAMME">Reprogrammé</option>
            <option value="REALISE">Réalisé</option>
            <option value="ANNULE">Annulé</option>
          </select>
        </div>

        <div>
          <button
            type="button"
            className="btn btn--primary btn--sm"
            onClick={() => {
              setShowCreateForm((prev) => !prev);
              setFormError(null);
            }}
          >
            <PlusIcon size={14} />
            <span>{showCreateForm ? 'Fermer le formulaire' : 'Planifier un entretien'}</span>
          </button>
        </div>
      </div>

      {showCreateForm ? (
        <form
          className="panel-card"
          style={{ display: 'flex', flexDirection: 'column', gap: '0.6rem' }}
          onSubmit={handleCreateSubmit}
        >
          <h3 className="panel-card__title" style={{ margin: 0 }}>
            Planifier un entretien & affecter des évaluateurs
          </h3>

          {formError ? (
            <p role="alert" className="login-form__error" style={{ margin: 0 }}>
              {formError}
            </p>
          ) : null}

          <label className="drh-filter-field">
            <span>Candidat à évaluer</span>
            <select
              className="drh-select"
              value={selectedCandidatureId}
              onChange={(e) => {
                setSelectedCandidatureId(e.target.value);
              }}
              required
            >
              <option value="">
                {planifiablesQuery.isPending
                  ? 'Chargement des candidatures…'
                  : (planifiablesQuery.data?.length ?? 0) === 0
                    ? 'Aucune candidature active disponible'
                    : 'Choisir un candidat…'}
              </option>
              {(planifiablesQuery.data ?? []).map((cand) => (
                <option key={cand.candidature_id} value={String(cand.candidature_id)}>
                  {cand.candidat_nom} — {cand.offre_titre} ({cand.statut})
                </option>
              ))}
            </select>
          </label>

          <div className="drh-filter-field">
            <span>Évaluateurs opérationnels à affecter</span>
            {(evaluatorsQuery.data?.items.length ?? 0) === 0 ? (
              <p className="drh-muted" style={{ margin: 0 }}>
                Aucun compte évaluateur actif trouvé. Demandez à la DRH ou à l’Administrateur de
                créer un compte Évaluateur opérationnel.
              </p>
            ) : (
              <div style={{ display: 'flex', flexDirection: 'column', gap: '0.35rem' }}>
                {(evaluatorsQuery.data?.items ?? []).map((ev) => (
                  <label key={ev.id} className="drh-checkbox-row">
                    <input
                      type="checkbox"
                      checked={selectedEvaluatorIds.includes(ev.id)}
                      onChange={() => {
                        toggleEvaluator(ev.id);
                      }}
                    />
                    <span>
                      {ev.prenom} {ev.nom} ({ev.email})
                    </span>
                  </label>
                ))}
              </div>
            )}
          </div>

          <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '0.5rem' }}>
            <label className="drh-filter-field">
              <span>Type d’entretien</span>
              <select
                className="drh-select"
                value={interviewType}
                onChange={(e) => {
                  setInterviewType(e.target.value as TypeEntretien);
                }}
              >
                <option value="technique">Technique</option>
                <option value="rh">Entretien RH</option>
                <option value="manager">Manager</option>
                <option value="test">Test pratique</option>
                <option value="mise_en_situation">Mise en situation</option>
              </select>
            </label>
            <label className="drh-filter-field">
              <span>Modalité</span>
              <select
                className="drh-select"
                value={modalite}
                onChange={(e) => {
                  setModalite(e.target.value as ModaliteEntretien);
                }}
              >
                <option value="visio">Visioconférence</option>
                <option value="presentiel">Présentiel</option>
              </select>
            </label>
          </div>

          <div style={{ display: 'grid', gridTemplateColumns: '1fr 110px', gap: '0.5rem' }}>
            <label className="drh-filter-field">
              <span>Date et heure de début</span>
              <input
                type="datetime-local"
                className="drh-input"
                value={debutInput}
                onChange={(e) => {
                  setDebutInput(e.target.value);
                }}
                required
              />
            </label>
            <label className="drh-filter-field">
              <span>Durée (min)</span>
              <input
                type="number"
                min={15}
                max={240}
                step={15}
                className="drh-input"
                value={String(dureeMinutes)}
                onChange={(e) => {
                  setDureeMinutes(Number(e.target.value) || 60);
                }}
              />
            </label>
          </div>

          <label className="drh-filter-field">
            <span>Lieu ou lien visio</span>
            <input
              type="text"
              className="drh-input"
              value={lieuOuLien}
              onChange={(e) => {
                setLieuOuLien(e.target.value);
              }}
              required
            />
          </label>

          <button
            type="submit"
            className="btn btn--primary btn--sm"
            disabled={createEntretienMutation.isPending}
          >
            {createEntretienMutation.isPending
              ? 'Enregistrement…'
              : 'Confirmer la planification et affecter'}
          </button>
        </form>
      ) : null}

      {chatNotice ? (
        <div className="drh-banner drh-banner--success" role="status">
          <MessageIcon size={15} />
          <span>{chatNotice}</span>
        </div>
      ) : null}

      {entretiensQuery.isPending ? (
        <LoadingState label="Chargement du planning unifié…" compact />
      ) : entretiensQuery.isError ? (
        <ErrorState
          title="Impossible de charger le planning"
          message={
            entretiensQuery.error instanceof ApiError
              ? entretiensQuery.error.detail
              : 'Erreur lors du chargement des entretiens.'
          }
          onRetry={() => {
            void entretiensQuery.refetch();
          }}
        />
      ) : enriched.length === 0 ? (
        <EmptyState
          icon={<CalendarIcon size={20} />}
          title="Aucun entretien planifié"
          description="Les créneaux confirmés, plages proposées et demandes de report apparaîtront ici."
        />
      ) : (
        <ul className="drh-list" aria-label="Planning unifié des entretiens">
          {enriched.map(({ item, hasConflict, hasWithdrawal }) => {
            const activeSlotsCount = item.proposed_slots.filter(
              (s) => s.statut === 'PROPOSE',
            ).length;
            const needsAction = item.statut === 'REPORT_A_TRAITER' || hasConflict || hasWithdrawal;
            const reason = hasWithdrawal
              ? 'désistement évaluateur détecté'
              : hasConflict
                ? 'conflit horaire détecté'
                : item.statut === 'REPORT_A_TRAITER'
                  ? 'report demandé par le candidat'
                  : 'ajustement de créneau';

            return (
              <li
                key={item.id}
                className={`eval-plan-card${needsAction ? ' eval-plan-card--alert' : ''}`}
              >
                <div className="drh-list-card__top">
                  <div>
                    <div className="drh-detail-card__eyebrow">
                      <span>Entretien #{item.id}</span>
                      <span>
                        {item.candidat_nom ?? `Candidature #${String(item.candidature_id)}`}
                      </span>
                      {item.offre_titre ? (
                        <span>{item.offre_titre}</span>
                      ) : item.offre_id ? (
                        <span>Offre #{item.offre_id}</span>
                      ) : null}
                    </div>
                    <strong className="drh-list-card__title">
                      {ENTRETIEN_TYPE_LABELS[item.type]} · {formatSlotRange(item.debut, item.fin)}
                    </strong>
                    {item.assignments.length > 0 ? (
                      <p
                        className="drh-muted"
                        style={{ margin: '0.2rem 0 0', fontSize: '0.78rem' }}
                      >
                        Évaluateur(s) :{' '}
                        {item.assignments
                          .filter((a) => a.status !== 'REVOQUEE')
                          .map((a) => a.evaluator_nom ?? `Évaluateur #${String(a.evaluator_id)}`)
                          .join(', ') || 'Aucun'}
                      </p>
                    ) : null}
                  </div>
                  <StatusBadge status={item.statut} />
                </div>

                <div className="eval-badges-row">
                  <span className="drh-chip">
                    <ClockIcon size={12} /> {item.duree_minutes} min ·{' '}
                    {ENTRETIEN_MODALITE_LABELS[item.modalite]}
                  </span>
                  {activeSlotsCount > 0 ? (
                    <span className="drh-version-pill">
                      {activeSlotsCount} plage{activeSlotsCount > 1 ? 's' : ''} Option B
                    </span>
                  ) : null}
                  {hasConflict ? (
                    <span className="eval-flag-pill eval-flag-pill--danger">Conflit</span>
                  ) : null}
                  {hasWithdrawal ? (
                    <span className="eval-flag-pill eval-flag-pill--danger">Désistement</span>
                  ) : null}
                </div>

                {item.commentaire_candidat ? (
                  <p className="eval-note-quote">Note candidat : « {item.commentaire_candidat} »</p>
                ) : null}

                {item.statut !== 'ANNULE' && item.statut !== 'REALISE' ? (
                  <div className="eval-card-actions">
                    <button
                      type="button"
                      className={
                        needsAction ? 'btn btn--warning btn--sm' : 'btn btn--secondary btn--sm'
                      }
                      onClick={() => {
                        handleReplanInChat(item, reason);
                      }}
                    >
                      <MessageIcon size={13} />
                      <span>Replanifier dans le chat</span>
                    </button>
                  </div>
                ) : null}
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}
