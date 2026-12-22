import type { UserRole } from '@/modules/auth';
import { openPanel } from '@/shared/panelStore';
import {
  AlertTriangleIcon,
  ArrowRightIcon,
  CompassIcon,
  ExternalLinkIcon,
  PanelRightIcon,
} from '@/shared/ui/Icons';

import { openPanelFromDirective } from '../../panelBridge';
import type { ChannelStrategyCardProps } from '../../schemas';

const AXIS_LABELS: Readonly<Record<string, string>> = {
  marche: 'Marché',
  secteur: 'Secteur',
  localisation: 'Localisation',
  canaux: 'Canaux',
  interne: 'Historique interne',
};

function isSafeHttpUrl(url: string | null | undefined): url is string {
  if (!url) return false;
  try {
    const parsed = new URL(url);
    return parsed.protocol === 'https:' || parsed.protocol === 'http:';
  } catch {
    return false;
  }
}

export interface ChannelStrategyCardViewProps {
  props: ChannelStrategyCardProps;
  userRole: UserRole;
}

export function ChannelStrategyCard({ props, userRole }: ChannelStrategyCardViewProps) {
  function handlePrefillStrategy() {
    const prefillPayload: Record<string, unknown> = {
      offre_id: props.offre_id,
      canaux: props.recommended_channels.map((ch) => ch.channel_code),
      ...(props.cabinet_justification ? { justification: props.cabinet_justification } : {}),
      ...(props.suggested_cabinets[0] ? { cabinet_nom_ou_type: props.suggested_cabinets[0] } : {}),
      ...(props.use_cabinet && props.cabinet_justification
        ? { motif_penurie: props.cabinet_justification }
        : {}),
    };

    if (props.open_panel) {
      openPanelFromDirective(props.open_panel, userRole, prefillPayload);
      return;
    }

    openPanel({
      id: `strategy-prefill-${String(props.offre_id)}`,
      kind: userRole === 'drh' ? 'drh-strategies' : 'recruteur-offres',
      title: `Stratégie de diffusion · Offre #${String(props.offre_id)}`,
      subtitle: props.use_cabinet ? 'Cabinet spécialisé recommandé' : 'Stratégie multi-canaux',
      payload: prefillPayload,
    });
  }

  return (
    <section
      className="ai-card ai-card--strategy"
      aria-label={`Stratégie de canaux pour l’offre #${String(props.offre_id)}`}
    >
      <header className="ai-card__header">
        <div className="ai-card__title-group">
          <span className="ai-card__icon" aria-hidden="true">
            <CompassIcon size={15} />
          </span>
          <div>
            <p className="ai-card__eyebrow">
              <span>Stratégie canaux & sourcing (A3)</span>
              <span>· Offre #{props.offre_id}</span>
            </p>
            <h3 className="ai-card__title">Recommandation multi-canaux sourcée</h3>
          </div>
        </div>
        <span className={`ai-chip ${props.use_cabinet ? 'ai-chip--warning' : 'ai-chip--success'}`}>
          {props.use_cabinet ? 'Cabinet recommandé' : 'Diffusion directe'}
        </span>
      </header>

      {props.recommended_channels.length > 0 ? (
        <ol className="ai-strategy__list">
          {props.recommended_channels.map((channel) => (
            <li key={channel.channel_code} className="ai-strategy__channel">
              <div className="ai-strategy__channel-head">
                <div>
                  <span className="ai-strategy__rank">#{channel.priority}</span>
                  <strong>{channel.label}</strong>
                </div>
                <span className="ai-strategy__score">{Math.round(channel.score)}/100</span>
              </div>
              <p className="ai-strategy__guidance">{channel.guidance}</p>
              {channel.sources.length > 0 ? (
                <ul className="ai-strategy__sources">
                  {channel.sources.map((source, idx) => (
                    <li key={`${channel.channel_code}-src-${String(idx)}`}>
                      <span className="ai-chip">{AXIS_LABELS[source.axis] ?? source.axis}</span>
                      <span>{source.claim}</span>
                      {source.consulted_at ? (
                        <span className="ai-strategy__date">({source.consulted_at})</span>
                      ) : null}
                      {source.stale_warning ? (
                        <span className="ai-chip ai-chip--warning">Source ancienne</span>
                      ) : null}
                      {isSafeHttpUrl(source.url) ? (
                        <a
                          href={source.url}
                          target="_blank"
                          rel="noopener noreferrer"
                          className="ai-strategy__link"
                        >
                          <span>Source</span>
                          <ExternalLinkIcon size={11} />
                        </a>
                      ) : null}
                    </li>
                  ))}
                </ul>
              ) : null}
            </li>
          ))}
        </ol>
      ) : null}

      {props.use_cabinet ? (
        <div className="ai-strategy__cabinet">
          <div className="ai-rag__weak-head">
            <AlertTriangleIcon size={14} />
            <strong>Recours à un cabinet spécialisé</strong>
          </div>
          {props.cabinet_justification ? <p>{props.cabinet_justification}</p> : null}
          {props.suggested_cabinets.length > 0 ? (
            <div className="ai-chip-row">
              {props.suggested_cabinets.map((cabinet) => (
                <span key={cabinet} className="ai-chip ai-chip--info">
                  {cabinet}
                </span>
              ))}
            </div>
          ) : null}
        </div>
      ) : null}

      {props.missing_axes.length > 0 ? (
        <div className="ai-card__footnote">
          <strong>Axes non documentés :</strong> {props.missing_axes.join(' · ')}
        </div>
      ) : null}

      <footer className="ai-card__footer">
        <button
          type="button"
          className="btn btn--secondary btn--sm"
          onClick={handlePrefillStrategy}
        >
          <PanelRightIcon size={14} />
          <span>Pré-remplir le panneau Stratégie</span>
          <ArrowRightIcon size={13} />
        </button>
      </footer>
    </section>
  );
}
