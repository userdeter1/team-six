import type { UserRole } from '@/modules/auth';
import { ShieldIcon } from '@/shared/ui/Icons';

import { type ActionApprovalResponse, parseUiBlockSafe } from '../schemas';

import { ApprovalCard } from './cards/ApprovalCard';
import { ChannelStrategyCard } from './cards/ChannelStrategyCard';
import { InterviewQuestionsCard } from './cards/InterviewQuestionsCard';
import { RagResultsCard } from './cards/RagResultsCard';
import { RunLogDrawer } from './cards/RunLogDrawer';
import { ScheduleTableCard } from './cards/ScheduleTableCard';
import { StatusAlertCard } from './cards/StatusAlertCard';

export interface JsonUiRendererProps {
  blocks: readonly unknown[];
  userRole: UserRole;
  isLocked?: boolean;
  isAnswered?: boolean;
  onSelectPrompt?: (prompt: string) => void;
  onActionResolved?: (response: ActionApprovalResponse) => void;
}

/**
 * JSON Renderer déclaratif sécurisé (FE-08 #19).
 *
 * - Registre fermé de **7 composants uniquement** validés par Zod (`parseUiBlockSafe`).
 * - Tout bloc inconnu ou non conforme retombe sur un bloc texte strictement échappé
 *   par React (zéro `dangerouslySetInnerHTML`, zéro crash).
 */
export function JsonUiRenderer({
  blocks,
  userRole,
  isLocked = false,
  isAnswered = false,
  onSelectPrompt,
  onActionResolved,
}: JsonUiRendererProps) {
  if (blocks.length === 0) {
    return null;
  }

  return (
    <div className="ai-blocks-stack">
      {blocks.map((rawBlock, index) => {
        const parsed = parseUiBlockSafe(rawBlock);

        if (!parsed.ok) {
          return (
            <section
              key={`fallback-${String(index)}`}
              className="ai-card ai-card--fallback"
              role="note"
              aria-label="Contenu structuré non reconnu"
            >
              <div className="ai-fallback__head">
                <ShieldIcon size={14} />
                <span>{parsed.reason}</span>
              </div>
              <pre className="ai-fallback__text">{parsed.fallbackText}</pre>
            </section>
          );
        }

        const block = parsed.block;
        switch (block.type) {
          case 'rag_results_card':
            return <RagResultsCard key={`rag-${String(index)}`} props={block.props} />;
          case 'approval_card':
            return (
              <ApprovalCard
                key={`approval-${block.props.action_id}-${String(index)}`}
                props={block.props}
                userRole={userRole}
                onResolved={onActionResolved}
              />
            );
          case 'schedule_table_card':
            return (
              <ScheduleTableCard
                key={`schedule-${String(block.props.offre_id)}-${String(index)}`}
                props={block.props}
                userRole={userRole}
              />
            );
          case 'interview_questions_card':
            return (
              <InterviewQuestionsCard
                key={`questions-${String(block.props.candidature_id)}-${String(index)}`}
                props={block.props}
                userRole={userRole}
              />
            );
          case 'channel_strategy_card':
            return (
              <ChannelStrategyCard
                key={`strategy-${String(block.props.offre_id)}-${String(index)}`}
                props={block.props}
                userRole={userRole}
              />
            );
          case 'status_alert_card':
            return (
              <StatusAlertCard
                key={`alert-${block.props.code}-${String(index)}`}
                props={block.props}
                isLocked={isLocked}
                isAnswered={isAnswered}
                onSelectPrompt={onSelectPrompt}
              />
            );
          case 'run_log_drawer':
            return (
              <RunLogDrawer
                key={`runlog-${block.props.run_id}-${String(index)}`}
                props={block.props}
              />
            );
        }
      })}
    </div>
  );
}
