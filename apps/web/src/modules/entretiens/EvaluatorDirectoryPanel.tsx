import { useMemo, useState } from 'react';

import { ApiError } from '@/shared/api/http';
import { prefillChatPrompt } from '@/shared/panelStore';
import { ClockIcon, MessageIcon, UserCheckIcon } from '@/shared/ui/Icons';
import { EmptyState, ErrorState, LoadingState } from '@/shared/ui/StateViews';

import { useDisponibilitesQuery, useEvaluateursDirectoryQuery } from './api';
import type { AvailabilitySlotRead } from './schemas';

function formatShortSlot(slot: AvailabilitySlotRead): string {
  const start = new Date(slot.debut);
  const end = new Date(slot.fin);
  if (Number.isNaN(start.getTime()) || Number.isNaN(end.getTime())) return slot.debut;
  const day = new Intl.DateTimeFormat('fr-FR', {
    weekday: 'short',
    day: '2-digit',
    month: 'short',
  }).format(start);
  const t1 = new Intl.DateTimeFormat('fr-FR', { hour: '2-digit', minute: '2-digit' }).format(start);
  const t2 = new Intl.DateTimeFormat('fr-FR', { hour: '2-digit', minute: '2-digit' }).format(end);
  return `${day} ${t1}–${t2}`;
}

export function EvaluatorDirectoryPanel() {
  const [competenceSearch, setCompetenceSearch] = useState('');
  const [niveauMin, setNiveauMin] = useState(0);
  const [onlyAvailable, setOnlyAvailable] = useState(false);

  const evaluatorsQuery = useEvaluateursDirectoryQuery({
    niveauMin,
    includeAll: niveauMin === 0,
  });
  const disposQuery = useDisponibilitesQuery({ disponible: true, limit: 100 });

  const slotsByUser = useMemo(() => {
    const map = new Map<number, AvailabilitySlotRead[]>();
    for (const slot of disposQuery.data?.items ?? []) {
      const existing = map.get(slot.user_id) ?? [];
      existing.push(slot);
      map.set(slot.user_id, existing);
    }
    return map;
  }, [disposQuery.data]);

  const filteredEvaluators = useMemo(() => {
    const items = evaluatorsQuery.data?.items ?? [];
    const q = competenceSearch.trim().toLowerCase();
    return items.filter((ev) => {
      const userSlots = slotsByUser.get(ev.id) ?? [];
      if (onlyAvailable && userSlots.length === 0) return false;
      if (!q) return true;
      const matchesName = `${ev.prenom} ${ev.nom}`.toLowerCase().includes(q);
      const matchesComp = ev.competences.some(
        (comp) => comp.niveau >= niveauMin && comp.libelle.toLowerCase().includes(q),
      );
      return matchesName || matchesComp;
    });
  }, [competenceSearch, evaluatorsQuery.data, niveauMin, onlyAvailable, slotsByUser]);

  return (
    <div className="drh-panel">
      <div className="drh-panel__intro">
        <p className="drh-muted">
          RG-19 : seuls les évaluateurs disposant d’un niveau ≥ 4 sur une compétence sont éligibles
          pour l’évaluer en entretien.
        </p>

        <div className="drh-filters">
          <div className="drh-filter-field">
            <label htmlFor="eval-dir-comp">Compétence ou nom</label>
            <input
              id="eval-dir-comp"
              type="search"
              className="drh-input"
              placeholder="Ex. : Architecture, SQL, Mehdi…"
              value={competenceSearch}
              onChange={(event) => {
                setCompetenceSearch(event.target.value);
              }}
            />
          </div>

          <div className="drh-filter-field">
            <label htmlFor="eval-dir-level">Niveau minimal</label>
            <select
              id="eval-dir-level"
              className="drh-select"
              value={String(niveauMin)}
              onChange={(event) => {
                setNiveauMin(Number(event.target.value));
              }}
            >
              <option value="0">Tous les évaluateurs actifs</option>
              <option value="4">Niveau ≥ 4 (éligibles RG-19)</option>
              <option value="5">Niveau 5 (experts uniquement)</option>
              <option value="3">Niveau ≥ 3</option>
            </select>
          </div>
        </div>

        <label className="drh-checkbox-row">
          <input
            type="checkbox"
            checked={onlyAvailable}
            onChange={(event) => {
              setOnlyAvailable(event.target.checked);
            }}
          />
          <span>Afficher uniquement les évaluateurs avec créneaux disponibles déclarés</span>
        </label>
      </div>

      {evaluatorsQuery.isPending ? (
        <LoadingState label="Chargement de l’annuaire évaluateurs…" compact />
      ) : evaluatorsQuery.isError ? (
        <ErrorState
          title="Annuaire évaluateurs indisponible"
          message={
            evaluatorsQuery.error instanceof ApiError
              ? evaluatorsQuery.error.detail
              : 'Impossible de charger les évaluateurs.'
          }
          onRetry={() => {
            void evaluatorsQuery.refetch();
          }}
        />
      ) : filteredEvaluators.length === 0 ? (
        <EmptyState
          icon={<UserCheckIcon size={20} />}
          title="Aucun évaluateur trouvé"
          description="Ajustez le filtre de compétence ou de disponibilité pour élargir la recherche."
        />
      ) : (
        <ul className="drh-list" aria-label="Annuaire des évaluateurs compétents">
          {filteredEvaluators.map((ev) => {
            const eligibleComps = ev.competences.filter((comp) => comp.niveau >= niveauMin);
            const userSlots = slotsByUser.get(ev.id) ?? [];
            return (
              <li key={ev.id} className="eval-plan-card">
                <div className="drh-list-card__top">
                  <div>
                    <strong className="drh-list-card__title">
                      {ev.prenom} {ev.nom}
                    </strong>
                    <p className="drh-muted">{ev.email}</p>
                  </div>
                  <span className="drh-chip">
                    {userSlots.length} plage{userSlots.length > 1 ? 's' : ''} libre
                    {userSlots.length > 1 ? 's' : ''}
                  </span>
                </div>

                <div className="drh-canal-list">
                  {eligibleComps.map((comp) => (
                    <span key={comp.competence_id} className="drh-version-pill">
                      {comp.libelle} · niv. {comp.niveau}
                    </span>
                  ))}
                </div>

                {userSlots.length > 0 ? (
                  <div className="eval-slots-mini">
                    <span className="drh-muted">
                      <ClockIcon size={12} /> Disponibilités :
                    </span>
                    <div className="drh-canal-list">
                      {userSlots.slice(0, 4).map((slot) => (
                        <span key={slot.id} className="drh-chip">
                          {formatShortSlot(slot)}
                        </span>
                      ))}
                    </div>
                  </div>
                ) : null}

                <div className="eval-card-actions">
                  <button
                    type="button"
                    className="btn btn--secondary btn--sm"
                    onClick={() => {
                      prefillChatPrompt(
                        `Vérifie les disponibilités de ${ev.prenom} ${ev.nom} et propose son affectation sur les entretiens à couvrir.`,
                      );
                    }}
                  >
                    <MessageIcon size={13} />
                    <span>Vérifier dans le chat</span>
                  </button>
                </div>
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}
