import { useState } from 'react';

import { ChevronDownIcon, RefreshIcon, TerminalIcon } from '@/shared/ui/Icons';
import { StatusBadge } from '@/shared/ui/StatusBadge';

import { useRunDetailQuery } from '../../api';
import { ASSISTANT_LABELS, type RunLogDrawerProps } from '../../schemas';

function formatSummary(summary: Record<string, unknown> | null | undefined): string | null {
  if (!summary) return null;
  const entries = Object.entries(summary).filter(
    ([, value]) => value !== null && value !== undefined,
  );
  if (entries.length === 0) return null;
  return entries
    .slice(0, 4)
    .map(([key, value]) => {
      if (typeof value === 'string' || typeof value === 'number' || typeof value === 'boolean') {
        return `${key}=${String(value)}`;
      }
      try {
        return `${key}=${JSON.stringify(value)}`;
      } catch {
        return `${key}=…`;
      }
    })
    .join(' · ');
}

export interface RunLogDrawerViewProps {
  props: RunLogDrawerProps;
}

export function RunLogDrawer({ props }: RunLogDrawerViewProps) {
  const [isOpen, setIsOpen] = useState(false);
  const [fetchRemote, setFetchRemote] = useState(false);

  const remoteRun = useRunDetailQuery(props.run_id, fetchRemote);
  const steps = remoteRun.data?.steps ?? props.steps;
  const totalDurationMs = remoteRun.data?.total_duration_ms ?? props.total_duration_ms;
  const totalTokensIn = remoteRun.data?.total_tokens_in ?? props.total_tokens_in;
  const totalTokensOut = remoteRun.data?.total_tokens_out ?? props.total_tokens_out;

  return (
    <section className="ai-runlog" aria-label={`Journal d’exécution ${props.run_id}`}>
      <button
        type="button"
        className="ai-runlog__trigger"
        aria-expanded={isOpen}
        onClick={() => {
          setIsOpen((prev) => !prev);
        }}
      >
        <span className="ai-runlog__trigger-left">
          <TerminalIcon size={13} />
          <span>Étapes exécutées</span>
          <span className="ai-runlog__badge">
            {props.assistant} · {ASSISTANT_LABELS[props.assistant]}
          </span>
        </span>
        <span className="ai-runlog__trigger-right">
          <span>
            {steps.length} {steps.length > 1 ? 'étapes' : 'étape'}
          </span>
          <span>· {totalDurationMs} ms</span>
          {totalTokensIn + totalTokensOut > 0 ? (
            <span>· {totalTokensIn + totalTokensOut} tok</span>
          ) : null}
          <ChevronDownIcon size={13} className={isOpen ? 'icon-rotated' : undefined} />
        </span>
      </button>

      {isOpen ? (
        <div className="ai-runlog__body">
          <div className="ai-runlog__toolbar">
            <span className="ai-runlog__run-id">Run {props.run_id.slice(0, 12)}</span>
            <button
              type="button"
              className="btn btn--ghost btn--sm"
              disabled={remoteRun.isFetching}
              onClick={() => {
                if (fetchRemote) {
                  void remoteRun.refetch();
                } else {
                  setFetchRemote(true);
                }
              }}
            >
              <RefreshIcon size={12} />
              <span>{remoteRun.isFetching ? 'Chargement…' : 'Actualiser la trace'}</span>
            </button>
          </div>

          {steps.length === 0 ? (
            <p className="ai-card__empty">Aucune étape enregistrée dans `ai_run_logs`.</p>
          ) : (
            <ol className="ai-runlog__steps">
              {steps.map((step, index) => {
                const outputPreview = formatSummary(step.output_summary);
                return (
                  <li
                    key={`${step.run_id}-${step.node}-${String(step.id ?? index)}`}
                    className="ai-runlog__step"
                  >
                    <div className="ai-runlog__step-head">
                      <span className="ai-runlog__node">
                        <strong>{step.node}</strong>
                        {step.tool_name ? (
                          <span className="ai-runlog__tool"> → {step.tool_name}</span>
                        ) : null}
                      </span>
                      <span className="ai-runlog__step-meta">
                        <span>{step.duration_ms} ms</span>
                        <StatusBadge
                          status={step.status}
                          label={step.status}
                          tone={
                            step.status === 'OK'
                              ? 'success'
                              : step.status === 'FORBIDDEN' || step.status === 'ERROR'
                                ? 'danger'
                                : 'info'
                          }
                        />
                      </span>
                    </div>
                    {outputPreview ? <p className="ai-runlog__summary">{outputPreview}</p> : null}
                    {step.error_message ? (
                      <p className="ai-runlog__error">{step.error_message}</p>
                    ) : null}
                  </li>
                );
              })}
            </ol>
          )}
        </div>
      ) : null}
    </section>
  );
}
