import type { UserRole } from '@/modules/auth';
import { openPanel } from '@/shared/panelStore';
import {
  AlertTriangleIcon,
  ArrowRightIcon,
  CalendarIcon,
  ClockIcon,
  PanelRightIcon,
} from '@/shared/ui/Icons';

import { openPanelFromDirective } from '../../panelBridge';
import type { ProposedSlot, ScheduleTableCardProps } from '../../schemas';

function formatSlotRange(slot: ProposedSlot): string {
  const start = new Date(slot.start_at);
  const end = new Date(slot.end_at);
  if (Number.isNaN(start.getTime()) || Number.isNaN(end.getTime())) {
    return `${slot.start_at} → ${slot.end_at}`;
  }
  const day = start.toLocaleDateString('fr-FR', {
    weekday: 'short',
    day: '2-digit',
    month: 'short',
  });
  const startTime = start.toLocaleTimeString('fr-FR', { hour: '2-digit', minute: '2-digit' });
  const endTime = end.toLocaleTimeString('fr-FR', { hour: '2-digit', minute: '2-digit' });
  return `${day} · ${startTime}–${endTime}`;
}

export interface ScheduleTableCardViewProps {
  props: ScheduleTableCardProps;
  userRole: UserRole;
}

export function ScheduleTableCard({ props, userRole }: ScheduleTableCardViewProps) {
  function handleOpenPlanning() {
    if (props.open_panel) {
      openPanelFromDirective(props.open_panel, userRole, { offre_id: props.offre_id });
      return;
    }
    const kind = userRole === 'evaluateur' ? 'eval-ope-entretiens' : 'eval-interne-planning';
    openPanel({
      id: `planning-offre-${String(props.offre_id)}`,
      kind,
      title: props.offre_title
        ? `Planning · ${props.offre_title}`
        : `Planning · Offre #${String(props.offre_id)}`,
      subtitle: 'Créneaux proposés par l’assistant A7',
      payload: { offre_id: props.offre_id },
    });
  }

  return (
    <section
      className="ai-card ai-card--schedule"
      aria-label="Proposition de planning d’entretiens"
    >
      <header className="ai-card__header">
        <div className="ai-card__title-group">
          <span className="ai-card__icon" aria-hidden="true">
            <CalendarIcon size={15} />
          </span>
          <div>
            <p className="ai-card__eyebrow">
              <span>Planning proposé (A7)</span>
              <span>· Offre #{props.offre_id}</span>
            </p>
            <h3 className="ai-card__title">
              {props.offre_title ?? `Entretiens — Offre #${String(props.offre_id)}`}
            </h3>
          </div>
        </div>
        <span className="ai-card__pill">
          {props.entries.length} {props.entries.length > 1 ? 'candidats' : 'candidat'}
        </span>
      </header>

      {props.conflicts.length > 0 ? (
        <div className="ai-schedule__conflicts" role="alert">
          <div className="ai-rag__weak-head">
            <AlertTriangleIcon size={14} />
            <strong>Conflits ou points de vigilance détectés ({props.conflicts.length})</strong>
          </div>
          <ul>
            {props.conflicts.map((conflict, idx) => (
              <li key={`conflict-${String(idx)}`}>{conflict}</li>
            ))}
          </ul>
        </div>
      ) : null}

      {props.entries.length === 0 ? (
        <p className="ai-card__empty">Aucun créneau d’entretien proposé pour le moment.</p>
      ) : (
        <div className="ai-schedule__entries">
          {props.entries.map((entry) => (
            <div key={entry.candidature_id} className="ai-schedule__row">
              <div className="ai-schedule__row-head">
                <div>
                  <strong>{entry.candidate_label}</strong>
                  <span className="ai-schedule__meta"> · Candidature #{entry.candidature_id}</span>
                </div>
                <span className="ai-chip ai-chip--info">{entry.interview_type}</span>
              </div>

              {entry.evaluator_names.length > 0 ? (
                <p className="ai-schedule__line">
                  <strong>Évaluateurs :</strong> {entry.evaluator_names.join(', ')}
                </p>
              ) : null}

              {entry.assigned_criteria.length > 0 ? (
                <div className="ai-chip-row">
                  {entry.assigned_criteria.map((criterion) => (
                    <span key={criterion} className="ai-chip">
                      {criterion}
                    </span>
                  ))}
                </div>
              ) : null}

              {entry.proposed_slots.length > 0 ? (
                <ul
                  className="ai-slot-list"
                  aria-label={`Plages proposées pour ${entry.candidate_label}`}
                >
                  {entry.proposed_slots.map((slot, index) => (
                    <li
                      key={`${String(entry.candidature_id)}-slot-${String(index)}`}
                      className={`ai-slot-pill${slot.conflict_warning ? ' ai-slot-pill--warn' : ''}`}
                    >
                      <ClockIcon size={12} />
                      <span>{formatSlotRange(slot)}</span>
                      <span className="ai-slot-pill__mode">
                        {slot.modalite === 'presentiel' ? 'Présentiel' : 'Visio'}
                      </span>
                      {slot.location_or_link ? (
                        <span className="ai-slot-pill__loc">· {slot.location_or_link}</span>
                      ) : null}
                      {slot.conflict_warning ? (
                        <span className="ai-slot-pill__warning">{slot.conflict_warning}</span>
                      ) : null}
                    </li>
                  ))}
                </ul>
              ) : null}
            </div>
          ))}
        </div>
      )}

      <footer className="ai-card__footer">
        <button type="button" className="btn btn--secondary btn--sm" onClick={handleOpenPlanning}>
          <PanelRightIcon size={14} />
          <span>Ouvrir dans le panneau Planning</span>
          <ArrowRightIcon size={13} />
        </button>
      </footer>
    </section>
  );
}
