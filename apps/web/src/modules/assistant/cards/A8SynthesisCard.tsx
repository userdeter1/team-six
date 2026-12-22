import type { UserRole } from '@/modules/auth';
import { openPanel } from '@/shared/panelStore';
import {
  AlertTriangleIcon,
  ArrowRightIcon,
  CheckSquareIcon,
  PanelRightIcon,
  ShieldIcon,
} from '@/shared/ui/Icons';

import { openPanelFromDirective } from '../panelBridge';
import type { OpenPanelDirective, PanelParamValue } from '../schemas';

interface ParsedDivergencePoint {
  tag: 'ecart' | 'criteres_differents' | 'version_divergence' | 'non_evalue' | 'info';
  label: string;
  text: string;
}

const TAG_LABELS: Readonly<Record<ParsedDivergencePoint['tag'], string>> = {
  ecart: 'Écart ≥ 2 pts',
  criteres_differents: 'Critères Manager / Évaluateur',
  version_divergence: 'Versions de grille v1 / v2',
  non_evalue: 'Critère non évalué',
  info: 'Point à vérifier',
};

function readStringArray(value: PanelParamValue | undefined): string[] {
  if (!Array.isArray(value)) return [];
  return value.filter((item): item is string => typeof item === 'string' && item.trim().length > 0);
}

function classifyPoint(raw: string): ParsedDivergencePoint {
  const cleaned = raw.replace(/^[-•*]\s*/, '').trim();
  const lower = cleaned.toLowerCase();
  if (cleaned.startsWith('[ecart]') || lower.includes('écart')) {
    return {
      tag: 'ecart',
      label: TAG_LABELS.ecart,
      text: cleaned.replace(/^\[ecart\]\s*/i, ''),
    };
  }
  if (
    cleaned.startsWith('[criteres_differents]') ||
    lower.includes('critères différents') ||
    lower.includes('avis du manager')
  ) {
    return {
      tag: 'criteres_differents',
      label: TAG_LABELS.criteres_differents,
      text: cleaned.replace(/^\[criteres_differents\]\s*/i, ''),
    };
  }
  if (
    cleaned.startsWith('[version_divergence]') ||
    lower.includes('versions différentes') ||
    lower.includes('v1')
  ) {
    return {
      tag: 'version_divergence',
      label: TAG_LABELS.version_divergence,
      text: cleaned.replace(/^\[version_divergence\]\s*/i, ''),
    };
  }
  if (cleaned.startsWith('[non_evalue]') || lower.includes('non évalué')) {
    return {
      tag: 'non_evalue',
      label: TAG_LABELS.non_evalue,
      text: cleaned.replace(/^\[non_evalue\]\s*/i, ''),
    };
  }
  return { tag: 'info', label: TAG_LABELS.info, text: cleaned };
}

function extractDivergencePoints(
  content: string,
  directive: OpenPanelDirective | null | undefined,
): ParsedDivergencePoint[] {
  const fromParams = [
    ...readStringArray(directive?.params.a8_points),
    ...readStringArray(directive?.params.divergences),
  ];
  if (fromParams.length > 0) {
    return fromParams.map(classifyPoint);
  }

  const lines = content
    .split('\n')
    .map((line) => line.trim())
    .filter(
      (line) =>
        line.startsWith('-') ||
        line.startsWith('•') ||
        /^\[(ecart|criteres_differents|version_divergence|non_evalue)\]/i.test(line),
    );
  return lines.map(classifyPoint);
}

export interface A8SynthesisCardProps {
  content: string;
  directive?: OpenPanelDirective | null;
  userRole: UserRole;
}

/**
 * Carte bonus P1.2 (A8 — Synthèse & Divergences DRH) couplée à `DrhDecisionsPanel`.
 * Respecte strictement le garde-fou « 0 recommandation de candidat » : affiche
 * uniquement les constats factuels et divergences sourcées pour l'arbitrage humain.
 */
export function A8SynthesisCard({ content, directive, userRole }: A8SynthesisCardProps) {
  const offreId = typeof directive?.params.offre_id === 'number' ? directive.params.offre_id : null;
  const points = extractDivergencePoints(content, directive);
  const ctaLabel =
    userRole === 'drh'
      ? 'Ouvrir dans Décisions & Arbitrage DRH'
      : userRole === 'manager'
        ? 'Ouvrir mes Décisions finales'
        : 'Ouvrir le panneau Synthèse';

  function handleOpenDecisionPanel() {
    const extraPayload: Record<string, unknown> = {
      ...(offreId !== null ? { offre_id: offreId } : {}),
      a8_summary: content,
      a8_points: points.map((item) => `[${item.label}] ${item.text}`),
    };

    if (directive) {
      openPanelFromDirective(directive, userRole, extraPayload);
      return;
    }

    const kind =
      userRole === 'drh'
        ? 'drh-decisions'
        : userRole === 'manager'
          ? 'manager-decisions'
          : 'recruteur-synthese';

    openPanel({
      id: `a8-decision-${String(offreId ?? 'active')}`,
      kind,
      title:
        offreId !== null
          ? `Synthèse & Décisions · Offre #${String(offreId)}`
          : 'Synthèse & Décisions',
      subtitle: 'Points de vigilance factuels A8 (0 recommandation)',
      payload: extraPayload,
    });
  }

  return (
    <section className="ai-card ai-card--p1-a8" aria-label="Synthèse factuelle des divergences A8">
      <header className="ai-card__header">
        <div className="ai-card__title-group">
          <span className="ai-card__icon" aria-hidden="true">
            <CheckSquareIcon size={15} />
          </span>
          <div>
            <p className="ai-card__eyebrow">
              <span>Synthèse & Divergences (A8)</span>
              {offreId !== null ? <span>· Offre #{offreId}</span> : null}
            </p>
            <h3 className="ai-card__title">Points de vigilance factuels pour le comité</h3>
          </div>
        </div>
        <span className="ai-chip ai-chip--success">
          <ShieldIcon size={11} />
          <span>0 recommandation de candidat</span>
        </span>
      </header>

      {points.length > 0 ? (
        <ul className="ai-p1__divergence-list" aria-label="Divergences détectées">
          {points.map((item, idx) => (
            <li key={`a8-div-${String(idx)}`} className="ai-p1__divergence-item">
              <span
                className={`ai-chip ${
                  item.tag === 'ecart' || item.tag === 'version_divergence'
                    ? 'ai-chip--warning'
                    : 'ai-chip--info'
                }`}
              >
                <AlertTriangleIcon size={11} />
                <span>{item.label}</span>
              </span>
              <p className="ai-p1__divergence-text">{item.text}</p>
            </li>
          ))}
        </ul>
      ) : (
        <p className="ai-card__summary">
          Synthèse factuelle établie sur les grilles soumises. Aucun classement ni choix de candidat
          n’est prescrit : l’arbitrage reste 100 % humain dans le panneau Décisions.
        </p>
      )}

      <footer className="ai-card__footer">
        <button
          type="button"
          className="btn btn--primary btn--sm"
          onClick={handleOpenDecisionPanel}
        >
          <PanelRightIcon size={14} />
          <span>{ctaLabel}</span>
          <ArrowRightIcon size={13} />
        </button>
      </footer>
    </section>
  );
}
