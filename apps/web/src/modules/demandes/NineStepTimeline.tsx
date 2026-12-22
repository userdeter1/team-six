import { NINE_RECRUITMENT_STEPS } from './schemas';

export type TimelineTone = 'accent' | 'warning' | 'danger' | 'success';

export interface NineStepTimelineProps {
  /** Étape active de 1 (Besoin) à 9 (Décision). */
  currentStep: number;
  tone?: TimelineTone;
  compact?: boolean;
}

export function NineStepTimeline({
  currentStep,
  tone = 'accent',
  compact = false,
}: NineStepTimelineProps) {
  const clamped = Math.min(NINE_RECRUITMENT_STEPS.length, Math.max(1, currentStep));

  return (
    <ol
      className={`nine-step-timeline nine-step-timeline--${tone}${compact ? ' nine-step-timeline--compact' : ''}`}
      aria-label={`Avancement du recrutement : étape ${String(clamped)} sur 9 (${NINE_RECRUITMENT_STEPS[clamped - 1] ?? ''})`}
    >
      {NINE_RECRUITMENT_STEPS.map((label, index) => {
        const stepNumber = index + 1;
        const isCurrent = stepNumber === clamped;
        const isCompleted = stepNumber < clamped;
        const stateClass = isCurrent
          ? 'nine-step-timeline__item--current'
          : isCompleted
            ? 'nine-step-timeline__item--done'
            : 'nine-step-timeline__item--upcoming';

        return (
          <li
            key={label}
            className={`nine-step-timeline__item ${stateClass}`}
            aria-current={isCurrent ? 'step' : undefined}
            title={`${String(stepNumber)}. ${label}`}
          >
            <span className="nine-step-timeline__bar" aria-hidden="true" />
            <span className="nine-step-timeline__label">{label}</span>
          </li>
        );
      })}
    </ol>
  );
}
